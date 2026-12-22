# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""调用本机 ComfyUI 的接口（CA-9-4）。只允许回环地址，不走代理，不跟跳转。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from pbcore import comfy as C, compute as K


class Down(Exception):
    """ComfyUI 连不上或回得不对。"""


class Rejected(Exception):
    """ComfyUI 不接受这个工作流；class_type 是出错的节点类型。"""


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


class Comfy:
    def __init__(self, url="http://127.0.0.1:8188"):
        u = urllib.parse.urlsplit(url)
        if u.scheme != "http" or u.hostname not in ("127.0.0.1", "localhost", "::1") or u.path not in ("", "/") or u.query or u.username:
            raise ValueError("ComfyUI 只允许本机地址，例如 http://127.0.0.1:8188")
        self.url, self.http = url.rstrip("/"), urllib.request.build_opener(urllib.request.ProxyHandler({}), _Stay)

    def _open(self, path, body=None, timeout=15):
        r = urllib.request.Request(self.url + path, None if body is None else json.dumps(body).encode("utf-8"), {"Content-Type": "application/json"})
        return self.http.open(r, timeout=timeout)

    def _json(self, path, body=None, timeout=15):
        try:
            with self._open(path, body, timeout) as r:
                b = r.read(256 << 20)
                return json.loads(b) if b.strip() else {}
        except (OSError, ValueError) as e:
            raise Down(type(e).__name__) from None

    def capability(self) -> dict:
        """CA-9-5：不含用户名、路径和 IP。"""
        info, st, models = self._json("/object_info", timeout=60), self._json("/system_stats"), {}

        def walk(x):
            if isinstance(x, str):
                if C._MODEL.fullmatch(x) and not C._ABS.match(x):
                    models[K.slash(x)] = x
            elif isinstance(x, (list, tuple)):
                [walk(y) for y in x]
            elif isinstance(x, dict):
                [walk(y) for y in x.values()]
        for n in info.values():
            walk(n.get("input", {}) if isinstance(n, dict) else {})
        d = (st.get("devices") or [{}])[0]
        gpu = re.sub(r"^cuda:\d+ | : \S+$", "", str(d.get("name", "")))[:80]
        cap = {"classes": sorted(info), "models": sorted(models), "gpu": gpu, "vram": int(d.get("vram_total") or 0), "comfy": str((st.get("system") or {}).get("comfyui_version", ""))[:40]}
        self.names = models                     # 统一写法 -> 本机写法
        return {**cap, "hash": C.sha(C.canon(cap))}

    def queue(self) -> tuple:
        """(正在跑的编号, 排队的编号)。"""
        q = self._json("/queue")
        try:
            return [x[1] for x in q["queue_running"]], [x[1] for x in q["queue_pending"]]
        except (KeyError, IndexError, TypeError):
            raise Down("queue") from None

    def submit(self, workflow, prompt_id) -> str:
        w = {k: {**n, "inputs": {i: self.names.get(K.slash(v), v) if isinstance(v, str) else v for i, v in n["inputs"].items()}} for k, n in workflow.items()}
        try:
            with self._open("/prompt", {"prompt": w, "client_id": "quibit", "prompt_id": prompt_id}) as r:
                return str(json.loads(r.read(1 << 20))["prompt_id"])
        except urllib.error.HTTPError as e:
            if e.code != 400:
                raise Down(str(e.code)) from None
            try:
                bad = next(iter((json.loads(e.read(1 << 20)).get("node_errors") or {}).values()), {})
            except (ValueError, AttributeError):
                bad = {}
            raise Rejected(str(bad.get("class_type", "")) if isinstance(bad, dict) else "") from None
        except (OSError, ValueError, KeyError) as e:
            raise Down(type(e).__name__) from None

    def history(self, pid):
        return self._json("/history/" + urllib.parse.quote(pid, safe="")).get(pid)

    def stop(self, pid):
        """只停自己的：别人的任务正在跑时不能用全局中断。"""
        run, wait = self.queue()
        if pid in wait:
            self._json("/queue", {"delete": [pid]})
        elif pid in run:
            self._json("/interrupt", {"prompt_id": pid})

    def save(self, out, folder) -> dict:
        """把一个结果文件存到本机，返回名字、大小、哈希。"""
        name = re.sub(r"[^\w.-]", "_", os.path.basename(K.slash(str(out["filename"]))))[-120:].lstrip(".") or "file"
        os.makedirs(folder, exist_ok=True)
        base, k = name, 1
        while os.path.exists(os.path.join(folder, name)):
            name, k = f"{k}-{base}", k + 1
        h, size, dst = hashlib.sha256(), 0, os.path.join(folder, name)
        q = urllib.parse.urlencode({x: str(out.get(x, "")) for x in ("filename", "subfolder", "type")})
        try:
            with self._open("/view?" + q, timeout=60) as r, open(dst, "wb") as f:
                while b := r.read(1 << 20):
                    h.update(b)
                    size += len(b)
                    f.write(b)
        except OSError as e:
            raise Down(type(e).__name__) from None
        return {"name": name, "bytes": size, "sha256": h.hexdigest()}

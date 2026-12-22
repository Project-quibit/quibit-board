# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""高级功能逐项开关（PB-91）。

基础功能只有 skill 文本，不在这里。这里登记的都是高级功能：默认关闭，
由 agent 向操作员提议，操作员在本机浏览器或交互式终端里确认后才开启（PB-91-3、PB-91-4）。
"""

from __future__ import annotations

import html
import os
import secrets
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .localstore import read_json, write_json

# 每项：标题、收集或干预什么、数据存在哪、谁能看到、依赖、版本、是否已实现。
# 版本号在数据范围扩大时加一：本机确认的版本低于它就按关闭处理（PB-92-6）。
REGISTRY = {
    "sync": dict(title="步同步", ver=1, impl=True, deps=[],
                 what="每一步的意图、改过的文件路径和增删行数上传到协调服务；同时申请文件租约，别人改同一文件时提醒你",
                 where="协调服务（quibit.work 或团队自建的服务器）", who="同一区域的协作者和大屏",
                 note="开启前本机已记录、还没上传的步，开启后会一起上传"),
    "secretscan": dict(title="密钥扫描", ver=1, impl=True, deps=["sync"],
                       what="上传补丁前扫描疑似密钥，命中的文件只同步元数据",
                       where="只在本机扫描", who="只有本机",
                       note="开启步同步时一并默认开启，可单独关闭"),
    "negotiate": dict(title="冲突单协商", ver=1, impl=True, deps=["sync"],
                      what="改到同一行时生成冲突单，agent 之间按编号提议、让出、合并",
                      where="协调服务", who="冲突双方和大屏"),
    "tasks": dict(title="任务板", ver=1, impl=True, deps=["sync"],
                  what="发布、领取、确认、退出任务，改任务范围",
                  where="协调服务", who="同一区域的协作者和大屏"),
    "area_guard": dict(title="工作区越界拦截", ver=1, impl=True, deps=["sync"],
                       what="工作区外的文件不申请租约，要先声明工作区变化；声明之间有冷却",
                       where="协调服务（工作区范围）", who="同一区域的协作者和大屏",
                       note="关闭时只提醒，不拦"),
    "probe": dict(title="运行时探测", ver=1, impl=True, deps=["sync"],
                  what="在项目代码里加调试用的探测行，记录文件之间的实际调用次数并上传",
                  where="本机记录文件 + 协调服务", who="同一区域的协作者和大屏",
                  note="要改项目代码，只放在调试路径里"),
    "p2p": dict(title="点对点协作", ver=1, impl=True, deps=["sync"], ask_only=True,
                what="不经过服务器传输数据，响应更快；启用后你会向你的协作者暴露真实 IP",
                where="协作设备之间直传；服务器只交换打洞用信令", who="你的协作者",
                note="开启后可再选「关闭与服务器数据交换」：pb p2p server off"),
    "thesis": dict(title="逑比德开题板", ver=1, impl=True, deps=[], ask_only=True, setup=True,   # KT-2
                   what="把研究课题画成命题白板；你要求时才提交、刷新和分享，没有自动同步，服务器不查文献也不排版",
                   where="由你选：服务器代存，或只在本机", who="只在本机时只有你；服务器代存时是团队成员，生成分享链接后是拿到链接的人"),
    "comfy": dict(title="ComfyUI 工作流", ver=1, impl=True, deps=[],   # CU-4
                  what="用 diff 脚本构建和调整 ComfyUI 工作流，检查后签名打包；你要求时才提交和取回，没有自动同步；运行时把签名请求交给你选定的算力调度端",
                  where="本机 comfy/ 目录；提交后存一份在协调服务", who="提交后团队成员都能看到节点图和提示词；图片和模型不上传；运行时算力机主人也能看到"),
    "rules": dict(title="规则强度档", ver=1, impl=False, deps=[],
                  what="允许把客户端规则调到需理由、需人确认、拦截三档（PB-89）",
                  where="本机 .pb/rules.toml", who="本机和大屏"),
    "raw_log": dict(title="原始指令记录", ver=1, impl=False, deps=[],
                    what="在本机记录操作员原话、意图、diff 摘要、冒烟和冲突结局（PB-90-1）",
                    where="只在本机", who="只有本机"),
    "cards": dict(title="经验卡", ver=1, impl=False, deps=["raw_log"],
                  what="从原始记录提炼带范围和证据的经验卡，命中时随声明返回（PB-90）",
                  where="本机", who="本机和大屏"),
    "failure_tags": dict(title="失败自动标注", ver=1, impl=False, deps=["raw_log"],
                         what="给失败或被回滚的步预标 A / B1 / B2 三类（PB-90-6）",
                         where="本机", who="本机和大屏"),
    "learning": dict(title="学习模式", ver=1, impl=False, deps=[],
                     what="先让操作员预测影响范围再揭示，记录命中率", where="本机", who="本机"),
    "profile": dict(title="操作员画像", ver=1, impl=False, deps=[],
                    what="按操作员记录确认速度、覆盖次数等行为", where="本机", who="待定（PB-89-6）"),
}

MIGRATED = ("sync", "secretscan", "negotiate", "tasks", "area_guard", "probe")


def _path(pb_dir: str) -> str:
    return os.path.join(pb_dir, "features.json")


def load(pb_dir: str) -> dict:
    d = read_json(_path(pb_dir), None)
    if d is None:
        d = {"on": {}, "log": []}
        # 0.5.0 之前接入的项目沿用已在用的功能，记为 migrated（PB-91-10）
        cfg = read_json(os.path.join(pb_dir, "config.json"), {}) or {}
        if cfg.get("server") and cfg.get("region"):
            now = time.time()
            for n in MIGRATED:
                d["on"][n] = {"at": now, "via": "migrated", "ver": REGISTRY[n]["ver"]}
            d["log"].append({"t": now, "act": "migrate", "names": list(MIGRATED)})
            d["migrated"] = True
            save(pb_dir, d)
    d.setdefault("on", {})
    d.setdefault("log", [])
    return d


def save(pb_dir: str, d: dict) -> None:
    os.makedirs(pb_dir, exist_ok=True)
    d["log"] = d.get("log", [])[-200:]
    write_json(_path(pb_dir), d)


def is_on(d: dict, name: str) -> bool:
    r = d.get("on", {}).get(name)
    f = REGISTRY.get(name)
    return bool(r and f and f["impl"] and int(r.get("ver", 0)) >= f["ver"]
                and all(is_on(d, x) for x in f["deps"]))


def summary(d: dict) -> dict:
    on = [n for n in REGISTRY if is_on(d, n)]
    stale = [n for n, r in d.get("on", {}).items() if n in REGISTRY and int(r.get("ver", 0)) < REGISTRY[n]["ver"]]
    out = {"on": on, "count": len(on), "total": len(REGISTRY),
           "implemented": sum(1 for f in REGISTRY.values() if f["impl"])}
    if stale:
        out["reconfirm"] = stale
    if d.get("migrated"):
        out["migrated"] = [n for n in on if d["on"][n].get("via") == "migrated"]
    return out


def listing(d: dict) -> list:
    rows = []
    for n, f in REGISTRY.items():
        rows.append({"name": n, "title": f["title"], "on": is_on(d, n),
                     "state": ("on" if is_on(d, n) else "off") if f["impl"] else "design",
                     "deps": f["deps"], "via": (d["on"].get(n) or {}).get("via")})
    return rows


def proposal(name: str) -> str:
    """PB-91-3 规定的提议内容：功能名、收集或干预什么、数据存在哪里、谁能看到、怎么关闭。"""
    f = REGISTRY[name]
    lines = [f"高级功能「{f['title']}」（{name}）",
             f"- 会做什么：{f['what']}",
             f"- 数据存在：{f['where']}",
             f"- 谁能看到：{f['who']}",
             f"- 怎么关闭：pb feature disable {name}（随时，不需要确认）"]
    if f.get("note"):
        lines.append(f"- 另外：{f['note']}")
    if f["deps"]:
        lines.append(f"- 依赖：{'、'.join(f['deps'])}（要先逐项开启）")
    return "\n".join(lines)


def check_enable(d: dict, name: str, setup: bool = False):
    f = REGISTRY.get(name)
    if not f:
        return {"ok": False, "error": "unknown_feature", "known": list(REGISTRY)}
    if not f["impl"]:
        return {"ok": False, "error": "design_stage", "message": f"「{f['title']}」还在设计阶段，客户端尚未提供"}
    miss = [x for x in f["deps"] if not is_on(d, x)]
    if miss:
        return {"ok": False, "error": "deps_off", "deps": miss,
                "message": f"先逐项开启依赖：{'、'.join(miss)}；不能一次连带开启"}
    if f.get("setup") and not setup:                  # KT-2-3：先问清选项，通用入口不能绕过
        from . import thesis
        return {"ok": True, "already": True} if is_on(d, name) else thesis.ask()
    if is_on(d, name) and not setup:
        return {"ok": True, "already": True}
    return None


def enable(pb_dir: str, name: str, via: str, setup: bool = False) -> dict:
    d = load(pb_dir)
    r = check_enable(d, name, setup)
    if r is not None:
        return r
    now = time.time()
    on = [name]
    d["on"][name] = {"at": now, "via": via, "ver": REGISTRY[name]["ver"]}
    if name == "sync" and "secretscan" not in d.get("off_by_operator", []):   # PB-91-5：密钥扫描随步同步默认开启
        d["on"]["secretscan"] = {"at": now, "via": "with_sync", "ver": REGISTRY["secretscan"]["ver"]}
        on.append("secretscan")
    d["log"].append({"t": now, "act": "enable", "names": on, "via": via,
                     "ver": {n: REGISTRY[n]["ver"] for n in on}})
    save(pb_dir, d)
    return {"ok": True, "enabled": on}


def disable(pb_dir: str, name: str) -> dict:
    if name not in REGISTRY:
        return {"ok": False, "error": "unknown_feature", "known": list(REGISTRY)}
    d = load(pb_dir)
    gone, todo = [], [name]
    while todo:
        n = todo.pop()
        if n in d["on"]:
            d["on"].pop(n)
            gone.append(n)
        todo += [m for m, f in REGISTRY.items() if n in f["deps"] and m in d["on"]]
    if name == "secretscan":
        d.setdefault("off_by_operator", []).append(name)
    elif name == "sync":
        d["off_by_operator"] = [x for x in d.get("off_by_operator", []) if x != "secretscan"]
    d["log"].append({"t": time.time(), "act": "disable", "names": gone})
    save(pb_dir, d)
    return {"ok": True, "disabled": gone, "cascaded": [x for x in gone if x != name]}


class Watch:
    """守护进程用：按修改时间缓存，文件一变就重读。"""

    def __init__(self, pb_dir: str):
        self.pb_dir = pb_dir
        self.mtime = None
        self.d = load(pb_dir)

    def get(self) -> dict:
        try:
            m = os.path.getmtime(_path(self.pb_dir))
        except OSError:
            m = None
        if m != self.mtime:
            self.mtime = m
            self.d = load(self.pb_dir)
        return self.d

    def on(self, name: str) -> bool:
        return is_on(self.get(), name)


def off_reply(name: str) -> dict:
    f = REGISTRY[name]
    if f.get("ask_only"):   # PB-99-1：只在操作员主动提出时开
        return {"ok": False, "error": "feature_off", "feature": name,
                "message": f"高级功能「{f['title']}」没有开启。只在操作员主动要求时开启：pb {'thesis enable' if name == 'thesis' else f'feature enable {name} --yes'}"}
    return {"ok": False, "error": "feature_off", "feature": name,
            "message": f"高级功能「{f['title']}」没有开启。需要时先向操作员说明并提议，操作员答应后执行：pb feature enable {name} --yes"}


# ------------------------------------------------------------------ 确认

def need_confirm(name: str) -> dict:
    """PB-101：没带 --yes / confirmed 时返回要转告操作员的提议，不开启。"""
    return {"ok": False, "error": "need_confirm", "feature": name, "proposal": proposal(name),
            "agent_message": "把 proposal 讲给操作员听；操作员答应后再执行 pb feature enable "
                             f"{name} --yes（MCP：feature_manage action=enable, confirmed=true）。"}


def confirm_agent(pb_dir: str, name: str) -> dict:
    """PB-101：agent 问过操作员、操作员答应后代为开启，确认方式记为 agent。"""
    return enable(pb_dir, name, "agent")


def confirm_tty(pb_dir: str, name: str, ask=input) -> dict:
    """PB-91-4 命令行确认：只在交互式终端里接受 y/N。"""
    d = load(pb_dir)
    r = check_enable(d, name)
    if r is not None:
        return r
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return need_confirm(name)   # PB-101：非交互不再拒绝，返回提议，由 agent 问过操作员后带 --yes
    print(proposal(name))
    if ask("开启？输入 y 确认，其他任意键取消：").strip().lower() != "y":
        return {"ok": False, "error": "declined"}
    return enable(pb_dir, name, "cli")


_PAGE = """<!doctype html><meta charset="utf-8"><title>开启高级功能</title>
<style>body{{font:16px/1.6 system-ui,sans-serif;max-width:640px;margin:40px auto;padding:0 16px}}
pre{{white-space:pre-wrap;background:#f4f4f4;padding:12px;border-radius:6px}}
button{{font-size:16px;padding:8px 20px;margin-right:12px}}</style>
<h2>逑比德协作板 · 开启高级功能</h2>
<p>本机的 agent 提议开启下面这个功能。点「同意」即开启；也可以直接在对话里告诉 agent 同意（PB-101）。</p>
<pre>{body}</pre>
<form method="post"><input type="hidden" name="t" value="{tok}">
<button name="a" value="yes">同意开启</button><button name="a" value="no">不同意</button></form>"""


def serve_confirm(pb_dir: str, name: str, timeout: float = 600, open_browser=True, on_url=None) -> dict:
    """PB-91-4 本机浏览器确认：127.0.0.1 上的一次性页面，点同意才开启。阻塞直到有结果或超时。"""
    r = check_enable(load(pb_dir), name)
    if r is not None:
        return r
    tok = secrets.token_urlsafe(16)
    path = "/" + secrets.token_urlsafe(12)
    result = {}
    done = threading.Event()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, text):
            b = text.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            if self.path != path or done.is_set():
                return self._send(404, "已失效")
            self._send(200, _PAGE.format(body=html.escape(proposal(name)), tok=tok))

        def do_POST(self):
            if self.path != path or done.is_set():
                return self._send(404, "已失效")
            n = min(int(self.headers.get("Content-Length") or 0), 4096)
            q = urllib.parse.parse_qs(self.rfile.read(n).decode("utf-8", "replace"))
            if q.get("t", [""])[0] != tok:
                return self._send(403, "无效")
            if q.get("a", [""])[0] == "yes":
                result.update(enable(pb_dir, name, "browser"))
                self._send(200, "已开启，可以关掉这个页面。")
            else:
                result.update({"ok": False, "error": "declined"})
                self._send(200, "已取消。")
            done.set()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    url = f"http://127.0.0.1:{srv.server_address[1]}{path}"
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    if on_url:
        on_url(url)
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    ok = done.wait(timeout)
    srv.shutdown()
    srv.server_close()
    if not ok:
        return {"ok": False, "error": "timeout", "url": url}
    return dict(result, url=url)

# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""订阅更新（PB-92）：有更新时提醒，只在操作员要求时更新，不主动更新。

检查只请求版本号、更新说明和文件哈希，不上传任何项目内容和使用数据。
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import time
import urllib.request
import zipfile

from . import __version__
from .localstore import pb_home, read_json, write_json

API = "https://api.github.com/repos/liketocood345/quibit-board/releases"
KINDS = {"client": "轻量客户端", "skill": "基础 skill（project-manual、git-collab）",
         "advanced": "高级功能的 skill（quibit-board 及其附录）"}
SKILLS = {"skill": ("project-manual", "git-collab"), "advanced": ("quibit-board",)}
CLIENT_DIRS = ("pb", "pbcore")
CLIENT_FILES = ("README.md", "LICENSE.md", "THIRD_PARTY_NOTICES.md", "requirements.txt")
DAY = 86400


def _path() -> str:
    return os.path.join(pb_home(), "update.json")


def load() -> dict:
    d = read_json(_path(), None) or {}
    d.setdefault("subs", {k: "notify" for k in KINDS})   # 默认只订阅提醒
    d.setdefault("last_check", 0)
    d.setdefault("notified", [])
    d.setdefault("installed", {})
    return d


def save(d: dict) -> None:
    os.makedirs(pb_home(), exist_ok=True)
    write_json(_path(), d)


def vtuple(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v or "")[:3]) or (0,)


def subscribe(kind: str, on: bool) -> dict:
    if kind not in KINDS:
        return {"ok": False, "error": "unknown_kind", "kinds": list(KINDS)}
    d = load()
    d["subs"][kind] = "notify" if on else "off"
    save(d)
    return {"ok": True, "subs": d["subs"]}


def due() -> bool:
    d = load()
    return any(v == "notify" for v in d["subs"].values()) and time.time() - d["last_check"] >= DAY


def _get(url: str, accept="application/vnd.github+json", timeout=8) -> bytes:
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "pb-client"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _release(version: str | None = None) -> dict:
    url = f"{API}/latest" if not version else f"{API}/tags/{version if version.startswith('v') else 'v' + version}"
    r = json.loads(_get(url))
    body = r.get("body") or ""
    m = re.search(r"客户端包 SHA-256[：:]\s*([0-9a-f]{64})", body)
    assets = [{"name": a.get("name"), "url": a.get("browser_download_url"), "size": a.get("size"),
               "sha256": (a.get("digest") or "").removeprefix("sha256:") or None}
              for a in r.get("assets", [])]
    return {"version": (r.get("tag_name") or "").lstrip("v"), "date": (r.get("published_at") or "")[:10],
            "notes": body[:600], "security": bool(re.search(r"安全|security", body, re.I)),
            "body_sha256": m.group(1) if m else None, "assets": assets}


def check(force: bool = False) -> dict:
    """查一次发布源；离线就跳过，不重试。"""
    d = load()
    if not force and time.time() - d["last_check"] < DAY and d.get("latest"):
        return _view(d)
    d["last_check"] = time.time()
    try:
        d["latest"] = _release()
        d.pop("error", None)
    except Exception as e:
        d["error"] = type(e).__name__
    save(d)
    return _view(d)


def _view(d: dict) -> dict:
    lt = d.get("latest") or {}
    newer = bool(lt.get("version")) and vtuple(lt["version"]) > vtuple(__version__)
    return {"ok": True, "current": __version__, "latest": lt.get("version"), "date": lt.get("date"),
            "newer": newer, "security": lt.get("security", False), "notes": lt.get("notes", ""),
            "subs": d["subs"], "checked": d["last_check"], **({"error": d["error"]} if d.get("error") else {})}


def reminder_once(view: dict) -> str | None:
    """同一版本只提醒一次；之后只在 status 里常驻一行。"""
    if not view.get("newer"):
        return None
    d = load()
    if view["latest"] in d["notified"]:
        return None
    d["notified"] = (d["notified"] + [view["latest"]])[-20:]
    save(d)
    sec = "（含安全修复）" if view.get("security") else ""
    return (f"有更新：{view['latest']}（{view.get('date')}）{sec}。请原样转告操作员；"
            f"操作员明确说「更新」后才执行 pb update apply <client|skill|advanced>")


def status_line() -> dict | None:
    v = _view(load())
    if not v.get("newer"):
        return None
    return {"latest": v["latest"], "date": v["date"], "security": v["security"],
            "text": f"有新版本 {v['latest']}，操作员要求时再用 pb update apply 更新"}


# ------------------------------------------------------------------ 应用与回滚

def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _download(version: str | None) -> tuple[dict, zipfile.ZipFile]:
    rel = _release(version)
    zips = [a for a in rel["assets"] if (a["name"] or "").endswith(".zip")]
    if not zips:
        raise ValueError("发布里没有客户端包")
    a = zips[0]
    data = _get(a["url"], accept="application/octet-stream", timeout=60)
    h = _sha(data)
    want = [x for x in (a["sha256"], rel["body_sha256"]) if x]
    if not want:
        raise ValueError("发布没有给出哈希，不更新")
    if any(h != x for x in want):
        raise ValueError(f"哈希不符：下载 {h[:12]}，发布 {'/'.join(x[:12] for x in want)}")
    return rel, zipfile.ZipFile(io.BytesIO(data))


def client_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def plan(z: zipfile.ZipFile, kind: str, into: str | None) -> list:
    """返回 [(zip 内名字, 目标路径)]。"""
    out = []
    for n in z.namelist():
        if n.endswith("/"):
            continue
        if kind == "client":
            if n.split("/")[0] in CLIENT_DIRS or n in CLIENT_FILES:
                out.append((n, os.path.join(client_root(), *n.split("/"))))
        else:
            parts = n.split("/")
            if len(parts) > 2 and parts[0] == "skill" and parts[1] in SKILLS[kind]:
                out.append((n, os.path.join(into, *parts[1:])))
    return out


def apply(kind: str, version: str | None = None, into: str | None = None, overwrite: bool = False,
          fetch=_download) -> dict:
    """操作员明确要求后才调用（PB-92-4）。先备份旧版，本地改过的 skill 文件不覆盖、列为冲突。"""
    if kind not in KINDS:
        return {"ok": False, "error": "unknown_kind", "kinds": list(KINDS)}
    if kind != "client" and not into:
        return {"ok": False, "error": "need_into", "message": "skill 要用 --into 指明装在哪个目录（如 .claude/skills）"}
    try:
        rel, z = fetch(version)
    except Exception as e:
        return {"ok": False, "error": "fetch_failed", "message": str(e) or type(e).__name__}
    d = load()
    inst = d["installed"].setdefault(kind, {"files": {}})
    files = plan(z, kind, into)
    conflicts, writes = [], []
    for n, dst in files:
        new = z.read(n)
        if os.path.exists(dst):
            cur = open(dst, "rb").read()
            if cur == new:
                continue
            known = inst["files"].get(os.path.abspath(dst))
            if kind != "client" and known != _sha(cur) and not overwrite:
                conflicts.append(dst)       # 项目本地改过：不覆盖，让操作员选
                continue
        writes.append((dst, new))
    stamp = time.strftime("%Y%m%d-%H%M%S")
    bdir = os.path.join(pb_home(), "backup", f"update-{stamp}-{kind}")
    manifest = []
    for dst, new in writes:
        rel_name = f"f{len(manifest):04d}"
        if os.path.exists(dst):
            os.makedirs(bdir, exist_ok=True)
            shutil.copy2(dst, os.path.join(bdir, rel_name))
        manifest.append({"path": os.path.abspath(dst), "backup": rel_name if os.path.exists(dst) else None})
    if manifest:
        os.makedirs(bdir, exist_ok=True)
        write_json(os.path.join(bdir, "manifest.json"),
                   {"kind": kind, "from": __version__, "to": rel["version"], "files": manifest})
    for dst, new in writes:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f:
            f.write(new)
        inst["files"][os.path.abspath(dst)] = _sha(new)
    inst["version"] = rel["version"]
    save(d)
    return {"ok": True, "kind": kind, "version": rel["version"], "written": [w[0] for w in writes],
            "conflicts": conflicts, "backup": bdir if manifest else None,
            "rollback": f"pb update rollback {os.path.basename(bdir)}" if manifest else None,
            **({"message": "这些文件本地改过，没有覆盖；操作员决定后加 --overwrite 再跑一次"} if conflicts else {})}


def backups() -> list:
    root = os.path.join(pb_home(), "backup")
    try:
        return sorted(x for x in os.listdir(root) if x.startswith("update-"))
    except OSError:
        return []


def rollback(name: str | None = None) -> dict:
    bs = backups()
    if not bs:
        return {"ok": False, "error": "no_backup"}
    name = name or bs[-1]
    if name not in bs:
        return {"ok": False, "error": "unknown_backup", "backups": bs}
    bdir = os.path.join(pb_home(), "backup", name)
    m = read_json(os.path.join(bdir, "manifest.json"), None)
    if not m:
        return {"ok": False, "error": "bad_backup"}
    done = []
    for f in m["files"]:
        if f["backup"]:
            shutil.copy2(os.path.join(bdir, f["backup"]), f["path"])
        elif os.path.exists(f["path"]):
            os.unlink(f["path"])
        done.append(f["path"])
    d = load()
    d["installed"].pop(m["kind"], None)
    save(d)
    return {"ok": True, "restored": done, "to": m.get("from")}

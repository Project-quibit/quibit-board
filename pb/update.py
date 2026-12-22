# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""订阅更新（PB-92）和客户端自动更新（PB-104，默认开启，可关闭）。skill 只提醒，操作员要求时才更新。

检查只请求版本号、更新说明和文件哈希，不上传任何项目内容和使用数据。
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

from . import __version__
from .localstore import pb_home, read_json, write_json

API = "https://api.github.com/repos/Project-quibit/quibit-board/releases"
KINDS = {"client": "轻量客户端", "skill": "基础 skill（project-manual、git-collab）",
         "advanced": "高级功能的 skill（quibit-board 及其附录）"}
SKILLS = {"skill": ("project-manual", "git-collab"), "advanced": ("quibit-board",)}
CLIENT_DIRS = ("pb", "pbcore", "pbserver")   # pbserver：当协作主持时在本机运行（PB-99-13）
CLIENT_FILES = ("README.md", "LICENSE.md", "THIRD_PARTY_NOTICES.md", "requirements.txt")
DAY = 86400
RELEASE_PK = "53807029efa8ce7a66c9ed2f057b9e918b5dd760fe2a0c38562c6d1f02687146"   # 发布公钥（PB-104-3）
SIGNED_SINCE = (0, 6, 0)          # 从这一版起必须有签名
QUIET = 60.0                      # 空闲多久才换程序（PB-104-4）


def _path() -> str:
    return os.path.join(pb_home(), "update.json")


def load() -> dict:
    d = read_json(_path(), None) or {}
    d.setdefault("subs", {k: "notify" for k in KINDS})   # 默认只订阅提醒
    d.setdefault("last_check", 0)
    d.setdefault("notified", [])
    d.setdefault("installed", {})
    d.setdefault("auto", d["subs"].get("client") != "off")   # PB-104-1：默认开启；已退订客户端更新的保持关闭
    d.setdefault("skip", None)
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


def set_auto(on: bool) -> dict:
    d = load()
    d["auto"] = bool(on)
    d["auto_told"] = True
    if not on:
        d.pop("staged", None)
    save(d)
    return {"ok": True, "auto": d["auto"],
            "message": "自动更新已开启：有新版会在空闲时自动安装" if on else "自动更新已关闭：有新版只提醒，说「更新」才装"}


def dev_checkout() -> bool:
    """从 git 克隆运行的客户端不自动更新，免得覆盖源码（PB-104-2）。"""
    return os.path.exists(os.path.join(client_root(), ".git"))


def auto_on(d: dict | None = None) -> bool:
    return bool((d or load())["auto"]) and not dev_checkout()


# ----2026-12-20 07:38 旧版更新程序不认识新增的目录，升级后缺 pbserver，这里补齐 BH-82s
def incomplete() -> list:
    """程序目录里缺哪些部分。0.5.x 的更新程序只认识 pb 和 pbcore。"""
    return [x for x in CLIENT_DIRS if not os.path.isfile(os.path.join(client_root(), x, "__init__.py"))]


def fetchable(version: str) -> bool:
    """比现在新，或者就是现在这一版但本机文件不全。"""
    a, b = vtuple(version), vtuple(disk_version())
    return a > b or (a == b and bool(incomplete()))
# ----2026-12-20 07:38 旧版更新程序不认识新增的目录，升级后缺 pbserver，这里补齐 BH-82e


def due() -> bool:
    if os.environ.get("PB_UPDATE_CHECK") == "0":      # 测试和离线环境：守护进程不访问发布源
        return False
    d = load()
    if auto_on(d) and incomplete() and time.time() - d.get("repair_at", 0) >= 3600:
        return True
    return (any(v == "notify" for v in d["subs"].values()) or auto_on(d)) and time.time() - d["last_check"] >= DAY


def _get(url: str, accept="application/vnd.github+json", timeout=8) -> bytes:
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "pb-client"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _release(version: str | None = None) -> dict:
    url = f"{API}/latest" if not version else f"{API}/tags/{version if version.startswith('v') else 'v' + version}"
    r = json.loads(_get(url))
    body = r.get("body") or ""
    m = re.search(r"客户端包 SHA-256[：:]\s*([0-9a-f]{64})", body)
    sg = re.search(r"客户端包签名[：:]\s*([0-9a-f]{128})", body)
    assets = [{"name": a.get("name"), "url": a.get("browser_download_url"), "size": a.get("size"),
               "sha256": (a.get("digest") or "").removeprefix("sha256:") or None}
              for a in r.get("assets", [])]
    return {"version": (r.get("tag_name") or "").lstrip("v"), "date": (r.get("published_at") or "")[:10],
            "notes": body[:600], "security": bool(re.search(r"安全|security", body, re.I)),
            "body_sha256": m.group(1) if m else None, "sig": sg.group(1) if sg else None, "assets": assets}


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
            "subs": d["subs"], "auto": bool(d["auto"]), "dev_checkout": dev_checkout(), "checked": d["last_check"],
            **({"staged": d["staged"]["version"]} if d.get("staged") else {}),
            **({"auto_error": d["auto_error"]} if d.get("auto_error") else {}), **({"error": d["error"]} if d.get("error") else {})}


def reminder_once(view: dict) -> str | None:
    """同一版本只提醒一次；之后只在 status 里常驻一行。"""
    if not view.get("newer"):
        return None
    d = load()
    if view["latest"] in d["notified"]:
        return None
    if auto_on(d) and view["latest"] != d["skip"]:
        return None                       # 装完或装不上时再说（PB-104-6）
    if all(v == "off" for v in d["subs"].values()):
        return None
    d["notified"] = (d["notified"] + [view["latest"]])[-20:]
    save(d)
    sec = "（含安全修复）" if view.get("security") else ""
    return (f"有更新：{view['latest']}（{view.get('date')}）{sec}。请原样转告操作员；"
            + ("这份客户端是从 git 克隆运行的，用 git pull 更新" if view.get("dev_checkout") else
               "操作员明确说「更新」后才执行 pb update apply <client|skill|advanced>"))


def status_line() -> dict | None:
    d = load()
    v = _view(d)
    if not v.get("newer"):
        return None
    if auto_on(d) and v["latest"] != d["skip"]:
        text = (f"有新版本 {v['latest']}，自动更新没装上：{d['auto_error']['text']}" if d.get("auto_error") else
                f"有新版本 {v['latest']}，空闲时自动安装")
    else:
        text = f"有新版本 {v['latest']}，操作员要求时再用 pb update apply 更新"
    return {"latest": v["latest"], "date": v["date"], "security": v["security"], "auto": v["auto"], "text": text}


# ------------------------------------------------------------------ 应用与回滚

def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sign_text(version: str, sha256: str) -> bytes:
    return f"pb-release|{version}|{sha256}".encode()


def signed(rel: dict, sha256: str) -> bool:
    """验发布签名（PB-104-3）。没有签名返回 False，签名不对直接报错。"""
    if not rel.get("sig"):
        return False
    from pbcore import objects as O
    if not O.verify(bytes.fromhex(RELEASE_PK), bytes.fromhex(rel["sig"]), sign_text(rel["version"], sha256)):
        raise ValueError("发布签名不对，不更新")
    return True


def _download(version: str | None) -> tuple[dict, zipfile.ZipFile]:
    rel, data = fetch_zip(version)
    return rel, zipfile.ZipFile(io.BytesIO(data))


def fetch_zip(version: str | None = None) -> tuple[dict, bytes]:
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
    rel["signed"], rel["sha256"] = signed(rel, h), h
    if not rel["signed"] and vtuple(rel["version"]) >= SIGNED_SINCE:
        raise ValueError("发布没有签名，不更新")
    return rel, data


def client_root() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def plan(z: zipfile.ZipFile, kind: str, into: str | None) -> list:
    """返回 [(zip 内名字, 目标路径)]。"""
    out = []
    for n in z.namelist():
        if n.endswith("/"):
            continue
        if any(p in ("", ".", "..") for p in n.split("/")) or "\\" in n or ":" in n:
            raise ValueError(f"包里的路径不合规：{n[:60]}")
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
    """操作员明确要求后，或由自动更新（PB-104）调用。先备份旧版，本地改过的 skill 文件不覆盖、列为冲突。"""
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
    done = 0
    try:
        for dst, new in writes:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            done += 1
            _put(dst, new)
            inst["files"][os.path.abspath(dst)] = _sha(new)
    except OSError as e:                          # 写到一半失败：还原（PB-104-5）
        _restore(bdir, manifest[:done])
        return {"ok": False, "error": "write_failed", "message": f"{e.strerror or e}，已还原"}
    inst["version"] = rel["version"]
    if kind == "client":
        d.pop("staged", None)
        d.pop("auto_error", None)
        if version:                               # 手动装指定版本：不再自动换成现在这个最新版
            lt = (d.get("latest") or {}).get("version")
            d["skip"] = lt if lt and vtuple(lt) > vtuple(rel["version"]) else None
    save(d)
    if into:                                      # PBD-37-4：禁用客户端时按它找 skill
        from . import power
        power.remember_skills(into)
    return {"ok": True, "kind": kind, "version": rel["version"], "written": [w[0] for w in writes],
            "conflicts": conflicts, "backup": bdir if manifest else None,
            **({"unsigned": True} if rel.get("signed") is False else {}),
            "rollback": f"pb update rollback {os.path.basename(bdir)}" if manifest else None,
            **({"message": "这些文件本地改过，没有覆盖；操作员决定后加 --overwrite 再跑一次"} if conflicts else {})}


def _put(dst: str, data: bytes) -> None:
    tmp = dst + ".pb-new"
    with open(tmp, "wb") as f:
        f.write(data)
    for i in range(10):
        try:
            return os.replace(tmp, dst)
        except PermissionError:                   # Windows：别的进程正在读
            if i == 9:
                os.unlink(tmp)
                raise
            time.sleep(0.1)


def _restore(bdir: str, files: list) -> list:
    done = []
    for f in files:
        if f["backup"]:
            shutil.copy2(os.path.join(bdir, f["backup"]), f["path"])
        elif os.path.exists(f["path"]):
            os.unlink(f["path"])
        done.append(f["path"])
    return done


# ------------------------------------------------------------------ 自动更新（PB-104）

def try_load(data: bytes, version: str, timeout: float = 90) -> str | None:
    """解到临时目录加载一遍全部入口模块；返回 None 表示可以装，否则是原因。"""
    with tempfile.TemporaryDirectory(prefix="pb-try-") as tmp:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            root = client_root()
            for n, dst in plan(z, "client", None):
                p = os.path.join(tmp, os.path.relpath(dst, root))
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "wb") as f:
                    f.write(z.read(n))
        code = ("import sys;sys.path.insert(0,sys.argv[1]);import pb,pb.cli,pb.daemon,pb.mcp,pb.web;"
                "print(pb.__version__)")
        env = dict(os.environ)                    # 去掉现有客户端目录，免得旧模块顶替新包里缺的
        pp = [x for x in env.get("PYTHONPATH", "").split(os.pathsep) if x and os.path.abspath(x) != root]
        env["PYTHONPATH"] = os.pathsep.join(pp)
        try:
            r = subprocess.run([sys.executable, "-B", "-c", code, tmp], cwd=tmp, env=env, capture_output=True, text=True,
                               timeout=timeout, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            return "新版试加载超时"
        if r.returncode:
            last = (r.stderr.strip().splitlines() or ["未知错误"])[-1][:200]
            m = re.search(r"No module named '([\w.]+)'", last)
            return (f"新版缺少依赖 {m.group(1)}，先运行 pip install -r requirements.txt（用新版包里的这份）" if m
                    else f"新版加载失败：{last}")
        if r.stdout.strip() != version:
            return f"包里的版本 {r.stdout.strip()[:20]} 和发布的 {version} 不一致"
    return None


def stage(fetch=None) -> dict:
    """下载、验签、试加载；通过后存着等空闲时换上。只装更新的、没被跳过的版本。"""
    d = load()
    lt = (d.get("latest") or {}).get("version")
    if not auto_on(d) or not lt or not fetchable(lt) or lt == d["skip"]:
        return {"ok": True, "staged": None}
    err = None
    try:
        rel, data = (fetch or fetch_zip)(None)
        if not signed(rel, _sha(data)):
            err = "发布没有签名"
        elif not fetchable(rel["version"]):
            return {"ok": True, "staged": None}
        else:
            err = try_load(data, rel["version"])
    except Exception as e:
        err = str(e) or type(e).__name__
    d = load()
    if err:
        new = (d.get("auto_error") or {}).get("text") != err
        d["auto_error"] = {"version": lt, "text": err, "t": int(time.time())}
        save(d)
        return {"ok": False, "error": "stage_failed", "message": err, "new": new}
    base = os.path.join(pb_home(), "staged")
    os.makedirs(base, exist_ok=True)
    p = os.path.join(base, f"{rel['version']}.zip")
    for old in os.listdir(base):
        if old.endswith(".zip") and os.path.join(base, old) != p:
            os.unlink(os.path.join(base, old))
    _put(p, data)
    d["staged"] = {"version": rel["version"], "path": p, "sig": rel["sig"], "sha256": _sha(data),
                   "notes": rel.get("notes", "")[:300]}
    d.pop("auto_error", None)
    save(d)
    return {"ok": True, "staged": rel["version"]}


def _lock():
    p = os.path.join(pb_home(), "update.lock")
    try:
        if time.time() - os.path.getmtime(p) > 600:    # 上次更新中途被杀掉
            os.unlink(p)
    except OSError:
        pass
    try:
        os.close(os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        return p
    except OSError:
        return None


def swap() -> dict:
    """把存着的新版换上（调用方保证空闲）。装前重新验签，文件在磁盘上被动过就不装。"""
    lk = _lock()
    if not lk:
        return {"ok": False, "error": "busy"}
    try:
        d = load()
        st = d.get("staged")
        if not st or not auto_on(d) or not fetchable(st["version"]):
            if st:
                d.pop("staged", None)
                save(d)
            return {"ok": False, "error": "nothing"}

        def fetch(_):
            with open(st["path"], "rb") as f:
                data = f.read()
            rel = {"version": st["version"], "sig": st["sig"]}
            rel["signed"] = signed(rel, _sha(data))
            if not rel["signed"]:
                raise ValueError("发布没有签名")
            return rel, zipfile.ZipFile(io.BytesIO(data))
        frm = disk_version()
        r = apply("client", fetch=fetch)
        if not r["ok"]:
            d = load()
            d.pop("staged", None)
            d["auto_error"] = {"version": st["version"], "text": r.get("message") or r["error"], "t": int(time.time())}
            save(d)
            return r
        d = load()
        if frm != st["version"]:                   # 只是补齐文件时不说「已更新」
            d["just"] = {"from": frm, "to": st["version"], "notes": st["notes"], "t": int(time.time())}
        save(d)
        try:
            os.unlink(st["path"])
        except OSError:
            pass
        return r
    finally:
        os.unlink(lk)


def disk_version() -> str:
    try:
        with open(os.path.join(client_root(), "pb", "__init__.py"), encoding="utf-8") as f:
            m = re.search(r'^__version__ = "([\d.]+)"', f.read(), re.M)
        return m.group(1) if m else __version__
    except OSError:
        return __version__


def welcome(seen: dict) -> str | None:
    """守护进程启动时说一次：刚更新到新版，或第一次带着自动更新启动。seen 是本仓库自己的状态。"""
    d = load()
    j = d.get("just")
    if j and j["to"] == __version__ and seen.get("updated_to") != j["to"]:
        return (f"客户端已自动更新：{j['from']} → {j['to']}。请转告操作员。更新说明：{j['notes'].strip()[:200]}……"
                f"不合适可以 pb update rollback 回退，pb update auto off 关闭自动更新。"
                f"重开 agent 会话后才看得到新工具；skill 没有自动换，需要时 pb update apply skill|advanced --into <目录>")
    miss = incomplete()
    if miss and not auto_on(d) and not dev_checkout():
        return (f"客户端文件不全（缺 {'、'.join(miss)}），点对点协作时当不了主持。请转告操作员，答应后执行 pb update apply client 补齐")
    if auto_on(d) and not d.get("auto_told"):
        return "客户端自动更新默认开启：每天检查一次，有新版在空闲时自动安装，旧版会备份。请转告操作员；不想要就 pb update auto off"
    return None


def welcomed(seen: dict) -> None:
    """welcome 的内容送到 agent 手里后才记下，守护进程在这之前重启也不会漏说。"""
    d = load()
    j = d.get("just")
    if j and j["to"] == __version__ and seen.get("updated_to") != j["to"]:
        seen["updated_to"] = j["to"]
    elif not incomplete() and auto_on(d) and not d.get("auto_told"):
        d["auto_told"] = True
        save(d)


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
    done = _restore(bdir, m["files"])
    d = load()
    if m["kind"] == "client":
        d["skip"] = m.get("to")                   # 回退过的版本不再自动装（PB-104-5）
        d.pop("staged", None)
        d.pop("just", None)
    d["installed"].pop(m["kind"], None)
    save(d)
    return {"ok": True, "restored": done, "to": m.get("from")}

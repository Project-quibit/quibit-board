# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""启用和禁用整个客户端（PB-108、PBD-37）。禁用时停掉本机所有守护进程，把高级 skill 从 agent 的 skill 目录里收起来。"""

from __future__ import annotations

import os
import shutil
import time

from .localstore import pb_home, read_json, write_json

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAME = "quibit-board"                              # 只收高级 skill；基础 skill 不依赖客户端，始终可用
SKILL_DIRS = (".claude", ".agents", ".codex", ".cursor", ".github", ".gemini", ".windsurf")
MESSAGE = "协作板客户端已禁用。操作员要用时运行 pb on 启用。"


def _p(name: str) -> str:
    return os.path.join(pb_home(), name)


def disabled() -> bool:
    return os.path.exists(_p("disabled.json"))


def remember_repo(repo: str) -> None:
    """守护进程启动时记下仓库，禁用时按它找各仓库里的 skill。"""
    p, repo = _p("repos.json"), os.path.abspath(repo)
    rs = [x for x in read_json(p, []) or [] if isinstance(x, str)]
    if repo not in rs:
        write_json(p, (rs + [repo])[-200:])


def remember_skills(into: str) -> None:
    """pb update apply … --into 装过的目录。"""
    p, into = _p("skills.json"), os.path.abspath(into)
    ds = [x for x in read_json(p, []) or [] if isinstance(x, str)]
    if into not in ds:
        write_json(p, (ds + [into])[-200:])


def ours(d: str) -> bool:
    try:
        with open(os.path.join(d, "SKILL.md"), encoding="utf-8") as f:
            head = f.read(4000)
    except OSError:
        return False
    return f"name: {NAME}" in head and "逑比德协作板" in head


def found(repo: str | None) -> list:
    bases = [x for x in read_json(_p("skills.json"), []) or [] if isinstance(x, str)]
    repos = [x for x in read_json(_p("repos.json"), []) or [] if isinstance(x, str)] + ([os.path.abspath(repo)] if repo else [])
    for r in repos + [os.path.expanduser("~")]:
        bases += [os.path.join(r, d, "skills") for d in SKILL_DIRS]
    out = []
    for b in dict.fromkeys(os.path.abspath(x) for x in bases):
        d = os.path.join(b, NAME)
        if os.path.isdir(d) and ours(d) and d not in out:
            out.append(d)
    return out


def _live(repos) -> list:
    from .ipc import Client
    out = []
    for r in repos:
        try:
            c = Client(r, autostart=False, timeout=3)
            c.connect()
            c.close()
            out.append(r)
        except Exception:
            pass                                       # 没在跑
    return out


def _wait_gone(repos, timeout=8.0) -> int:
    """开关文件写下后，守护进程 2 秒内自己保存退出（PBD-37-2）；数一数退了几个。"""
    from .ipc import pb_dir_of
    end, left = time.time() + timeout, list(repos)
    while left and time.time() < end:
        left = [r for r in left if os.path.exists(os.path.join(pb_dir_of(r), "daemon.json"))]
        if left:
            time.sleep(0.2)
    return len(repos) - len(left)


def off(repo: str | None = None) -> dict:
    if disabled():
        st = read_json(_p("disabled.json"), {}) or {}
        return {"ok": True, "already": True, "stopped": 0, "skills": [x["from"] for x in st.get("skills") or []], "message": "客户端本来就是禁用的"}
    repos = [x for x in read_json(_p("repos.json"), []) or [] if isinstance(x, str)] + ([os.path.abspath(repo)] if repo else [])
    live = _live(dict.fromkeys(repos))
    moved, stamp = [], time.strftime("%Y%m%d-%H%M%S")
    for i, d in enumerate(found(repo)):
        to = os.path.join(_p("off"), "skills", f"{stamp}-{i}", NAME)
        os.makedirs(os.path.dirname(to), exist_ok=True)
        shutil.move(d, to)
        moved.append({"from": d, "to": to})
    write_json(_p("disabled.json"), {"at": time.time(), "skills": moved})
    return {"ok": True, "stopped": _wait_gone(live), "skills": [x["from"] for x in moved]}


def on(repo: str | None = None, into: str | None = None) -> dict:
    st = read_json(_p("disabled.json"), {}) or {}
    back, kept = [], []
    for x in st.get("skills") or []:
        if os.path.exists(x["from"]):
            kept.append(x["to"])                       # 禁用期间又装过一份：保留现在的，旧的留着
            continue
        if os.path.isdir(x["to"]):
            os.makedirs(os.path.dirname(x["from"]), exist_ok=True)
            shutil.move(x["to"], x["from"])
            back.append(x["from"])
    out = {"ok": True, "was_off": disabled(), "skills": back, **({"kept_aside": kept} if kept else {})}
    if os.path.exists(_p("disabled.json")):
        os.unlink(_p("disabled.json"))
    if into:                                           # 另外装一份到指定目录
        src, dst = os.path.join(ROOT, "skill", NAME), os.path.join(os.path.abspath(into), NAME)
        if os.path.exists(dst):
            out["into"] = {"ok": False, "error": "exists", "path": dst}
        elif not os.path.isdir(src):
            out["into"] = {"ok": False, "error": "no_bundle", "message": "这份客户端没带 skill，用 pb update apply advanced --into <目录> 装"}
        else:
            shutil.copytree(src, dst)
            remember_skills(into)
            out["into"] = {"ok": True, "path": dst}
    return out


def status() -> dict:
    st = read_json(_p("disabled.json"), {}) or {}
    return {"ok": True, "enabled": not disabled(), **({"since": st.get("at"), "skills_aside": [x["from"] for x in st.get("skills") or []]} if disabled() else {})}

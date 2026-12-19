# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""待推送检查（PB-94 / PBD-33）：本仓各远程落后多少、上游仓本地改了多少。

全部在本机算：只读本机 git 和 .git/pb/upstream.json，不 fetch、不联网、不上传。
"""

from __future__ import annotations

import json
import os
import subprocess

TIMEOUT = 5


def kind_of(url: str) -> str:
    u = (url or "").lower()
    if "huggingface.co" in u or u.startswith("hf:"):
        return "huggingface"
    if "github.com" in u or u.startswith("gh:"):
        return "github"
    if "gitlab" in u or u.startswith("gl:"):
        return "gitlab"
    return "other"


def _git(top: str, *args) -> str | None:
    from .gitlayer import _base_env   # 去掉 GIT_DIR、GIT_INDEX_FILE 等，守护进程里可能带着
    env = dict(_base_env(), LC_ALL="C")
    try:
        r = subprocess.run(["git", "--no-optional-locks", "-C", top, *args], capture_output=True, timeout=TIMEOUT, env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None


def _repo(top: str, prefix: str = "") -> tuple[list, int]:
    out = _git(top, "remote", "-v") or ""
    urls = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] not in urls.values():
            urls.setdefault(parts[0], parts[1])
    branch = (_git(top, "symbolic-ref", "-q", "--short", "HEAD") or "").strip()
    up = (_git(top, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}") or "").strip()
    remotes = []
    for name, url in urls.items():
        r = {"name": prefix + name, "kind": kind_of(url), "branch": branch, "ahead": 0, "behind": 0}
        if branch and up.startswith(name + "/"):
            c = (_git(top, "rev-list", "--left-right", "--count", "@{u}...HEAD") or "").split()
            if len(c) == 2:
                r["behind"], r["ahead"] = int(c[0]), int(c[1])
            r["upstream"] = up
        else:
            c = (_git(top, "rev-list", "--count", "HEAD", "--not", f"--remotes={name}") or "").strip()
            r["unpushed"] = int(c) if c.isdigit() else 0
        remotes.append(r)
    st = _git(top, "status", "--porcelain", "--untracked-files=normal") or ""
    dirty = sum(1 for ln in st.splitlines() if ln.strip())
    return remotes, dirty


def _children(top: str) -> list[str]:
    """code/.git、docs/.git 并列的双仓项目：父目录下一层的独立仓。"""
    try:
        names = sorted(os.listdir(top))
    except OSError:
        return []
    return [n for n in names if n not in (".git", ".pb") and os.path.isdir(os.path.join(top, n, ".git"))]


def _upstreams(top: str, pb_dir: str) -> list:
    try:
        man = json.load(open(os.path.join(pb_dir, "upstream.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return []
    res = []
    for canon, rec in man.items():
        if canon == "site" or not isinstance(rec, dict):
            continue
        into = rec.get("into") or ""
        changed = 0
        for rel, old in (rec.get("files") or {}).items():
            if not isinstance(old, list) or len(old) != 4:
                continue
            try:
                st = os.stat(os.path.join(top, into, rel))
            except OSError:
                continue
            if st.st_size != old[2] or st.st_mtime_ns != old[3]:
                changed += 1
        res.append({"name": canon, "kind": kind_of(canon), "into": into, "changed": changed})
    return res


def pending(r: dict) -> bool:
    return bool(r.get("dirty") or any(x.get("ahead") or x.get("unpushed") for x in r.get("remotes", []))
                or any(u.get("changed") for u in r.get("upstreams", [])))


def line(r: dict) -> str:
    parts = []
    if r.get("dirty"):
        parts.append(f"{r['dirty']} 个文件没提交")
    for x in r.get("remotes", []):
        n = x.get("ahead") or x.get("unpushed") or 0
        if n:
            parts.append(f"领先 {x['name']}（{x['kind']}）{n} 个提交")
        if x.get("behind"):
            parts.append(f"落后 {x['name']} {x['behind']} 个提交")
    for u in r.get("upstreams", []):
        if u.get("changed"):
            parts.append(f"上游 {u['name']} 本地改了 {u['changed']} 个文件（是否自己的仓、要不要推回去由操作员判断）")
    if not parts:
        return "待推送：都已推送" if r.get("remotes") else "待推送：本仓没有配置远程"
    return "待推送：" + "；".join(parts) + "。推送前先问操作员"


def check(top: str, pb_dir: str) -> dict:
    remotes, dirty = _repo(top)
    for c in _children(top):
        rr, dd = _repo(os.path.join(top, c), c + ":")
        remotes += rr
        dirty += dd
    r = {"remotes": remotes, "dirty": dirty, "upstreams": _upstreams(top, pb_dir)}
    r["pending"] = pending(r)
    r["line"] = line(r)
    return r


def key(r: dict) -> str:
    """提醒去重用：内容一样就算同一条；未提交文件只看有没有，数量每步都在变。"""
    return json.dumps([bool(r.get("dirty")), [(x["name"], x.get("ahead"), x.get("unpushed")) for x in r.get("remotes", [])],
                       [(u["name"], u.get("changed")) for u in r.get("upstreams", [])]], ensure_ascii=False)

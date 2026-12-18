# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""按 CODEOWNERS 生成默认工作区（PBG-33-17）：只作初值，之后按 PB-50 照常变化。"""
from __future__ import annotations

import os

LOCATIONS = (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS")


def find(top: str):
    for rel in LOCATIONS:
        p = os.path.join(top, *rel.split("/"))
        if os.path.isfile(p):
            return p
    return None


def to_glob(pat: str) -> str:
    """CODEOWNERS 的写法换成本项目的 glob：开头的 / 表示仓库根，结尾的 / 表示整个目录，不带 / 的名字在任意层。"""
    anchored = "/" in pat.rstrip("/")            # 同 gitignore：开头或中间有 / 就从仓库根算
    p = pat.lstrip("/")
    if p.endswith("/"):
        p += "**"
    if not anchored:
        p = "**/" + p
    return p or "**"


def owned_globs(text: str, who: set) -> list:
    """who：本人的写法集合（如 @login、邮箱、@org/team），大小写不敏感。返回本人负责的 glob 列表。"""
    who = {w.lower() for w in who if w}
    out = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        pat, owners = parts[0], {o.lower() for o in parts[1:]}
        if owners & who:
            g = to_glob(pat)
            if g not in out:
                out.append(g)
    return out[:32]


def default_area(top: str, who: set):
    p = find(top)
    if not p or not who:
        return None
    with open(p, encoding="utf-8", errors="replace") as f:
        g = owned_globs(f.read(), who)
    return g or None

# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 白板协作服务 https://quibit.work

"""租约 glob 匹配（PBO-10，对应 PBG-11-1）。支持 `**`、`*`、`?`，路径分隔符统一为 `/`。"""

from __future__ import annotations

import re
from functools import lru_cache


@lru_cache(maxsize=1024)
def _compile(pattern: str):
    i, out = 0, ["^"]
    while i < len(pattern):
        c = pattern[i]
        if c == "*":
            if pattern[i:i + 3] == "**/":
                out.append("(?:.*/)?")
                i += 3
                continue
            if pattern[i:i + 2] == "**":
                out.append(".*")
                i += 2
                continue
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        else:
            out.append(re.escape(c))
        i += 1
    out.append("$")
    return re.compile("".join(out))


def match(pattern: str, path: str) -> bool:
    return bool(_compile(pattern).match(path))


def literal_prefix(pattern: str) -> str:
    m = re.search(r"[*?]", pattern)
    return pattern if m is None else pattern[: m.start()]


def overlap(a: str, b: str) -> bool:
    """两个 glob 是否可能重叠。保守判定：任一方的字面前缀是另一方的前缀就算重叠。"""
    pa, pb = literal_prefix(a), literal_prefix(b)
    return pa.startswith(pb) or pb.startswith(pa)

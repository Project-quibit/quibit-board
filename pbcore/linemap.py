# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 白板协作服务 https://quibit.work

"""按行判定冲突（PBG-34）：改动块、坐标换算、重叠判断。

块（hunk）= [a0, a1, b0, b1]：旧文件的 [a0, a1) 行换成新文件的 [b0, b1) 行，0 起、左闭右开。
纯插入时 a0 == a1，纯删除时 b0 == b1。两次改动只有改到同一行（或在同一处插入）才算冲突，
同一个文件里的不同行一律自动合并。
"""
from __future__ import annotations

import difflib

HUNKS_MAX = 32


def _lines(data: bytes | None) -> list:
    if not data:
        return []
    return data.decode("utf-8", "replace").splitlines()


def hunks(old: bytes | None, new: bytes | None) -> list:
    """旧内容 → 新内容的改动块列表；超过 HUNKS_MAX 块时把最近的相邻块并起来。"""
    a, b = _lines(old), _lines(new)
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    out = [[i1, i2, j1, j2] for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag != "equal"]
    while len(out) > HUNKS_MAX:
        k = min(range(len(out) - 1), key=lambda i: out[i + 1][0] - out[i][1])
        x, y = out[k], out[k + 1]
        out[k: k + 2] = [[x[0], y[1], x[2], y[3]]]
    return out


def valid(h) -> bool:
    if not isinstance(h, list) or len(h) > HUNKS_MAX:
        return False
    last = -1
    for x in h:
        if not (isinstance(x, list) and len(x) == 4 and all(isinstance(v, int) and v >= 0 for v in x)):
            return False
        if x[0] > x[1] or x[2] > x[3] or x[0] < last:
            return False
        last = x[1]
    return True


def old_ranges(h: list) -> list:
    return [(x[0], x[1]) for x in h]


def overlap(r1: list, r2: list) -> list:
    """两组旧坐标范围里改到同一行的那些对。空范围（纯插入）落在对方范围内部或同一插入点也算。"""
    hit = []
    for s1, e1 in r1:
        for s2, e2 in r2:
            if s1 < e2 and s2 < e1:
                hit.append([max(s1, s2), min(e1, e2)])
            elif s1 == e1 and s2 == e2 and s1 == s2:
                hit.append([s1, s1])
            elif s1 == e1 and s2 < s1 < e2 or s2 == e2 and s1 < s2 < e1:
                p = s1 if s1 == e1 else s2
                hit.append([p, p])
    return hit


def map_line(n: int, h: list, forward: bool = True, end: bool = False) -> int:
    """把一行的坐标从改动前换到改动后（forward）或反过来。落在改动块里的起点贴到块的开头，
    终点（end=True，开区间）贴到块的结尾，这样换算后的范围盖住整个块。"""
    shift = 0
    for a0, a1, b0, b1 in h:
        s0, s1, t0, t1 = (a0, a1, b0, b1) if forward else (b0, b1, a0, a1)
        if end and s0 < n <= s1:
            return t1
        if n < s0 or (end and n == s0):
            break
        if n < s1:
            return t0
        shift = t1 - s1
    return n + shift


def map_ranges(rs: list, h: list, forward: bool = True) -> list:
    out = []
    for s, e in rs:
        ns = map_line(s, h, forward)
        ne = map_line(e, h, forward, end=True) if e > s else ns
        out.append((ns, max(ns, ne)))
    return out

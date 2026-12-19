# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work
"""PB-99 / PBT-4：互联模式下的主持选举（先承诺后揭示）。纯逻辑，不碰网络。

组 = 开着 p2p 且两两打通的设备。成员变化时 term + 1：
1. 每台设备出 commit{term, h}，h = SHA-256(rnd)；
2. 收齐后出 reveal{term, rnd}，核对哈希；
3. 随机池 = 没关闭与服务器数据交换的组员；全员关闭或组织锁定时为全部组员；
4. 主持 = 池中使 SHA-256(term ‖ 全部 rnd 按设备 ID 排序 ‖ dev) 最小的设备；
5. 拒不揭示或揭示不符的设备本轮出局。
"""
from __future__ import annotations

import hashlib
import secrets


def new_round() -> tuple[bytes, bytes]:
    """返回 (rnd, h)：rnd 先留在本机，h 发出去。"""
    rnd = secrets.token_bytes(32)
    return rnd, hashlib.sha256(rnd).digest()


def _score(term: int, mix: bytes, dev: str) -> bytes:
    return hashlib.sha256(term.to_bytes(8, "big") + mix + dev.encode()).digest()


def elect(term: int, commits: dict, reveals: dict, server_off: dict, locked: bool = False) -> dict:
    """commits/reveals：dev -> bytes；server_off：dev -> bool。

    返回 {"host", "pool", "out", "all_off"}；没有可选的设备时 host 为 None。
    """
    out = sorted(d for d in commits if d not in reveals or hashlib.sha256(reveals[d]).digest() != commits[d])
    ok = sorted(d for d in commits if d not in out)
    all_off = locked or (bool(ok) and all(server_off.get(d) for d in ok))
    pool = ok if all_off else [d for d in ok if not server_off.get(d)]
    if not pool:
        return {"host": None, "pool": [], "out": out, "all_off": all_off}
    mix = b"".join(reveals[d] for d in ok)
    host = min(pool, key=lambda d: _score(term, mix, d))
    return {"host": host, "pool": pool, "out": out, "all_off": all_off}


def need_reelect(host: str | None, server_off: dict, locked: bool, members: list) -> bool:
    """PBT-5-2：主持掉线或关闭与服务器数据交换（而组里还有人开着）时重选。"""
    if host is None or host not in members:
        return True
    if locked:
        return False
    return bool(server_off.get(host)) and any(not server_off.get(d) for d in members)

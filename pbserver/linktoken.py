# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""网站进程与协调服务之间的本机接口令牌（PBS-45）。"""

from __future__ import annotations

import hmac


def read_token(path: str | None) -> str | None:
    if not path:
        return None
    with open(path, encoding="utf-8") as f:
        t = f.read().strip()
    if len(t) < 32:
        raise ValueError("link token too short")
    return t


def token_ok(expected: str | None, got: str | None) -> bool:
    return expected is None or (got is not None and hmac.compare_digest(expected.encode(), got.encode()))

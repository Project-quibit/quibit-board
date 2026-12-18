# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""PB-71/74. Bounded content envelopes."""

import zlib
from . import cbor, globs

LIMIT = 8 << 20
MANUAL = (
    "设计手册/**",
    "design/**",
    "docs/**",
    "goal.md",
    "bug hotspot.md",
    "handoff/**",
)


def allowed(path, mode, extra=()):
    return mode == "site" or any(globs.match(g, path) for g in (*MANUAL, *extra))


def decode(data):
    z = zlib.decompressobj()
    raw = z.decompress(data, LIMIT + 1)
    if not z.eof or z.unused_data or len(raw) > LIMIT:
        raise ValueError("invalid patch")
    result = cbor.loads(raw, canonical=True)
    if not isinstance(result, dict) or len(result) > 1024:
        raise ValueError("invalid map")
    return result

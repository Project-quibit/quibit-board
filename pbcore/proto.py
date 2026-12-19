# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""同步协议常量与档位参数（PBO-11，对应 PBG-8-6、PBG-11、PBG-12、PBG-13、PBG-16、PBG-18-4）。"""

from __future__ import annotations

import copy

from . import cbor

SUBPROTOCOL = "pbg.1"
PROTO_MIN = (1, 0)
PROTO_MAX = (1, 0)
MAX_MESSAGE = 1 << 20  # 单条 WebSocket 消息 ≤ 1 MB（PBG-5）

# 档位默认值。服务端可用配置文件整体覆盖（测试里会把间隔调小）。
TIERS_DEFAULT = {
    "free": {
        "window": 2.0,  # 统合窗口最短间隔（秒）
        "bundle_rate": 0.5,  # 批数桶：平均（批/秒）
        "bundle_cap": 10,  # 批数桶：容量
        "byte_rate": 0,  # 字节桶：免费版不设
        "byte_cap": 0,
        "patches": True,
        "slots": 3,
    },
    "paid": {
        "window": 0.2,
        "bundle_rate": 1.0,
        "bundle_cap": 20,
        "byte_rate": 50_000,
        "byte_cap": 8_000_000,
        "patches": True,
        "slots": None,  # 不限
    },
}

SERVER_DEFAULT = {
    "lease_ttl": 90,  # PBG-11-3
    "lease_renew": 30,
    "lease_max": 256,  # PBG-11-5
    "lease_glob_max": 16,
    "slot_idle": 1800,  # PBG-12-3：30 分钟
    "nonce_ttl": 60,  # PBG-18-3
    "group_commit_ms": 20,  # PBG-10-3
    "group_commit_max": 200,
    "checkpoint_every": 256,  # PBG-10-4
    "send_queue_bytes": 2 * 1024 * 1024,  # PBG-14-4
    "restart_lease_grace": 60,  # PBG-30-1
    "lease_sweep": 1.0,
    "pull_max": 500,
    "area_cooldown": 600,  # PB-50-3：工作区变化的冷却时间（秒）
    "area_overlap_max": 4,  # PB-102-5：同一处最多几个工作区重叠
    "area_always": ["设计手册/**", "design/**"],  # PB-41：手册是所有工作区的共同部分
    "tiers": TIERS_DEFAULT,
}


def server_config(overrides: dict | None = None) -> dict:
    cfg = copy.deepcopy(SERVER_DEFAULT)
    if overrides:
        for k, v in overrides.items():
            if k == "tiers":
                for tier, params in v.items():
                    cfg["tiers"].setdefault(tier, {}).update(params)
            else:
                cfg[k] = v
    return cfg


def pack(msg: dict) -> bytes:
    return cbor.dumps(msg, allow_float=True)


def unpack(data: bytes) -> dict:
    m = cbor.loads(data, canonical=False)
    if not isinstance(m, dict) or not isinstance(m.get("t"), str):
        raise cbor.CBORError("message must be a map with type t")
    return m


def choose_version(cmin, cmax):
    """PBG-18-4：选双方都支持的最高版本；主版本不兼容返回 None。"""
    lo = max(tuple(cmin), PROTO_MIN)
    hi = min(tuple(cmax), PROTO_MAX)
    if lo > hi:
        return None
    return hi


def version_str(v) -> str:
    return f"{v[0]}.{v[1]}"

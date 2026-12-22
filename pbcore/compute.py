# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""算力调度的共用部分（CA、PBC-19、PBS-53）：签名信封、任务特征、参数替换。纯计算，不联网、不落盘。"""

from __future__ import annotations

import math
import os
import re
import time

from . import comfy as C, objects as O

TAG = b"quibit-compute-1\0"
MAX_ENV = 640 * 1024                            # CA-3-3
MAX_TTL = 24 * 3600
SKEW = 120
CHUNK = 512 * 1024                              # 结果分块（CA-13）
MAX_FILE, MAX_FILES, MAX_RUN, KEEP = 50 * 1024 * 1024, 100, 200 * 1024 * 1024, 72 * 3600   # CA-13-4、5
ROLES = ("client", "agent", "node")
KINDS = {"run": "agent", "cancel": "agent", "hello": "agent", "beat": "agent", "update": "client",
         "start": "node", "stop": "node", "ask": "node", "report": "client"}   # 种类 -> 收件角色
REPLACE = ("hello", "beat")                     # 没取走的旧消息由新的替换
ID = re.compile(r"[0-9a-f]{32}")
FIELDS = {"v", "kind", "from", "to", "role", "region", "id", "t", "exp", "body", "sig"}


def make(priv, kind: str, to: str, region: str, body: dict, ttl: float = MAX_TTL, now=None) -> dict:
    now = time.time() if now is None else now
    m = {"v": 1, "kind": kind, "from": O.pub_bytes(priv).hex(), "to": to, "role": KINDS[kind], "region": region,
         "id": os.urandom(16).hex(), "t": round(now, 3), "exp": round(now + min(ttl, MAX_TTL), 3), "body": body}
    m["sig"] = O.sign(priv, TAG + C.canon(m).encode("utf-8")).hex()
    if len(C.canon(m).encode("utf-8")) > MAX_ENV:
        raise C.ComfyError("too_big", f"一封信不能超过 {MAX_ENV // 1024} KB")
    return m


def opened(m, *, kind=None, to=None, region=None, now=None) -> dict:
    """核对格式、签名和时间，返回原信封；不合格抛 ComfyError。发件人可不可信由调用方判断。"""
    now = time.time() if now is None else now
    num = lambda x: type(x) in (int, float) and math.isfinite(x)
    try:
        ok = (isinstance(m, dict) and set(m) == FIELDS and m["v"] == 1 and m["kind"] in KINDS and m["role"] == KINDS[m["kind"]]
              and C.HASH.fullmatch(m["from"]) and C.HASH.fullmatch(m["to"]) and isinstance(m["region"], str) and ID.fullmatch(m["id"])
              and num(m["t"]) and num(m["exp"]) and 0 < m["exp"] - m["t"] <= MAX_TTL + 1 and isinstance(m["body"], dict)
              and re.fullmatch(r"[0-9a-f]{128}", m["sig"]) and len(C.canon(m).encode("utf-8")) <= MAX_ENV)
    except (TypeError, ValueError, KeyError, RecursionError):
        ok = False
    if not ok:
        raise C.ComfyError("bad_envelope", "信封格式不对")
    if not O.verify(bytes.fromhex(m["from"]), bytes.fromhex(m["sig"]), TAG + C.canon({k: v for k, v in m.items() if k != "sig"}).encode("utf-8")):
        raise C.ComfyError("bad_signature", "信封签名不对，可能被改过")
    if kind and m["kind"] != kind or to and m["to"] != to or region and m["region"] != region:
        raise C.ComfyError("wrong_target", "这封信不是给这里的")
    if m["exp"] < now or m["t"] > now + SKEW:
        raise C.ComfyError("expired", "信封已过期，或发件方时钟不对")
    return m


def loads(text):
    """信封比单个工作流大，不能用 C.loads 的上限；其余规则相同。"""
    import json

    def pairs(p):
        d = dict(p)
        if len(d) != len(p):
            raise ValueError("dup")
        return d

    def bad(_):
        raise ValueError("nan")
    try:
        if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_ENV:
            raise ValueError
        return json.loads(text, object_pairs_hook=pairs, parse_constant=bad)
    except (ValueError, RecursionError):
        raise C.ComfyError("bad_envelope", "信封格式不对") from None


# ------------------------------------------------------------------ 任务

def family(workflow: dict) -> str:
    """CA-6-1：节点类型 + 模型清单。改提示词、种子、步数仍是同一类。"""
    return C.sha(C.canon([sorted(n["class_type"] for n in workflow.values()), C.requires(workflow, [])["models"]]))[:16]


def models_key(workflow: dict) -> str:
    m = C.requires(workflow, [])["models"]
    return C.sha(C.canon(m))[:16] if m else ""


def units(workflow: dict) -> float:
    """工作量：步数 × 百万像素 × 张数。读不出的按 1024×1024、1 张、20 步。"""
    num = lambda v: v if type(v) in (int, float) and math.isfinite(v) and v > 0 else None
    steps, area = 0.0, 0.0
    for n in workflow.values():
        i = n["inputs"]
        if s := num(i.get("steps")):
            steps += min(s, 10000)
        w, h = num(i.get("width")), num(i.get("height"))
        if w and h:
            area = max(area, min(w * h, 1 << 30) / (1 << 20) * min(num(i.get("batch_size")) or 1, 4096) * min(num(i.get("length")) or 1, 4096))
    return max((steps or 20.0) * (area or 1.0), 0.01)


def repeatable(workflow: dict, asked: bool) -> bool:
    """CA-5-1：只含内置的本地节点，或发起人说可以重复。"""
    return bool(asked) or all(n["class_type"] in C.CORE for n in workflow.values())


def slash(name: str) -> str:
    """Windows 和 Linux 上子目录的写法不同，比对时统一。"""
    return name.replace("\\", "/")


def file_name(x) -> str:
    """结果文件名：只留文件名，去掉各系统不允许的写法。"""
    x = re.sub(r"[^\w.-]", "_", slash(str(x)).rsplit("/", 1)[-1])[-120:].strip(".") or "file"
    return "_" + x if C._RESERVED.fullmatch(x.split(".")[0]) else x


def prepare(req: dict) -> dict:
    """拆开 run 请求：验工作流签名、替换参数、再查一遍。返回 {name, hash, workflow, classes, models, findings…}。"""
    b = req["body"]
    if not {"doc", "params", "priority", "may_repeat"} == set(b) or not isinstance(b["params"], dict) or b["priority"] not in (0, 1, 2) \
            or type(b["priority"]) is not int or type(b["may_repeat"]) is not bool:
        raise C.ComfyError("bad_request", "运行请求格式不对")
    p = C.unseal(b["doc"])
    w = {k: {**n, "inputs": dict(n["inputs"])} for k, n in p["workflow"].items()}
    if not w:
        raise C.ComfyError("bad_request", "空白工作流不能运行")
    for k, v in b["params"].items():
        q = p["params"].get(k)
        if q is None:
            raise C.ComfyError("bad_param", f"没有登记参数 {str(k)[:60]}")
        if not C.fits(q, v):
            raise C.ComfyError("bad_param", f"参数 {k} 的类型或范围不对")
        w[q["node"]]["inputs"][q["input"]] = v
    f = C.check(w, p["params"], p["requires"]["custom_nodes"])
    if C.having(f, "error", "block"):
        raise C.ComfyError("blocked", "工作流里有不允许的内容", findings=C.having(f, "error", "block"))
    return {"name": p["name"], "hash": p["hash"], "workflow": w, "classes": sorted({n["class_type"] for n in w.values()}),
            "models": sorted({slash(m) for m in C.requires(w, [])["models"]}), "findings": f, "family": family(w), "models_key": models_key(w), "units": units(w),
            "repeatable": repeatable(w, b["may_repeat"])}

# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""对象层：步、批、内容寻址、签名、日志哈希（PBO-1 至 PBO-8，对应 PBG-5、PBG-6、PBG-10-4、PBG-18、PBG-22-1、PBG-25-2）。"""

from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from . import cbor

OBJ_VERSION = 1
ZERO32 = b"\x00" * 32

# PBG-5 的预算
INTENT_MAX_CHARS = 280
INTENT_MAX_BYTES = 600
FILES_MAX = 64
REFS_MAX = 16
LEASE_MAX = 16
RESOLVES_MAX = 8
CELLS_MAX = 16
PATH_MAX_BYTES = 200
BUNDLE_META_MAX = 16 * 1024  # 批元数据（含步本体）硬上限
STEP_MAX = 12 * 1024  # 单步上限，保证一批至少能装下一步
PATCH_MAX = 512 * 1024
STEP_KINDS = ("edit", "manual", "resolve", "offline_squash", "revert", "git_op", "test")   # revert、git_op：PBG-33-16、33-1；test：PB-53
FILE_OPS = ("A", "M", "D", "R")


class ObjError(ValueError):
    pass


def sha256(b: bytes) -> bytes:
    return hashlib.sha256(b).digest()


# ---------------------------------------------------------------- 身份


def machine_id_from_pub(pub: bytes) -> str:
    """PBG-4-2：machine_id = base32(SHA-256(公钥)) 的前 12 个字符（小写）。"""
    return base64.b32encode(sha256(pub)).decode("ascii").lower()[:12]


def pub_bytes(priv: Ed25519PrivateKey) -> bytes:
    return priv.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )


def priv_bytes(priv: Ed25519PrivateKey) -> bytes:
    return priv.private_bytes(
        serialization.Encoding.Raw,
        serialization.PrivateFormat.Raw,
        serialization.NoEncryption(),
    )


def priv_from_bytes(b: bytes) -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(b)


def sign(priv: Ed25519PrivateKey, msg: bytes) -> bytes:
    return priv.sign(msg)


def verify(pub: bytes, sig: bytes, msg: bytes) -> bool:
    try:
        Ed25519PublicKey.from_public_bytes(pub).verify(sig, msg)
        return True
    except (InvalidSignature, ValueError):
        return False


# ---------------------------------------------------------------- 格子 ID（PBG-25-2，第一版只做文件格和手册条目格）


def file_cell(path: str) -> str:
    return "f:" + sha256(path.encode("utf-8"))[:12].hex()


def manual_cell(path: str, entry: str) -> str:
    return f"m:{path}#{entry}"


def conflict_id(region: str, cell: str, seq_early: int, seq_late: int) -> bytes:
    """PBG-22-1：SHA-256(区域 ‖ 格子 ‖ seq_早 ‖ seq_晚) 的前 16 字节。"""
    return sha256(
        region.encode() + b"\x00" + cell.encode() + b"\x00"
        + seq_early.to_bytes(8, "big") + seq_late.to_bytes(8, "big")
    )[:16]


def log_hash(prev_h: bytes, seq: int, bid: bytes) -> bytes:
    """PBG-10-4：H(seq) = SHA-256(H(seq−1) ‖ seq ‖ bundle_id)，seq 用 8 字节大端。"""
    return sha256(prev_h + seq.to_bytes(8, "big") + bid)


# ---------------------------------------------------------------- 步


def _check_str_list(v, name, maxn):
    if not isinstance(v, list) or len(v) > maxn:
        raise ObjError(f"{name} must be a list of at most {maxn}")
    for x in v:
        if not isinstance(x, (str, bytes)):
            raise ObjError(f"{name} items must be str/bytes")


def validate_step(step: dict) -> None:
    if not isinstance(step, dict):
        raise ObjError("step must be a map")
    if not isinstance(step.get("v"), int):
        raise ObjError("step.v missing")
    intent = step.get("intent", "")
    if not isinstance(intent, str):
        raise ObjError("intent must be text")
    if len(intent) > INTENT_MAX_CHARS or len(intent.encode()) > INTENT_MAX_BYTES:
        raise ObjError("intent too long")
    if step.get("kind") not in STEP_KINDS:
        raise ObjError("bad step kind")
    files = step.get("files", [])
    if not isinstance(files, list) or len(files) > FILES_MAX:
        raise ObjError("files must be a list of at most 64")
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get("path"), str):
            raise ObjError("file entry needs path")
        if len(f["path"].encode()) > PATH_MAX_BYTES:
            raise ObjError("path too long")
        if f.get("op") not in FILE_OPS and f.get("op") != "B":
            raise ObjError("bad file op")
        cells = f.get("cells", [])
        _check_str_list(cells, "cells", CELLS_MAX)
        if "from" in f and (not isinstance(f["from"], str) or len(f["from"].encode()) > PATH_MAX_BYTES):
            raise ObjError("bad rename source")
        if "mode" in f and f["mode"] not in ("100644", "100755", "120000", "160000"):
            raise ObjError("bad mode")
        if "hunks" in f:
            from pbcore import linemap
            if not linemap.valid(f["hunks"]):
                raise ObjError("bad hunks")
    _check_str_list(step.get("refs", []), "refs", REFS_MAX)
    _check_str_list(step.get("lease", []), "lease", LEASE_MAX)
    _check_str_list(step.get("resolves", []), "resolves", RESOLVES_MAX)
    rv = step.get("reverts", [])
    if not isinstance(rv, list) or len(rv) > RESOLVES_MAX or not all(isinstance(x, (bytes, bytearray)) and len(x) == 32 for x in rv):
        raise ObjError("reverts must be step ids")
    tst = step.get("test")
    if tst is not None and not (isinstance(tst, dict) and tst.get("result") in ("pass", "fail", "run")
                                and isinstance(tst.get("cmd", ""), str) and len(tst.get("cmd", "")) <= 300
                                and isinstance(tst.get("ms", 0), int)):
        raise ObjError("bad test record")
    g = step.get("git")
    if g is not None and not (isinstance(g, dict) and all(isinstance(k, str) and isinstance(v, (str, bool)) for k, v in g.items()) and len(g) <= 8):
        raise ObjError("bad git op")


def encode_step(step: dict) -> bytes:
    validate_step(step)
    b = cbor.dumps(step)
    if len(b) > STEP_MAX:
        raise ObjError("step too large")
    return b


def step_id(step_bytes: bytes) -> bytes:
    return sha256(step_bytes)


# ---------------------------------------------------------------- 批

BUNDLE_FIELDS_REQUIRED = ("v", "region", "machine", "mseq", "prev", "base_seq", "t_client", "steps")


def encode_bundle(meta: dict) -> bytes:
    """批的规范编码，不含 sig（PBG-6-2）。"""
    if "sig" in meta:
        raise ObjError("sig must not be inside the hashed bundle")
    return cbor.dumps(meta)


def bundle_id(meta_bytes: bytes) -> bytes:
    return sha256(meta_bytes)


def make_bundle(*, region: str, machine: str, mseq: int, prev: bytes, base_seq: int,
                t_client: int, step_ids: list, wip: str = "", patch_ref: bytes = b"") -> dict:
    return {
        "v": OBJ_VERSION,
        "region": region,
        "machine": machine,
        "mseq": mseq,
        "prev": prev,
        "base_seq": base_seq,
        "t_client": t_client,
        "steps": list(step_ids),
        "wip": wip,
        "patch_ref": patch_ref,
    }


@dataclass
class CheckedBundle:
    meta: dict
    meta_bytes: bytes
    bid: bytes
    sig: bytes
    steps: list  # 步本体（规范编码字节）
    step_objs: list  # 解码后的步
    patch: bytes | None = None


def check_bundle(meta_bytes: bytes, sig: bytes, steps: list, pub: bytes,
                 patch: bytes | None = None) -> CheckedBundle:
    """服务端收批与客户端收推送共用的校验（PBG-27-1 双重验签）。

    检查：规范编码、大小上限、必备字段、机器 ID 与公钥对应、签名、
    步哈希与步本体一致、补丁哈希。未知字段照样参与哈希（PBG-6-6），不报错。
    """
    if not isinstance(meta_bytes, (bytes, bytearray)):
        raise ObjError("meta must be bytes")
    total = len(meta_bytes) + sum(len(s) for s in steps)
    if total > BUNDLE_META_MAX:
        raise ObjError("bundle metadata exceeds 16 KB")
    try:
        meta = cbor.loads(meta_bytes, canonical=True)
    except cbor.CBORError as e:
        raise ObjError(f"bad bundle encoding: {e}") from e
    if not isinstance(meta, dict):
        raise ObjError("bundle must be a map")
    for k in BUNDLE_FIELDS_REQUIRED:
        if k not in meta:
            raise ObjError(f"bundle.{k} missing")
    if not isinstance(meta["mseq"], int) or meta["mseq"] < 1:
        raise ObjError("bad mseq")
    if not isinstance(meta["prev"], bytes) or len(meta["prev"]) != 32:
        raise ObjError("bad prev")
    if machine_id_from_pub(pub) != meta["machine"]:
        raise ObjError("machine id does not match public key")
    bid = bundle_id(bytes(meta_bytes))
    if not isinstance(sig, (bytes, bytearray)) or not verify(pub, bytes(sig), bid):
        raise ObjError("bad signature")
    ids = meta["steps"]
    if not isinstance(ids, list) or len(ids) != len(steps) or not ids:
        raise ObjError("step list mismatch")
    objs = []
    for sid, sb in zip(ids, steps):
        if step_id(bytes(sb)) != sid:
            raise ObjError("step hash mismatch")
        try:
            objs.append(cbor.loads(sb, canonical=True))
        except cbor.CBORError as e:
            raise ObjError(f"bad step encoding: {e}") from e
    pref = meta.get("patch_ref", b"")
    if patch is not None:
        if len(patch) > PATCH_MAX:
            raise ObjError("patch too large")
        if sha256(patch) != pref:
            raise ObjError("patch hash mismatch")
    return CheckedBundle(meta, bytes(meta_bytes), bid, bytes(sig), [bytes(s) for s in steps], objs, patch)


def file_items(step_objs: list) -> dict:
    """PBG-34：{文件格: [{before, after, hunks}, …]}。hunks 为 None 表示只能按整个文件算。"""
    out: dict = {}
    for st in step_objs:
        if not isinstance(st, dict):
            continue
        for f in st.get("files", []) or []:
            if not isinstance(f, dict) or f.get("op") == "B":
                continue
            cell = file_cell(f.get("path", ""))
            if cell not in (f.get("cells") or []):
                continue
            b, a = f.get("before"), f.get("after")
            h = f.get("hunks") if f.get("op") == "M" and not f.get("bin") else None
            out.setdefault(cell, []).append({"before": bytes(b) if isinstance(b, (bytes, bytearray)) else None,
                                             "after": bytes(a) if isinstance(a, (bytes, bytearray)) else None,
                                             "hunks": h if isinstance(h, list) else None})
    return out


def touched_cells(step_objs: list) -> list:
    """从步里取出 (cell, path) 列表，去重保序。"""
    seen = {}
    for st in step_objs:
        if not isinstance(st, dict):
            continue
        for f in st.get("files", []) or []:
            if not isinstance(f, dict):
                continue
            p = f.get("path", "")
            for c in f.get("cells", []) or []:
                if isinstance(c, str) and c not in seen:
                    seen[c] = p
    return list(seen.items())

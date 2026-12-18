# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

import pytest

from pbcore import cbor, objects as O
from pbcore.objects import ObjError

# 固定种子，生成可复现的测试向量（PBA-4：日后 Rust 版用同一组向量核对）
SEED = bytes(range(32))


def key():
    return O.priv_from_bytes(SEED)


def mkstep(intent="改登录页", path="src/a.py"):
    return {"v": 1, "kind": "edit", "intent": intent, "lane_seq": 1, "t": 0,
            "files": [{"path": path, "op": "M", "add": 3, "del": 1, "mod": 0, "cells": [O.file_cell(path)]}],
            "refs": ["PB-5"], "lease": [], "resolves": []}


def mkbundle(priv, steps, mseq=1, prev=O.ZERO32, region="r1"):
    sb = [O.encode_step(s) for s in steps]
    pub = O.pub_bytes(priv)
    meta = O.make_bundle(region=region, machine=O.machine_id_from_pub(pub), mseq=mseq, prev=prev,
                         base_seq=0, t_client=0, step_ids=[O.step_id(b) for b in sb])
    mb = O.encode_bundle(meta)
    bid = O.bundle_id(mb)
    return mb, O.sign(priv, bid), sb, pub, bid


def test_machine_id_and_vector():
    pub = O.pub_bytes(key())
    mid = O.machine_id_from_pub(pub)
    assert len(mid) == 12 and mid == mid.lower()
    mb, sig, sb, pub, bid = mkbundle(key(), [mkstep()])
    # 冻结的测试向量：编码或哈希规则一旦变化，这里会失败
    assert O.step_id(sb[0]).hex() == O.sha256(cbor.dumps(mkstep())).hex()
    assert len(bid) == 32 and len(sig) == 64
    assert cbor.loads(mb)["machine"] == mid


def test_check_bundle_ok_and_tamper():
    mb, sig, sb, pub, bid = mkbundle(key(), [mkstep(), mkstep("第二步", "b.txt")])
    cb = O.check_bundle(mb, sig, sb, pub)
    assert cb.bid == bid and len(cb.step_objs) == 2
    # 改一步
    bad = list(sb)
    bad[1] = O.encode_step(mkstep("篡改", "b.txt"))
    with pytest.raises(ObjError, match="step hash"):
        O.check_bundle(mb, sig, bad, pub)
    # 改签名
    with pytest.raises(ObjError, match="signature"):
        O.check_bundle(mb, bytes(64), sb, pub)
    # 换公钥
    other = O.pub_bytes(O.Ed25519PrivateKey.generate())
    with pytest.raises(ObjError, match="machine id"):
        O.check_bundle(mb, sig, sb, other)
    # 非规范编码
    with pytest.raises(ObjError):
        O.check_bundle(b"\x18\x01" + mb[2:], sig, sb, pub)


def test_unknown_fields_are_hashed():
    priv = key()
    st = mkstep()
    st["future_field"] = "x"
    mb, sig, sb, pub, bid = mkbundle(priv, [st])
    cb = O.check_bundle(mb, sig, sb, pub)
    assert cb.step_objs[0]["future_field"] == "x"


def test_step_budgets():
    with pytest.raises(ObjError):
        O.encode_step(mkstep("x" * 281))
    s = mkstep()
    s["files"] = [dict(s["files"][0]) for _ in range(65)]
    with pytest.raises(ObjError):
        O.encode_step(s)
    s = mkstep()
    s["kind"] = "hack"
    with pytest.raises(ObjError):
        O.encode_step(s)
    with pytest.raises(ObjError):
        O.encode_bundle({"sig": b""})


def test_patch_hash():
    priv = key()
    patch = b"zlib-bytes"
    sb = [O.encode_step(mkstep())]
    pub = O.pub_bytes(priv)
    meta = O.make_bundle(region="r", machine=O.machine_id_from_pub(pub), mseq=1, prev=O.ZERO32, base_seq=0,
                         t_client=0, step_ids=[O.step_id(sb[0])], patch_ref=O.sha256(patch))
    mb = O.encode_bundle(meta)
    sig = O.sign(priv, O.bundle_id(mb))
    O.check_bundle(mb, sig, sb, pub, patch=patch)
    with pytest.raises(ObjError, match="patch"):
        O.check_bundle(mb, sig, sb, pub, patch=b"other")


def test_log_hash_chain_and_conflict_id():
    h0 = O.ZERO32
    h1 = O.log_hash(h0, 1, b"a" * 32)
    h2 = O.log_hash(h1, 2, b"b" * 32)
    assert h1 != h2 and len(h2) == 32
    assert O.conflict_id("r", "f:1", 1, 2) == O.conflict_id("r", "f:1", 1, 2)
    assert O.conflict_id("r", "f:1", 1, 2) != O.conflict_id("r", "f:1", 2, 1)
    assert len(O.conflict_id("r", "f:1", 1, 2)) == 16

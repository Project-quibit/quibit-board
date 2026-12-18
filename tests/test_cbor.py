# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

import pytest

from pbcore import cbor


@pytest.mark.parametrize("obj,hexs", [
    (0, "00"), (23, "17"), (24, "1818"), (255, "18ff"), (256, "190100"),
    (65536, "1a00010000"), (2 ** 32, "1b0000000100000000"), (-1, "20"), (-25, "3818"),
    (b"", "40"), (b"\x01\x02", "420102"), ("", "60"), ("a", "6161"), ("白", "63e799bd"),
    ([], "80"), ([1, [2, 3]], "8201820203"), ({}, "a0"), (True, "f5"), (False, "f4"), (None, "f6"),
])
def test_rfc_vectors(obj, hexs):
    assert cbor.dumps(obj).hex() == hexs
    assert cbor.loads(bytes.fromhex(hexs)) == obj


def test_map_key_order_is_bytewise():
    # 核心确定性编码：短键在前，同长按字节序
    d = {"bb": 1, "a": 2, 10: 3, -1: 4, "c": 5}
    enc = cbor.dumps(d)
    assert enc == cbor.dumps(dict(reversed(list(d.items()))))
    assert cbor.loads(enc) == d
    # 10 (0x0a) < -1 (0x20) < "a" (0x61 61) < "c" < "bb"
    keys = list(cbor.loads(enc, canonical=True).keys())
    assert keys == [10, -1, "a", "c", "bb"]


def test_reject_non_canonical():
    with pytest.raises(cbor.CBORError):
        cbor.loads(bytes.fromhex("1817"))  # 23 用了长头
    with pytest.raises(cbor.CBORError):
        cbor.loads(bytes.fromhex("a2616202616101"))  # 键顺序错
    assert cbor.loads(bytes.fromhex("1817"), canonical=False) == 23


def test_reject_bad_inputs():
    for h in ["5f", "9f", "c0", "f93c00", "a2616101616102", "8201", "0000"]:
        with pytest.raises(cbor.CBORError):
            cbor.loads(bytes.fromhex(h), canonical=False)
    with pytest.raises(cbor.CBORError):
        cbor.dumps(1.5)
    with pytest.raises(cbor.CBORError):
        cbor.dumps({1, 2})


def test_depth_limit():
    x = []
    for _ in range(40):
        x = [x]
    with pytest.raises(cbor.CBORError):
        cbor.dumps(x)


def test_float_only_in_protocol_messages():
    b = cbor.dumps({"t": 1.5}, allow_float=True)
    assert cbor.loads(b, canonical=False) == {"t": 1.5}
    with pytest.raises(cbor.CBORError):
        cbor.loads(b, canonical=True)

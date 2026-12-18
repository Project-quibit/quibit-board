# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""确定性 CBOR 编解码（RFC 8949 第 4.2 节核心确定性编码），对应 PBO-2 / PBG-6-1。

只支持协作板对象用得到的类型：无符号/负整数、字节串、文本串、数组、映射、
true/false/null。不支持浮点、标签、不定长编码；解码时可要求输入必须是规范编码。
"""

from __future__ import annotations

import struct

MAX_DEPTH = 32


class CBORError(ValueError):
    pass


def _head(major: int, n: int) -> bytes:
    if n < 0:
        raise CBORError("negative length")
    mt = major << 5
    if n < 24:
        return bytes([mt | n])
    if n < 0x100:
        return bytes([mt | 24, n])
    if n < 0x10000:
        return bytes([mt | 25]) + n.to_bytes(2, "big")
    if n < 0x100000000:
        return bytes([mt | 26]) + n.to_bytes(4, "big")
    if n < 0x10000000000000000:
        return bytes([mt | 27]) + n.to_bytes(8, "big")
    raise CBORError("integer too large")


def _enc(obj, out: list, depth: int, af: bool = False) -> None:
    if depth > MAX_DEPTH:
        raise CBORError("nesting too deep")
    if obj is True:
        out.append(b"\xf5")
    elif obj is False:
        out.append(b"\xf4")
    elif obj is None:
        out.append(b"\xf6")
    elif isinstance(obj, int):
        if obj >= 0:
            out.append(_head(0, obj))
        else:
            out.append(_head(1, -1 - obj))
    elif isinstance(obj, (bytes, bytearray, memoryview)):
        b = bytes(obj)
        out.append(_head(2, len(b)))
        out.append(b)
    elif isinstance(obj, str):
        b = obj.encode("utf-8")
        out.append(_head(3, len(b)))
        out.append(b)
    elif isinstance(obj, (list, tuple)):
        out.append(_head(4, len(obj)))
        for x in obj:
            _enc(x, out, depth + 1, af)
    elif isinstance(obj, dict):
        items = []
        for k, v in obj.items():
            kb: list = []
            _enc(k, kb, depth + 1, af)
            items.append((b"".join(kb), v))
        # 核心确定性编码：按键的编码字节做字典序排序
        items.sort(key=lambda kv: kv[0])
        for i in range(1, len(items)):
            if items[i][0] == items[i - 1][0]:
                raise CBORError("duplicate map key")
        out.append(_head(5, len(items)))
        for kb, v in items:
            out.append(kb)
            _enc(v, out, depth + 1, af)
    elif isinstance(obj, float) and af:
        out.append(b"\xfb" + struct.pack(">d", obj))
    elif isinstance(obj, float):
        raise CBORError("floats are not allowed in deterministic objects")
    else:
        raise CBORError(f"unsupported type: {type(obj).__name__}")


def dumps(obj, allow_float: bool = False) -> bytes:
    """allow_float 只用于协议消息（时间、秒数）；步和批一律不允许浮点（PBO-2）。"""
    out: list = []
    _enc(obj, out, 0, allow_float)
    return b"".join(out)


class _Reader:
    __slots__ = ("data", "pos", "allow_float")

    def __init__(self, data: bytes, allow_float: bool = False):
        self.data = data
        self.pos = 0
        self.allow_float = allow_float

    def take(self, n: int) -> bytes:
        if n < 0 or self.pos + n > len(self.data):
            raise CBORError("truncated input")
        b = self.data[self.pos:self.pos + n]
        self.pos += n
        return b

    def arg(self, ai: int) -> int:
        if ai < 24:
            return ai
        if ai == 24:
            return self.take(1)[0]
        if ai == 25:
            return int.from_bytes(self.take(2), "big")
        if ai == 26:
            return int.from_bytes(self.take(4), "big")
        if ai == 27:
            return int.from_bytes(self.take(8), "big")
        raise CBORError("indefinite length or reserved additional info")

    def item(self, depth: int):
        if depth > MAX_DEPTH:
            raise CBORError("nesting too deep")
        ib = self.take(1)[0]
        major, ai = ib >> 5, ib & 0x1F
        if major == 7:
            if ai == 20:
                return False
            if ai == 21:
                return True
            if ai == 22:
                return None
            if ai == 27 and self.allow_float:
                return struct.unpack(">d", self.take(8))[0]
            raise CBORError("unsupported simple/float value")
        n = self.arg(ai)
        if major == 0:
            return n
        if major == 1:
            return -1 - n
        if major == 2:
            return self.take(n)
        if major == 3:
            try:
                return self.take(n).decode("utf-8")
            except UnicodeDecodeError as e:
                raise CBORError("invalid utf-8") from e
        if major == 4:
            if n > len(self.data) - self.pos:
                raise CBORError("array length exceeds input")
            return [self.item(depth + 1) for _ in range(n)]
        if major == 5:
            if n > len(self.data) - self.pos:
                raise CBORError("map length exceeds input")
            d = {}
            for _ in range(n):
                k = self.item(depth + 1)
                if isinstance(k, list) or isinstance(k, dict):
                    raise CBORError("unhashable map key")
                if k in d:
                    raise CBORError("duplicate map key")
                d[k] = self.item(depth + 1)
            return d
        raise CBORError("tags are not supported")


def loads(data: bytes, canonical: bool = True):
    """解码。canonical=True 时要求输入恰好是规范编码（重新编码后逐字节相同）。"""
    data = bytes(data)
    r = _Reader(data, allow_float=not canonical)
    obj = r.item(0)
    if r.pos != len(data):
        raise CBORError("trailing bytes")
    if canonical and dumps(obj) != data:
        raise CBORError("input is not canonical CBOR")
    return obj

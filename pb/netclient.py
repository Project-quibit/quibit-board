# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""WebSocket 协议客户端（PBV-14 的客户端一侧）。守护进程和测试共用。"""

from __future__ import annotations

import asyncio
import itertools

import websockets

from pbcore import objects as O, proto

CLIENT_VERSION = "pb-py/0.1"


class ProtoError(Exception):
    pass


class Conn:
    def __init__(self, url: str, priv, on_message=None, host_pk: bytes | None = None):
        self.host_pk = host_pk   # 连协作主持时，主持本机服务的公钥（PBT-7-2）
        self.url = url
        self.priv = priv
        self.pub = O.pub_bytes(priv)
        self.machine = O.machine_id_from_pub(self.pub)
        self.on_message = on_message
        self.ws = None
        self.pending: dict = {}
        self.ids = itertools.count(1)
        self.reader_task = None
        self.welcome = None
        self.closed = asyncio.Event()

    async def connect(self, timeout: float = 5.0) -> dict:
        self.ws = await websockets.connect(self.url, subprotocols=[proto.SUBPROTOCOL], open_timeout=timeout,
                                           max_size=proto.MAX_MESSAGE + 65536, ping_interval=None,
                                           close_timeout=1)
        await self._send({"t": "hello", "v": [list(proto.PROTO_MIN), list(proto.PROTO_MAX)],
                          "client": CLIENT_VERSION, "machine": self.machine})
        ch = await self._recv(timeout)
        if ch["t"] == "bye":
            raise ProtoError(ch.get("reason", "bye"))
        ver = proto.version_str(ch["v"])
        sig = O.sign(self.priv, bytes(ch["nonce"]) + self.machine.encode() + ver.encode()
                     + (b"|host|" + self.host_pk if self.host_pk else b""))
        await self._send({"t": "auth", "sig": sig})
        w = await self._recv(timeout)
        if w["t"] != "welcome":
            raise ProtoError(w.get("reason", "auth failed"))
        if self.host_pk and bytes(w["server_pk"]) != self.host_pk:
            raise ProtoError("host key mismatch")
        self.welcome = w
        self.reader_task = asyncio.create_task(self._reader())
        return w

    async def _send(self, msg: dict):
        await self.ws.send(proto.pack(msg))

    async def _recv(self, timeout):
        data = await asyncio.wait_for(self.ws.recv(), timeout)
        if isinstance(data, str):
            raise ProtoError("text frame")
        return proto.unpack(data)

    async def _reader(self):
        try:
            async for data in self.ws:
                if isinstance(data, str):
                    continue
                m = proto.unpack(data)
                rid = m.get("id")
                fut = self.pending.pop(rid, None) if rid is not None else None
                if fut is not None and not fut.done():
                    fut.set_result(m)
                    continue
                if self.on_message:
                    r = self.on_message(m)
                    if asyncio.iscoroutine(r):
                        await r
        except (websockets.ConnectionClosed, ConnectionError, OSError):
            pass
        finally:
            for f in self.pending.values():
                if not f.done():
                    f.set_exception(ConnectionError("closed"))
            self.pending.clear()
            self.closed.set()

    def next_id(self) -> int:
        return next(self.ids)

    async def send(self, msg: dict):
        await self._send(msg)

    async def request(self, msg: dict, timeout: float = 5.0) -> dict:
        rid = self.next_id()
        msg = dict(msg, id=rid)
        fut = asyncio.get_running_loop().create_future()
        self.pending[rid] = fut
        try:
            await self._send(msg)
            return await asyncio.wait_for(fut, timeout)
        finally:
            self.pending.pop(rid, None)

    async def close(self):
        if self.ws is not None:
            try:
                await self.ws.close()
            except Exception:
                pass
        if self.reader_task:
            try:
                await asyncio.wait_for(self.reader_task, 2)
            except Exception:
                pass

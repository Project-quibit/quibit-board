# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work
"""PBS-45 / BH-84：网站进程的本机接口令牌、/local/web、坏消息输入。"""
import asyncio
import json
import secrets
import time
import urllib.error
import urllib.request

import pytest
import websockets

from pbcore import objects as O, proto
from pbserver.store import Store
from pb.netclient import Conn

from helpers import Server, TEST_CFG

TOKEN = secrets.token_hex(32)


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    d = tmp_path_factory.mktemp("local")
    (d / "link.token").write_text(TOKEN, encoding="utf-8")
    s = Server(d / "srv", args=["--link-token", str(d / "link.token")])
    st = Store(s.db, proto.server_config(TEST_CFG))
    st.region_create("r1", "org", "free")
    st.member_add("org", "acc")
    s.real = O.Ed25519PrivateKey.generate()
    st.enroll(O.pub_bytes(s.real), "acc", "real")
    st.close()
    s.start()
    yield s
    s.stop()


def post(s, path, body, headers):
    req = urllib.request.Request(f"http://127.0.0.1:{s.port}{path}", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, None


def get(s, path, headers):
    try:
        with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{s.port}{path}", headers=headers), timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def test_local_web_needs_token(srv):
    body = {"op": "team-create", "account": "web-user", "arg": "队伍"}
    assert post(srv, "/local/web", body, {"X-PB-Local": "1"})[0] == 404                               # 没令牌
    assert post(srv, "/local/web", body, {"X-PB-Local": "1", "X-PB-Link": "x" * 64})[0] == 404         # 错令牌
    assert post(srv, "/local/web", body, {"X-PB-Local": "1", "X-PB-Link": TOKEN, "CF-Connecting-IP": "1.1.1.1"})[0] == 404   # 经隧道来的
    code, out = post(srv, "/local/web", body, {"X-PB-Local": "1", "X-PB-Link": TOKEN})
    assert code == 200 and out.get("org"), out
    code, out = post(srv, "/local/web", {"op": "teams", "account": "web-user"}, {"X-PB-Local": "1", "X-PB-Link": TOKEN})
    assert code == 200 and [t["org"] for t in out["teams"]], out
    code, out = post(srv, "/local/web", {"op": "drop-everything", "account": "web-user"}, {"X-PB-Local": "1", "X-PB-Link": TOKEN})
    assert out == {"error": "op"}                                                                     # 只有原来的业务操作
    assert post(srv, "/local/web", {"op": 1}, {"X-PB-Local": "1", "X-PB-Link": TOKEN})[0] == 400


def test_local_board_needs_token(srv):
    assert get(srv, "/local/board/r1", {}) == 404
    assert get(srv, "/local/board/r1", {"X-PB-Link": TOKEN}) == 200
    assert get(srv, "/local/board/r1/doc?path=a.md", {}) == 404
    assert post(srv, "/local/board/r1/chat", {"account": "acc", "ch": "all", "text": "hi"}, {"X-PB-Local": "1"})[0] == 404
    code, out = post(srv, "/local/board/r1/chat", {"account": "acc", "ch": "all", "text": "hi"}, {"X-PB-Local": "1", "X-PB-Link": TOKEN})
    assert code == 200 and out["ok"], out


def test_int_where_bytes_expected(srv):
    """BH-84：字节串字段给大整数，不分配内存，按坏消息处理。"""
    import tracemalloc
    mid = O.machine_id_from_pub(O.pub_bytes(srv.real))

    async def main():
        async with websockets.connect(srv.url, subprotocols=[proto.SUBPROTOCOL]) as ws:   # 握手里的 sig
            await ws.send(proto.pack({"t": "hello", "machine": mid, "v": [[1, 0], [1, 0]]}))
            ch = proto.unpack(await ws.recv())
            await ws.send(proto.pack({"t": "auth", "sig": 3 * 10 ** 9}))
            try:                                                                         # 认证失败：收到关闭说明或连接被关
                got = proto.unpack(await asyncio.wait_for(ws.recv(), 5))
                assert got.get("t") in ("close", "bye", "error"), got
            except websockets.ConnectionClosed:
                pass
        c = Conn(srv.url, srv.real)                                                      # 登录后的 bundle.put / subscribe
        await c.connect()
        r = await asyncio.wait_for(c.request({"t": "subscribe", "region": "r1", "since": [0, 0], "h": 4 * 10 ** 9}), 5)
        assert r.get("ok") is False, r
        r = await asyncio.wait_for(c.request({"t": "subscribe", "region": "r1", "since": [0, 0], "h": O.ZERO32}), 5)
        assert r["t"] == "sub_ok"
        r = await asyncio.wait_for(c.request({"t": "bundle.put", "region": "r1", "b": 4 * 10 ** 9, "sig": b"", "steps": [5 * 10 ** 9]}), 5)
        assert r["t"] == "bundle.nack" and r["reason"] == "invalid", r
        r = await asyncio.wait_for(c.request({"t": "lease.list", "region": "r1"}), 5)
        assert r.get("ok") is True, r                                                  # 连接还在
        await c.close()

    t0 = time.time()
    asyncio.run(main())
    assert time.time() - t0 < 10
    with urllib.request.urlopen(srv.url.replace("ws://", "http://").replace("/pbg", "/healthz"), timeout=5) as r:
        assert r.status == 200

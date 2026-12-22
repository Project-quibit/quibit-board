# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

import asyncio

import pytest

from pbcore import objects as O, proto
from pbserver.store import Store
from pb.netclient import Conn, ProtoError

from helpers import Server, TEST_CFG
from test_objects import mkstep


class Dev:
    def __init__(self, store, name, account="acc"):
        self.priv = O.Ed25519PrivateKey.generate()
        self.pub = O.pub_bytes(self.priv)
        self.mid = store.enroll(self.pub, account, name)
        self.mseq, self.prev = 0, O.ZERO32

    def put_msg(self, region, path="a.py", base_seq=0, patch=None):
        sb = [O.encode_step(mkstep(path=path))]
        meta = O.make_bundle(region=region, machine=self.mid, mseq=self.mseq + 1, prev=self.prev,
                             base_seq=base_seq, t_client=0, step_ids=[O.step_id(b) for b in sb],
                             patch_ref=O.sha256(patch) if patch else b"")
        mb = O.encode_bundle(meta)
        self.mseq, self.prev = self.mseq + 1, O.bundle_id(mb)
        m = {"t": "bundle.put", "region": region, "b": mb, "sig": O.sign(self.priv, O.bundle_id(mb)), "steps": sb}
        if patch:
            m["patch"] = patch
        return m


@pytest.fixture
def env(tmp_path):
    srv = Server(tmp_path / "srv")
    st = Store(srv.db, proto.server_config(TEST_CFG))
    for rid, tier in (("r1", "free"), ("r2", "tight"), ("r3", "paid")):
        st.region_create(rid, "org", tier)
    st.member_add("org", "acc")
    devs = {n: Dev(st, n) for n in ("A", "B", "C")}
    st.close()
    srv.start()
    yield srv, devs
    srv.stop()


class Client:
    def __init__(self, url, dev):
        self.dev = dev
        self.msgs = []
        self.event = asyncio.Event()
        self.c = Conn(url, dev.priv, self.on)

    def on(self, m):
        self.msgs.append(m)
        self.event.set()

    async def wait(self, pred, timeout=5):
        end = asyncio.get_running_loop().time() + timeout
        while True:
            hits = [m for m in self.msgs if pred(m)]
            if hits:
                return hits
            left = end - asyncio.get_running_loop().time()
            if left <= 0:
                raise TimeoutError(f"waiting; got {[m['t'] for m in self.msgs]}")
            self.event.clear()
            try:
                await asyncio.wait_for(self.event.wait(), left)
            except asyncio.TimeoutError:
                pass

    async def put(self, region, **kw):
        m = self.dev.put_msg(region, **kw)
        m["id"] = self.c.next_id()
        await self.c.send(m)
        return m["id"]


def run(coro):
    asyncio.run(coro)


def test_protocol_end_to_end(env):
    srv, d = env

    async def main():
        a, b = Client(srv.url, d["A"]), Client(srv.url, d["B"])
        w = await a.c.connect()
        assert {r["id"] for r in w["regions"]} == {"r1", "r2", "r3"} and len(w["server_pk"]) == 32
        await b.c.connect()
        for cl in (a, b):
            r = await cl.c.request({"t": "subscribe", "region": "r1", "since": [0, 0], "h": O.ZERO32})
            assert r["t"] == "sub_ok" and r["slot"]["ok"] and r["params"]["window"] == 0.05
        ids = [await a.put("r1") for _ in range(3)]
        acks = await a.wait(lambda m: m["t"] == "bundle.ack" and m["id"] == ids[-1])
        acks = [m for m in a.msgs if m["t"] == "bundle.ack"]
        assert [m["seq"] for m in acks] == [1, 2, 3]
        pushes = await b.wait(lambda m: m["t"] == "push" and m["seq"] == 3)
        pushes = [m for m in b.msgs if m["t"] == "push"]
        assert [m["seq"] for m in pushes] == [1, 2, 3]
        h = O.ZERO32
        for p in pushes:
            O.check_bundle(p["b"], p["sig"], p["steps"], p["pk"])  # 客户端再验一次
            h = O.log_hash(h, p["seq"], O.bundle_id(p["b"]))
            assert h == p["h"] and p["machine"] == d["A"].mid
        assert not [m for m in a.msgs if m["t"] == "push"]  # 不推给自己
        # 重发同一批：幂等
        dup = dict(d["A"].put_msg("r1"))
        d["A"].mseq -= 1
        rid = a.c.next_id()
        await a.c.send(dict(dup, id=rid))
        await a.c.send(dict(dup, id=rid + 100))
        r = await a.wait(lambda m: m.get("id") == rid + 100)
        assert r[0]["dup"] and r[0]["seq"] == 4
        d["A"].mseq += 1
        # since 补拉：新连接从 seq=1 接着要
        c2 = Client(srv.url, d["B"])
        await c2.c.connect()
        r = await c2.c.request({"t": "subscribe", "region": "r1", "since": [1, 1], "h": pushes[0]["h"]})
        assert not r["reset"] and r["head"] == [1, 4]
        got = await c2.wait(lambda m: m["t"] == "push" and m["seq"] == 4)
        assert [m["seq"] for m in c2.msgs if m["t"] == "push"] == [2, 3, 4]
        # 哈希不对：重置
        r = await c2.c.request({"t": "subscribe", "region": "r1", "since": [1, 2], "h": O.ZERO32})
        assert r["reset"] and r["start"] == 0
        # pull
        r = await b.c.request({"t": "pull", "region": "r1", "since": 1, "limit": 10})
        assert r["t"] == "batch" and [x["seq"] for x in r["items"]] == [2, 3, 4]
        # 心跳
        await b.c.send({"t": "ping"})
        await b.wait(lambda m: m["t"] == "pong")
        # 租约冲突提示 + lease.changed 广播
        cell = O.file_cell("x.py")
        r = await a.c.request({"t": "lease.acquire", "region": "r1",
                               "items": [{"target": cell, "path": "x.py", "mode": "exclusive"}], "ttl": 30})
        assert r["items"][0]["granted"]
        await b.wait(lambda m: m["t"] == "lease.changed" and m["op"] == "acquire")
        r = await b.c.request({"t": "lease.acquire", "region": "r1",
                               "items": [{"target": cell, "path": "x.py", "mode": "exclusive"}]})
        assert r["items"][0]["granted"] and r["items"][0]["conflicts"][0]["holder"] == d["A"].mid   # PBG-34-5
        # 越租：B 照样能提交，A 收到 lease.violated
        await b.put("r1", path="x.py", base_seq=0)
        await a.wait(lambda m: m["t"] == "lease.violated")
        # 并发判定：A 提交 x.py 后，B 在 base_seq=0 上再改 x.py
        await a.put("r1", path="x.py", base_seq=5)
        await b.wait(lambda m: m["t"] == "push" and m["seq"] == 6)
        rid = await b.put("r1", path="x.py", base_seq=5)
        ack = (await b.wait(lambda m: m.get("id") == rid))[0]
        assert ack["notes"]["concurrent"][0][1] == 6 and ack["conflicts"]
        r = await b.c.request({"t": "conflict.list", "region": "r1", "state": "open"})
        assert len(r["conflicts"]) >= 1
        cid = ack["conflicts"][0]["id"]
        for peer in (a,b):
            await peer.wait(lambda ev: ev["t"]=="conflict.event" and ev["conflict"]["id"]==cid)
        async def reply(peer,action):
            return await peer.c.request(dict(t="conflict.negotiate",region="r1",cid=cid.hex(),action=action))
        assert not (await reply(a,"accept"))["ok"]
        assert (await reply(b,"yield"))["ok"]
        assert not (await reply(b,"accept"))["ok"]
        assert (await reply(a,"accept"))["conflict"]["state"]=="closed"
        async def task(peer,action):
            return await peer.c.request(dict(t="task.update",region="r1",task="demo",title="检查",action=action))
        assert (await task(a,"publish"))["ok"]
        assert "操作员" in (await task(a,"claim"))["agent_message"]
        assert (await task(a,"confirm"))["members"][0]["confirmed"]
        assert "加入" in (await task(b,"claim"))["agent_message"]
        assert len((await task(b,"claim"))["members"])==2
        assert (await task(b,"release"))["owner"]==a.dev.mid
        await task(b,"claim")
        assert (await task(a,"release"))["owner"]==b.dev.mid
        # PB-65：发布带说明和范围、列出、改范围（只有发布者和成员）
        r2 = await a.c.request(dict(t="task.update",region="r1",task="t2",title="改范围",action="publish",
                                    desc="说明",range=["ui","src/**"]))
        assert r2["ok"]
        ls = await b.c.request(dict(t="task.update",region="r1",action="list"))
        t2 = next(x for x in ls["tasks"] if x["task"]=="t2")
        assert t2["range"]==["ui","src/**"] and t2["desc"]=="说明" and t2["poster"]==a.dev.mid
        bad = await b.c.request(dict(t="task.update",region="r1",task="t2",action="range",range=["api"]))
        assert bad["error"]=="not_participant"
        ok = await a.c.request(dict(t="task.update",region="r1",task="t2",action="range",range=["api"]))
        assert ok["range"]==["api"]
        assert not (await a.c.request(dict(t="task.update",region="r1",task="t2",action="range",range="api")))["ok"]
        await task(b,"done")                                       # PBS-48-4：快照带状态
        st = Store(srv.db, proto.server_config(TEST_CFG))
        snap = {x["id"]: x["state"] for x in st.board_snapshot("r1", set())["tasks"]}
        st.close()
        assert snap == {"demo": "verifying", "t2": "open"}
        for i,module in enumerate(["ui","api","ui","ui","api"]):
            res=await a.c.request(dict(t="smoke.report",region="r1",module=module,result="pass",ms=i,script="check.py"))
            assert res["ok"] and len(res["runs"])<=2
            if i==3:
                assert [x["ms"] for x in res["runs"]]==[3,2]
        assert [x["ms"] for x in res["runs"]]==[4,1]
        cached = await b.c.request(dict(t="smoke.list",region="r1",module="ui"))
        assert [x["ms"] for x in cached["runs"]]==[3,2]
        invalid = await a.c.request(dict(t="smoke.report",region="r1",module="ui",script="/tmp/test.py",result="fail"))
        assert not invalid["ok"]
        for cl in (a, b, c2):
            await cl.c.close()

    run(main())


def test_rate_limit_auth_and_version(env):
    srv, d = env

    async def main():
        a = Client(srv.url, d["A"])
        await a.c.connect()
        await a.c.request({"t": "subscribe", "region": "r2", "since": [0, 0]})
        ids = [await a.put("r2") for _ in range(3)]
        r = await a.wait(lambda m: m.get("id") == ids[2])
        assert r[0]["t"] == "bundle.nack" and r[0]["reason"] == "rate" and r[0]["retry_after"] > 0
        # 未订阅就上报
        rid = await a.put("r1")
        r = await a.wait(lambda m: m.get("id") == rid)
        assert r[0]["reason"] == "not_subscribed"
        await a.c.close()
        # 未登记的设备
        stranger = Conn(srv.url, O.Ed25519PrivateKey.generate())
        with pytest.raises((ProtoError, Exception)):
            await stranger.connect()
        # 主版本不兼容
        import websockets
        ws = await websockets.connect(srv.url, subprotocols=[proto.SUBPROTOCOL])
        await ws.send(proto.pack({"t": "hello", "v": [[2, 0], [2, 0]], "machine": d["A"].mid}))
        m = proto.unpack(await ws.recv())
        assert m == {"t": "bye", "reason": "upgrade"}
        await ws.close()

    run(main())


def test_paid_patch_fanout(env):
    srv, d = env

    async def main():
        a, b, c = Client(srv.url, d["A"]), Client(srv.url, d["B"]), Client(srv.url, d["C"])
        for cl, want in ((a, True), (b, True), (c, False)):
            await cl.c.connect()
            r = await cl.c.request({"t": "subscribe", "region": "r3", "since": [0, 0], "patches": want})
            assert r["tier"] == "paid"
        await a.put("r3", patch=b"PATCH")
        pb = (await b.wait(lambda m: m["t"] == "push"))[0]
        pc = (await c.wait(lambda m: m["t"] == "push"))[0]
        assert pb["patch"] == b"PATCH" and "patch" not in pc
        O.check_bundle(pb["b"], pb["sig"], pb["steps"], pb["pk"], patch=pb["patch"])
        for cl in (a, b, c):
            await cl.c.close()

    run(main())


def test_cross_team_access_denied(tmp_path):
    """PB-47-6：另一个团队的机器连上来，只能看到自己的区域；订阅、上报别家区域都被拒。"""
    srv = Server(tmp_path / "srv")
    st = Store(srv.db, proto.server_config(TEST_CFG))
    st.region_create("r1", "org", "free")
    st.region_create("x1", "org-b", "free")
    st.member_add("org", "acc")
    st.member_add("org-b", "acc-b")
    a, d = Dev(st, "A"), Dev(st, "D", account="acc-b")
    st.close()
    srv.start()
    try:
        async def main():
            ca, cd = Client(srv.url, a), Client(srv.url, d)
            wa, wd = await ca.c.connect(), await cd.c.connect()
            assert {r["id"] for r in wa["regions"]} == {"r1"}
            assert {r["id"] for r in wd["regions"]} == {"x1"}
            r = await cd.c.request({"t": "subscribe", "region": "r1", "since": [0, 0], "h": O.ZERO32})
            assert r.get("ok") is False and r.get("error") == "no_access"
            r = await ca.c.request({"t": "subscribe", "region": "x1", "since": [0, 0], "h": O.ZERO32})
            assert r.get("ok") is False and r.get("error") == "no_access"
            ok = await ca.c.request({"t": "subscribe", "region": "r1", "since": [0, 0], "h": O.ZERO32})
            assert ok["t"] == "sub_ok"
            await ca.put("r1")
            await ca.wait(lambda m: m["t"] == "bundle.ack")
            mid = await cd.put("r1")                       # 没订阅也没权限：直接拒
            rej = await cd.wait(lambda m: m.get("id") == mid)
            assert all(m["t"] != "bundle.ack" for m in rej)
            await asyncio.sleep(0.2)
            assert not [m for m in cd.msgs if m["t"] == "push"]   # 别家的批不会推过来
            await ca.c.close()
            await cd.c.close()
        run(main())
    finally:
        srv.stop()


@pytest.mark.parametrize("mode",["manual","github"])
def test_server_strips_code_but_syncs_docs(env,mode):
    from pb.stepcap import pack_patch
    from pbserver.member import policy
    srv,d=env
    store=Store(srv.db,proto.server_config(TEST_CFG))
    policy(store.db,"org")
    store.db.execute("UPDATE policy SET mode=? WHERE org='org'",(mode,))
    async def main():
        a,b=Client(srv.url,d["A"]),Client(srv.url,d["B"])
        for cl in (a,b):
            await cl.c.connect()
            r=await cl.c.request({"t":"subscribe","region":"r1","since":[0,0],"patches":True})
            assert r["sync_mode"]==mode
        for path,want in (("src/a.py",False),("docs/a.md",True)):
            patch=pack_patch({path:[None,b"content"]})
            await a.put("r1",path=path,patch=patch)
            push=(await b.wait(lambda msg:msg["t"]=="push" and msg["seq"]==1+int(want)))[0]
            assert push.get("patch")== (patch if want else None)
        assert [bool(r["patch"]) for r in store.rows_since("r1",0,10)]==[False,True]
        for cl in (a,b):
            await cl.c.close()
    try:
        run(main())
    finally:
        store.close()


def test_p2p_relay_keys_and_self_host(env):
    """PB-99 / PBS-41：主持代传组员的批、密钥只存密文、全员关闭与组织锁定。"""
    from pbserver.member import policy
    srv, d = env
    store = Store(srv.db, proto.server_config(TEST_CFG))

    async def main():
        host, b = Client(srv.url, d["A"]), Client(srv.url, d["B"])
        for cl in (host, b):
            await cl.c.connect()
        await host.c.request({"t": "subscribe", "region": "r1", "since": [0, 0]})
        await b.c.request({"t": "subscribe", "region": "r1", "since": [0, 0]})
        # B 关闭与服务器数据交换，批交给主持 A 代传
        m = d["C"].put_msg("r1", path="c.py")
        m.update(t="bundle.relay", id=host.c.next_id(), **{"from": d["C"].mid})
        await host.c.send(m)
        ack = (await host.wait(lambda x: x["t"] == "bundle.ack"))[0]
        push = (await b.wait(lambda x: x["t"] == "push"))[0]
        assert ack["seq"] == 1 and push["machine"] == d["C"].mid
        # 伪造：A 拿 C 的名义代传 A 自己签的批
        keep = (d["A"].mseq, d["A"].prev)
        bad = d["A"].put_msg("r1", path="x.py")
        d["A"].mseq, d["A"].prev = keep          # 被拒的批不算进 A 自己的链
        bad.update(t="bundle.relay", id=host.c.next_id(), **{"from": d["C"].mid})
        await host.c.send(bad)
        nack = (await host.wait(lambda x: x["t"] == "bundle.nack"))[0]
        assert nack["reason"] == "invalid"
        # 密钥：只存密文，只发给对应设备
        r = await host.c.request({"t": "p2p.key_put", "region": "r1", "network": "net12345678",
                                  "wraps": [{"dev": d["B"].mid, "ct": b"\x01" * 48}, {"dev": "nobody", "ct": b"\x02"}]})
        assert r["ok"] and r["stored"] == 1
        r = await b.c.request({"t": "p2p.key_get", "region": "r1"})
        assert r["network"] == "net12345678" and r["ct"] == b"\x01" * 48 and len(r["devices"]) == 3
        # 全员关闭 → 大屏提示；有新数据 → 撤销
        for cl in (host, b):
            r = await cl.c.request({"t": "p2p.state", "region": "r1", "server_off": True})
        assert r["effective"] and not r["locked"]
        assert store.board_snapshot("r1", set())["self_host"] == {"locked": False, "effective": True, "history": True}
        await host.put("r1", path="a2.py")
        await host.wait(lambda x: x["t"] == "bundle.ack" and x.get("seq") == 2)
        await asyncio.sleep(0.2)
        assert store.board_snapshot("r1", set())["self_host"]["effective"] is False
        for cl in (host, b):
            await cl.c.close()
        # 组织锁定：订阅被拒，开关报告仍可用
        policy(store.db, "org")
        store.db.execute("UPDATE policy SET mode='self_host' WHERE org='org'")
        store.db.commit()
        c = Client(srv.url, d["C"])
        await c.c.connect()
        r = await c.c.request({"t": "subscribe", "region": "r1", "since": [0, 0]})
        assert r["ok"] is False and r["error"] == "self_host_only"
        r = await c.c.request({"t": "p2p.key_get", "region": "r1"})
        assert r["locked"] and r["effective"]
        await c.c.close()
    try:
        run(main())
    finally:
        store.close()

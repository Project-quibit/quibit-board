# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work
"""PB-99-13 / PBT-7：星型同步。真守护进程 + 真服务端；p2p_loopback 让组员直接连主持的本机端口，不起 EasyTier。

经 EasyTier 的同一流程见 test_star_live.py。
"""
import json
import os
import time

import pytest

from pb import features, tunnel
from pbcore import proto
from pbserver.store import Store

from helpers import Server, enable_features
from test_integration import CFG, REGION, Machine
from test_sync_modes import edit, read, until

EXTRA = {"p2p_loopback": True, "area_cooldown": 0}


def make(base, names, p2p, extra=None, signal=None):
    cfg = json.loads(json.dumps(CFG))
    cfg["area_cooldown"] = 0
    cfg["tiers"]["free"].update(bundle_rate=50, bundle_cap=50, slots=8)
    srv = Server(base / "srv", cfg=cfg)
    st = Store(srv.db, proto.server_config(cfg))
    st.region_create(REGION, "org", "free")
    st.member_add("org", "acc")
    st.close()
    srv.start()
    ms = [Machine(base, n, srv) for n in names]
    st = Store(srv.db, proto.server_config(cfg))
    for m in ms:
        st.enroll(m.pub, "acc", m.name)
        m.pb = os.path.join(m.repo, ".git", "pb")
        p = os.path.join(m.pb, "config.json")
        c = json.load(open(p, encoding="utf-8"))
        c.update(EXTRA if extra is None else extra)
        json.dump(c, open(p, "w", encoding="utf-8"))
        if m.name in p2p:
            enable_features(m.pb, [*features.MIGRATED, "p2p"])
    st.close()
    return srv, ms


def rows(srv):
    st = Store(srv.db, proto.server_config(CFG))
    try:
        return st.rows_since(REGION, 0, 100000)
    finally:
        st.close()


def server_files(srv):
    """服务器收到的 (设备, 文件)。"""
    from pbcore import cbor
    out = set()
    for r in rows(srv):
        for s in r["steps"]:
            for f in cbor.loads(bytes(s)).get("files") or []:
                out.add((r["machine"], f["path"]))
    return out


def begin(ms):
    for m in ms:
        m.start()
    for m in ms:
        assert m.call("sync", action="mode", mode="force", confirmed=True)["ok"]


def star(ms, timeout=30):
    """等所有组员都接到同一位主持，返回主持。"""
    def ok():
        st = [m.call("status") for m in ms]
        if all(s["p2p"]["star"] and s["state"] == "online" for s in st):
            h = [m for m, s in zip(ms, st) if s["p2p"]["host"]]
            if len(h) == 1:
                return h[0]
    return until(ok, timeout, "star: " + str([m.call("status").get("p2p") for m in ms]))


def p2p_server(m, off):
    tunnel.server(m.pb, off)
    assert m.call("p2p", report=True)["ok"]


def kill(m):
    m.proc.kill()
    m.proc.wait(10)
    m.proc = None


def finish(srv, ms):
    for m in ms:
        if m.proc:
            m.stop()
    srv.stop()


def test_star_with_server(tmp_path):
    """有人开着数据交换：组内经主持同步，主持和服务器双向搬运；关了的人经主持上传；没开 p2p 的人照样收到。"""
    srv, ms = make(tmp_path, ["a", "b", "c", "d"], p2p=("a", "b", "c"))
    a, b, c, d = ms
    try:
        tunnel.save(c.pb, dict(tunnel.load(c.pb), server_off=True))
        begin(ms)
        host = star([a, b, c])
        assert host is not c                                   # PB-99-3：关了的人不进随机池
        edit(a, "src/a.txt", "from a\n")
        edit(c, "src/c.txt", "from c\n")
        edit(d, "src/d.txt", "from d\n")
        for m in ms:
            for n in "acd":
                until(lambda: read(m, f"src/{n}.txt") == f"from {n}\n", 15, f"{m.name} {n}")
        until(lambda: {(a.mid, "src/a.txt"), (c.mid, "src/c.txt"), (d.mid, "src/d.txt")} <= server_files(srv), 15, "server")
        rs = rows(srv)
        assert len({bytes(r["b"]) for r in rs}) == len(rs)      # 没有重复上传
        # 任务板：没关的直接走服务器；关了的走主持
        r = a.call("task", action="publish", task="TD-1", title="t", desc="x", range=["src/**"])
        assert r["ok"], r
        assert any(x["title"] == "t" for x in b.call("task", action="list")["tasks"])
        # 主持突然没了：重选，没同步完的也不丢
        rest = [m for m in (a, b, c) if m is not host]
        edit(rest[0], "src/before.txt", "x\n")
        kill(host)
        edit(rest[0], "src/during.txt", "y\n")
        new = star(rest, 60)
        assert new is not host and new is not c
        edit(rest[1], "src/after.txt", "z\n")
        for m in (*rest, d):
            for n, t in (("before", "x\n"), ("during", "y\n"), ("after", "z\n")):
                until(lambda: read(m, f"src/{n}.txt") == t, 20, f"{m.name} {n}")
        for m in rest:
            bad = [n for n in m.call("status")["notices"] if n["kind"] in ("fork", "nack", "log_hash", "bad_push", "missing", "host")]
            assert not bad and not m.call("status")["frozen"], bad
    finally:
        finish(srv, ms)


def test_star_all_off_then_one_returns(tmp_path):
    """全员关闭：服务器收不到任何内容，组内照常；有人重新打开后主持补传。服务器中途停机不影响组内。"""
    srv, ms = make(tmp_path, ["a", "b"], p2p=("a", "b"))
    a, b = ms
    try:
        for m in ms:
            tunnel.save(m.pb, dict(tunnel.load(m.pb), server_off=True))
        begin(ms)
        star(ms)
        edit(a, "src/a.txt", "1\n")
        edit(b, "src/b.txt", "2\n")
        until(lambda: read(b, "src/a.txt") == "1\n" and read(a, "src/b.txt") == "2\n", what="group only")
        assert not rows(srv)
        srv.stop()                                             # 服务器没了：已接通的组不受影响
        edit(a, "src/a2.txt", "3\n")
        until(lambda: read(b, "src/a2.txt") == "3\n", what="server down")
        srv.start()
        until(lambda: a.call("p2p", report=True)["ok"], 20)
        assert not rows(srv)
        p2p_server(a, False)
        for _ in range(12):                                    # 连着来好几轮，前一轮正在起主持服务时被打断也不能坏
            a.call("p2p", report=True)
            time.sleep(0.12)
        want = {(a.mid, "src/a.txt"), (b.mid, "src/b.txt"), (a.mid, "src/a2.txt")}
        until(lambda: want <= server_files(srv), 40, "backfill")
        assert star(ms) is a                                   # 只有 a 开着数据交换
        edit(b, "src/b2.txt", "4\n")
        until(lambda: read(a, "src/b2.txt") == "4\n" and (b.mid, "src/b2.txt") in server_files(srv), what="after")
    finally:
        finish(srv, ms)


def test_host_signature_cannot_log_in_to_server(tmp_path):
    """主持拿不到能冒充组员登录服务器的签名（PBS-42-9）。"""
    import asyncio
    from pbcore import objects as O
    from pb.netclient import Conn, ProtoError
    srv = Server(tmp_path / "srv")
    st = Store(srv.db, proto.server_config(CFG))
    st.region_create(REGION, "org", "free")
    st.member_add("org", "acc")
    k = O.Ed25519PrivateKey.generate()
    st.enroll(O.pub_bytes(k), "acc", "D")
    st.close()
    srv.start()

    async def main():
        with pytest.raises(ProtoError):
            await Conn(srv.url, k, host_pk=b"\x01" * 32).connect()
        c = Conn(srv.url, k)
        await c.connect()
        await c.close()
    try:
        asyncio.run(main())
    finally:
        srv.stop()

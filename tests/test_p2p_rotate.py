# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work
"""PB-99-15 / PBT-8 / PBS-46：换网络密钥、设备离开自动换、组织切回后补传、信令限速。"""
import asyncio
import json
import os
import secrets
import urllib.request

from pb import features, p2pkey
from pb.p2pnode import Node
from pbcore import proto
from pbserver import member
from pbserver.store import Store

from helpers import Server, enable_features
from test_integration import CFG, REGION, Machine
from test_star import EXTRA, begin, finish, rows, server_files, star
from test_sync_modes import edit, read, until

TOKEN = secrets.token_hex(32)


def make(base, cfg_extra):
    cfg = json.loads(json.dumps(CFG))
    cfg.update(area_cooldown=0, **cfg_extra)
    cfg["tiers"]["free"].update(bundle_rate=50, bundle_cap=50, slots=8)
    (base / "link.token").write_text(TOKEN, encoding="utf-8")
    srv = Server(base / "srv", cfg=cfg, args=["--link-token", str(base / "link.token")])
    st = Store(srv.db, proto.server_config(cfg))
    st.region_create(REGION, "org", "free")
    st.member_add("org", "acc")
    member.policy(st.db, "org")
    st.db.execute("UPDATE policy SET mode='self_host' WHERE org='org'")      # 组织锁定在仅自主持协作
    st.db.commit()
    st.close()
    srv.start()
    ms = [Machine(base, n, srv) for n in ("a", "b")]
    st = Store(srv.db, proto.server_config(cfg))
    for m in ms:
        st.enroll(m.pub, "acc", m.name)
        m.pb = os.path.join(m.repo, ".git", "pb")
        p = os.path.join(m.pb, "config.json")
        c = json.load(open(p, encoding="utf-8"))
        c.update(EXTRA)
        json.dump(c, open(p, "w", encoding="utf-8"))
        enable_features(m.pb, [*features.MIGRATED, "p2p"])
    st.close()
    return srv, ms


def keys(srv):
    st = Store(srv.db, proto.server_config(CFG))
    try:
        return sorted((r[0], r[1]) for r in st.team_db(REGION).execute("SELECT machine, network FROM p2p_keys"))
    finally:
        st.close()


def web(srv, op, account="acc"):
    req = urllib.request.Request(f"http://127.0.0.1:{srv.port}/local/web", data=json.dumps({"op": op, "account": account}).encode(),
                                 headers={"Content-Type": "application/json", "X-PB-Local": "1", "X-PB-Link": TOKEN})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def test_rotate_then_unlock_backfills_and_rate_limit(tmp_path):
    srv, ms = make(tmp_path, {"p2p_rate": 120})
    a, b = ms
    try:
        begin(ms)
        star(ms)
        edit(a, "src/a.txt", "locked\n")
        until(lambda: read(b, "src/a.txt") == "locked\n", what="group sync while locked")
        assert not rows(srv)                                             # 锁定期间服务器收不到

        r = a.call("p2p", rotate=True)
        assert r["ok"] and r["devices"] == 2, r
        k1 = keys(srv)
        assert [m for m, _ in k1] == sorted([a.mid, b.mid]) and len({n for _, n in k1}) == 1
        assert b.call("p2p", rotate=True)["ok"]
        k2 = keys(srv)
        assert len({n for _, n in k2}) == 1 and k2[0][1] != k1[0][1]     # 换了网络，旧密文作废

        st = Store(srv.db, proto.server_config(CFG))
        st.db.execute("UPDATE policy SET mode='site' WHERE org='org'")   # 管理员切回（主页走 /local/web）
        st.db.commit()
        st.close()
        web(srv, "teams")
        until(lambda: (a.mid, "src/a.txt") in server_files(srv), 40, "backfill after unlock")

        errs = [a.call("p2p", rotate=True) for _ in range(70)]           # 每次两条信令，超过 120 条就被限速
        assert any(e.get("error") == "rate" for e in errs), errs[-1]
    finally:
        finish(srv, ms)


class FakeSig:
    def __init__(self, reply):
        self.reply, self.sent = reply, []

    async def request(self, m, timeout=5):
        self.sent.append(m)
        return self.reply if m["t"] == "p2p.key_get" else {"ok": True}


class FakeDaemon:
    def __init__(self, pb_dir, sig):
        self.git = type("G", (), {"pb_dir": pb_dir})()
        self.region, self.machine, self.sig, self.notes = REGION, "me", sig, []

    def notice(self, kind, text, **_):
        self.notes.append(text)


def test_host_rotates_when_a_key_holder_left(tmp_path):
    from pbcore import objects as O
    me_dir, peer_dir = str(tmp_path / "me"), str(tmp_path / "peer")
    devs = []
    for name, d in (("me", me_dir), ("peer", peer_dir)):
        k = O.Ed25519PrivateKey.generate()
        xp, xs = p2pkey.xpub_signed(d, k)
        devs.append({"machine": name, "pub": O.pub_bytes(k), "xpub": xp, "xsig": xs})
    old = p2pkey.new_network()
    ct = p2pkey.wrap(old, devs[0]["xpub"])
    reply = {"ok": True, "network": old["network"], "ct": ct, "any": True, "have": ["me", "peer", "gone"], "devices": devs}
    n = Node(FakeDaemon(me_dir, FakeSig(reply)))
    net = asyncio.run(n.network(create=True))                            # 主持：持钥的 gone 已不在板上
    assert net["network"] != old["network"] and n.d.notes
    put = [m for m in n.d.sig.sent if m["t"] == "p2p.key_put"][-1]
    assert put["network"] == net["network"] and {w["dev"] for w in put["wraps"]} == {"me", "peer"}

    n2 = Node(FakeDaemon(me_dir, FakeSig(dict(reply, have=["me", "peer"]))))
    assert asyncio.run(n2.network(create=True))["network"] == old["network"]   # 没人离开：不换
    n3 = Node(FakeDaemon(me_dir, FakeSig(reply)))
    assert asyncio.run(n3.network(create=False))["network"] == old["network"]  # 组员不自己换

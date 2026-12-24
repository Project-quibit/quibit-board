# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

import os

import pytest

from pbcore import objects as O, proto
from pbserver.store import Store

from test_objects import mkstep


def setup(tmp_path, tier="free"):
    st = Store(str(tmp_path / "s.db"), proto.server_config({"checkpoint_every": 2}),
               signer=lambda b: b"S" * 64)
    st.region_create("r1", "org", tier)
    st.member_add("org", "acc")
    return st


class Dev:
    def __init__(self, st, name="m", region="r1"):
        self.priv = O.Ed25519PrivateKey.generate()
        self.pub = O.pub_bytes(self.priv)
        self.mid = st.enroll(self.pub, "acc", name)
        self.mseq, self.prev, self.region = 0, O.ZERO32, region

    def bundle(self, path="a.py", base_seq=0, mseq=None, prev=None):
        sb = [O.encode_step(mkstep(path=path))]
        m = self.mseq + 1 if mseq is None else mseq
        meta = O.make_bundle(region=self.region, machine=self.mid, mseq=m,
                             prev=self.prev if prev is None else prev, base_seq=base_seq, t_client=0,
                             step_ids=[O.step_id(b) for b in sb])
        mb = O.encode_bundle(meta)
        cb = O.check_bundle(mb, O.sign(self.priv, O.bundle_id(mb)), sb, self.pub)
        return cb

    def advance(self, cb):
        self.mseq, self.prev = cb.meta["mseq"], cb.bid


def put(st, dev, cb, now=1.0):
    return st.accept_batch([{"region": "r1", "machine": dev.mid, "cb": cb}], now)[0]


def test_total_order_idempotent_chain(tmp_path):
    st = setup(tmp_path)
    a, b = Dev(st, "A"), Dev(st, "B")
    assert put(st, a, a.bundle())["reason"] == "no_slot"
    for d in (a, b):
        assert st.slot_acquire("r1", d.mid, 3, 0)["ok"]
    seqs = []
    for d in (a, b, a, b):
        cb = d.bundle()
        r = put(st, d, cb)
        assert r["status"] == "ok"
        d.advance(cb)
        seqs.append(r["seq"])
    assert seqs == [1, 2, 3, 4]
    # 日志哈希链
    h = O.ZERO32
    for row in st.rows_since("r1", 0, 100):
        h = O.log_hash(h, row["seq"], O.bundle_id(row["b"]))
        assert h == row["h"]
    assert st.head("r1")["h"] == h
    # 检查点每 2 个序号
    assert st.team_db("r1").execute("SELECT COUNT(*) c FROM checkpoints").fetchone()["c"] == 2
    # 重发同一批：幂等
    cb = a.bundle()
    r1 = put(st, a, cb)
    r2 = put(st, a, cb)
    assert r2["status"] == "dup" and r2["seq"] == r1["seq"]
    a.advance(cb)
    # 跳号
    assert put(st, a, a.bundle(mseq=a.mseq + 2))["reason"] == "gap"
    # 同 mseq 不同内容：分叉冻结
    r = put(st, a, a.bundle(path="other.py", mseq=a.mseq, prev=O.ZERO32))
    assert r["reason"] == "fork"
    assert put(st, a, a.bundle())["reason"] == "frozen"


def test_concurrency_conflict_and_over_lease(tmp_path):
    st = setup(tmp_path)
    a, b = Dev(st, "A"), Dev(st, "B")
    for d in (a, b):
        st.slot_acquire("r1", d.mid, 3, 0)
    cell = O.file_cell("x.py")
    res = st.lease_acquire("r1", a.mid, [{"target": cell, "path": "x.py", "mode": "exclusive"}], 90, 1.0)
    assert res[0]["granted"]
    res_b = st.lease_acquire("r1", b.mid, [{"target": cell, "path": "x.py", "mode": "exclusive"}], 90, 1.0)
    # PBG-34-5：同一文件两边都拿到，只互相告知；改到同一行时才在收批时生成冲突单
    assert res_b[0]["granted"] and res_b[0]["conflicts"][0]["holder"] == a.mid
    # glob 租约与具体文件冲突
    res_g = st.lease_acquire("r1", b.mid, [{"target": "g:src/**", "path": "", "mode": "exclusive"}], 90, 1.0)
    assert res_g[0]["granted"]
    res_c = st.lease_acquire("r1", a.mid, [{"target": O.file_cell("src/q.py"), "path": "src/q.py",
                                            "mode": "exclusive"}], 90, 1.0)
    assert res_c[0]["granted"] and res_c[0]["conflicts"][0]["holder"] == b.mid   # PBG-34-5：只告知
    ca = a.bundle("x.py")
    ra = put(st, a, ca)
    a.advance(ca)
    cbb = b.bundle("x.py", base_seq=0)
    rb = put(st, b, cbb)
    assert rb["notes"]["concurrent"] == [[cell, ra["seq"]]]
    assert rb["notes"]["over_lease"][0][1] == a.mid
    assert rb["conflicts"][0]["assignee"] == b.mid
    assert len(st.conflicts_list("r1", "open")) == 1
    assert st.conflict_close("r1", rb["conflicts"][0]["id"], a.mid)
    # base_seq 已追上：不算并发
    b.advance(cbb)
    rb2 = put(st, b, b.bundle("x.py", base_seq=rb["seq"]))
    assert "concurrent" not in rb2["notes"]


def test_lease_ttl_renew_force_and_restart(tmp_path):
    st = setup(tmp_path)
    a, b = Dev(st, "A"), Dev(st, "B")
    r = st.lease_acquire("r1", a.mid, [{"target": "f:1", "path": "p", "mode": "exclusive"}], 10, 100.0)
    lid = r[0]["id"]
    assert st.lease_renew("r1", a.mid, [lid], 10, 105.0) == [lid]
    assert st.lease_force("r1", b.mid, lid, 106.0, None)[1] == "holder_online"
    assert st.lease_force("r1", b.mid, lid, 106.0, 30.0)[1] == "holder_online"
    assert st.lease_force("r1", b.mid, lid, 106.0, 100.0)[0]
    r = st.lease_acquire("r1", a.mid, [{"target": "f:2", "path": "p2", "mode": "shared"}], 10, 200.0)
    st.restart_grace(205.0)  # 顺延到 205+60
    assert st.lease_expire(215.0) == []
    assert len(st.lease_expire(300.0)) == 1


def test_slots_free_limit_and_replace(tmp_path):
    st = setup(tmp_path)
    devs = [Dev(st, f"M{i}") for i in range(4)]
    for d in devs[:3]:
        assert st.slot_acquire("r1", d.mid, 3, 0)["ok"]
    full = st.slot_acquire("r1", devs[3].mid, 3, 0)
    assert not full["ok"] and len(full["holders"]) == 3
    assert st.slot_replace("r1", devs[3].mid, devs[0].mid, 10)[1] == "not_idle"
    ok, why, _ = st.slot_replace("r1", devs[3].mid, devs[0].mid, 4000)
    assert ok


def test_revoke_releases(tmp_path):
    st = setup(tmp_path)
    a = Dev(st, "A")
    st.slot_acquire("r1", a.mid, 3, 0)
    st.lease_acquire("r1", a.mid, [{"target": "f:1", "path": "p", "mode": "exclusive"}], 90, 1.0)
    st.revoke(a.mid)
    assert st.device(a.mid)["revoked_at"] is not None
    assert st.leases_list("r1", 1.0) == []


def test_cross_team_isolation(tmp_path):
    """PB-47-6：A 团队的会话读不到 B 团队的任何东西；每个团队一个库、目录名随机。"""
    st = setup(tmp_path)                       # org：区域 r1，成员 acc
    st.region_create("x1", "org-b", "paid")
    st.member_add("org-b", "acc-b")
    a = Dev(st, "A")
    b = Dev(st, "B", region="x1")
    st.db.execute("UPDATE devices SET account_id='acc-b' WHERE machine_id=?", (b.mid,))
    for dev, region in ((a, "r1"), (b, "x1")):
        assert st.slot_acquire(region, dev.mid, None, 1.0)["ok"]
    cb = a.bundle("secret/plan.md")
    assert put(st, a, cb)["status"] == "ok"
    a.advance(cb)
    st.lease_acquire("r1", a.mid, [{"target": "f:secret/plan.md", "path": "secret/plan.md"}], 90, 1.0)

    # 1. 库文件分开，目录名不含团队名
    d1, d2 = st.team_dir("org"), st.team_dir("org-b")
    assert d1 and d2 and d1 != d2 and "org" not in d1 and "org" not in d2
    assert (tmp_path / "teams" / d1 / "team.db").exists() and (tmp_path / "teams" / d2 / "team.db").exists()
    tb = st.team_db("x1")
    for table in ("bundles_hot", "leases", "cells", "cell_touch", "slots"):
        assert all(r["region_id"] == "x1" for r in tb.execute(f"SELECT region_id FROM {table}"))
    assert tb.execute("SELECT COUNT(*) c FROM regions WHERE id='r1'").fetchone()["c"] == 0

    # 2. 访问判定只看服务器自己的成员表
    assert st.can_access("acc", "r1") and not st.can_access("acc", "x1")
    assert st.can_access("acc-b", "x1") and not st.can_access("acc-b", "r1")
    assert [r["id"] for r in st.regions_for_account("acc-b")] == ["x1"]

    # 3. 模块、文件、diff（批）、任务（租约）、冲突：从 B 的区域都看不到 A 的
    assert st.rows_since("x1", 0, 100) == []
    assert st.find_bundle("x1", cb.bid) is None          # 不跨团队去重：没法探测别家是否有某个批
    assert st.leases_list("x1", 1.0) == []
    assert st.conflicts_list("x1") == []
    assert [h["machine"] for h in st.slot_holders("x1", 1.0)] == [b.mid]

    # 4. 拿 A 的批冒充 B 的区域上报：区域对不上就进不了 A 的库
    r = st.accept_batch([{"region": "nope", "machine": a.mid, "cb": cb}], 2.0)[0]
    assert r == {"status": "nack", "reason": "no_region"}
    assert st.bundle_count("r1") == 1 and st.bundle_count("x1") == 0

    # 5. 区域 ID 全局唯一，不能在别的团队下重名创建
    import pytest
    with pytest.raises(Exception):
        st.region_create("r1", "org-b", "free")
    st.close()


def test_area_cooldown(tmp_path):
    """PB-50：每台机器一个工作区；每次声明变化都受冷却；服务器也按工作区拦租约。"""
    st = setup(tmp_path)
    a = Dev(st, "A")
    assert st.area_set("r1", a.mid, ["src/**"], 100.0, 600)["ok"]            # 第一次不受冷却
    r = st.area_set("r1", a.mid, ["src/**", "lib/x.py"], 200.0, 600)         # 扩大
    assert not r["ok"] and r["error"] == "cooldown" and r["wait"] == 500.0
    r = st.area_set("r1", a.mid, ["src/**", "lib/x.py"], 700.0, 600)
    assert r["ok"] and r["area"]["last_change"] == 700.0
    assert st.area_set("r1", a.mid, ["src/**", "lib/x.py"], 710.0, 600)["ok"]   # 重报相同的值不算变化
    lid = lambda p: {"target": "f:" + p, "path": p, "mode": "exclusive"}
    r = st.lease_acquire("r1", a.mid, [lid("lib/x.py"), lid("lib/y.py"), lid("设计手册/a.md")], 90, 711.0)
    assert [x["granted"] for x in r] == [True, False, True] and r[1]["error"] == "out_of_area"
    assert not st.area_set("r1", a.mid, ["src/**"], 720.0, 600)["ok"]        # 改回去也是一次声明，同样受冷却
    assert st.area_set("r1", a.mid, ["src/**"], 1300.0, 600)["ok"]
    assert st.areas_list("r1") == [{"machine": a.mid, "globs": ["src/**"], "last_change": 1300.0}]
    st.close()


def _fbundle(dev, path, old, new, base_seq=0):
    """带改前改后 blob 与改动块的一批（PBG-34）。"""
    from pbcore import linemap
    from hashlib import sha1
    oid = lambda d: sha1(b"blob %d\0" % len(d) + d).digest()
    st = {"v": 1, "kind": "edit", "intent": "改", "lane_seq": 1, "t": 0, "refs": [], "lease": [], "resolves": [],
          "files": [{"path": path, "op": "M", "add": 0, "del": 0, "mod": 1, "cells": [O.file_cell(path)],
                     "before": oid(old), "after": oid(new), "hunks": linemap.hunks(old, new)}]}
    sb = [O.encode_step(st)]
    meta = O.make_bundle(region=dev.region, machine=dev.mid, mseq=dev.mseq + 1, prev=dev.prev, base_seq=base_seq,
                         t_client=0, step_ids=[O.step_id(b) for b in sb])
    mb = O.encode_bundle(meta)
    return O.check_bundle(mb, O.sign(dev.priv, O.bundle_id(mb)), sb, dev.pub)


def test_line_level_conflicts(tmp_path):
    """PBG-34：同一文件的不同行不冲突；改到同一行才冲突；对方的改动先换算到本机的坐标再比。"""
    st = setup(tmp_path)
    a, b, c = Dev(st, "A"), Dev(st, "B"), Dev(st, "C")
    for d in (a, b, c):
        assert st.slot_acquire("r1", d.mid, 3, 0)["ok"]
    base = b"".join(b"line%d\n" % i for i in range(10))
    va = base.replace(b"line2\n", b"LINE2\n")
    cb = _fbundle(a, "x.py", base, va); ra = put(st, a, cb); a.advance(cb)
    # B 基于同一版本改第 8 行：不同行，不冲突
    vb = base.replace(b"line7\n", b"LINE7\n")
    cb = _fbundle(b, "x.py", base, vb); rb = put(st, b, cb); b.advance(cb)
    assert rb["status"] == "ok" and not rb["conflicts"] and "concurrent" not in rb["notes"]
    # C 基于同一版本也改第 3 行：撞 A
    vc = base.replace(b"line2\n", b"other\n")
    cb = _fbundle(c, "x.py", base, vc); rc = put(st, c, cb); c.advance(cb)
    assert rc["conflicts"] and rc["conflicts"][0]["lines"] == [[3, 3]]
    # A 在自己的新版本（顶上插了两行）上改原来的第 8 行：坐标要换算后才撞上 B
    va2 = b"top\ntop\n" + va
    cb = _fbundle(a, "x.py", va, va2); put(st, a, cb); a.advance(cb)
    va3 = va2.replace(b"line7\n", b"mine7\n")
    cb = _fbundle(a, "x.py", va2, va3); r = put(st, a, cb); a.advance(cb)
    assert r["conflicts"] and r["conflicts"][0]["machine_early"] == b.mid
    # 改成完全一样：视为一致
    cb = _fbundle(c, "x.py", base, vb); r = put(st, c, cb)
    assert r["status"] == "ok" and all(x["machine_early"] != b.mid for x in r["conflicts"])


def test_backup_fsck_delete_export_case_and_rename(tmp_path):
    """PBG-33-3、4、12、13、14。"""
    st = setup(tmp_path)
    a = Dev(st, "A")
    assert st.slot_acquire("r1", a.mid, 3, 0)["ok"]
    cb = a.bundle("Src/A.py"); put(st, a, cb); a.advance(cb)
    cb = a.bundle("src/a.py"); r = put(st, a, cb); a.advance(cb)
    assert r["notes"]["case_clash"] == [["src/a.py", "Src/A.py"]]
    # 改名：本机租约跟到新路径
    st.lease_acquire("r1", a.mid, [{"target": O.file_cell("old.py"), "path": "old.py", "mode": "exclusive"}], 90, 1.0)
    s = mkstep(path="new.py"); s["files"][0].update(op="R", **{"from": "old.py"})
    s["files"][0]["cells"].append(O.file_cell("old.py"))
    sb = [O.encode_step(s)]
    meta = O.make_bundle(region="r1", machine=a.mid, mseq=a.mseq + 1, prev=a.prev, base_seq=0, t_client=0,
                         step_ids=[O.step_id(b) for b in sb])
    mb = O.encode_bundle(meta)
    cb = O.check_bundle(mb, O.sign(a.priv, O.bundle_id(mb)), sb, a.pub)
    r = put(st, a, cb); a.advance(cb)
    assert r["notes"]["renamed"][0][:2] == ["old.py", "new.py"]
    assert any(lv["path"] == "new.py" for lv in st.leases_list("r1", 1.0))
    # 备份、自检
    made = st.backup(str(tmp_path / "bk"), keep=14)
    assert made[0] == "directory.db" and len(made) == 2
    assert os.path.normpath(made[1]).startswith(os.path.normpath(st.sandbox("org").path("backup")))   # PBS-39-3
    assert st.fsck() == []
    # 导出、注销
    ex = st.team_export("org")
    assert ex["regions"][0]["head_seq"] == 3 and len(ex["regions"][0]["bundles"]) == 3
    assert st.account_delete("acc") == 1
    assert st.device(a.mid)["name"] == "已注销成员" and st.device(a.mid)["revoked_at"]
    assert st.bundle_count("r1") == 3          # 批保留


def test_web_team_invite_enroll(tmp_path):   # WEB-45
    import pytest
    from pbcore import proto
    from pbserver.store import Store, StoreError
    st = Store(str(tmp_path / "s.db"), proto.server_config(None))
    t = st.team_create("a@x.com", "队伍一")
    assert st.can_access("a@x.com", t["region"]) and not st.can_access("b@x.com", t["region"])
    with pytest.raises(StoreError):
        st.invite_create(t["org"], "b@x.com")
    inv = st.invite_create(t["org"], "a@x.com")
    assert len(inv["code"]) == 10 and not set(inv["code"]) & set("0O1I")
    assert st.invite_redeem("b@x.com", "WRONGCODE1") is None
    info = st.invite_redeem("b@x.com", inv["code"].lower())
    assert info["members"] == 2 and st.can_access("b@x.com", t["region"])
    assert [x["name"] for x in st.teams_of("b@x.com")] == ["队伍一"]
    mid = st.enroll_web(bytes(range(32)), "b@x.com", "笔记本")
    with pytest.raises(StoreError):
        st.enroll_web(bytes(range(32)), "a@x.com", "抢")
    assert st.device(mid)["account_id"] == "b@x.com"
    st.team_create("a@x.com", "t1")                      # PB-97：普通会员 2 个
    with pytest.raises(StoreError):
        st.team_create("a@x.com", "too many")
    st.close()


def test_team_limit_by_tier_and_unlimited_join(tmp_path):   # PB-97
    import time
    import pytest
    from pbcore import proto
    from pbserver.store import Store, StoreError
    st = Store(str(tmp_path / "s.db"), proto.server_config(None))
    for i in range(2):
        st.team_create("m@x.com", f"m{i}")
    with pytest.raises(StoreError, match="team limit"):
        st.team_create("m@x.com", "m2")
    st.db.execute("UPDATE profiles SET premium=? WHERE account=?", (time.time() + 86400, "m@x.com"))
    for i in range(2, 10):
        st.team_create("m@x.com", f"m{i}")
    with pytest.raises(StoreError, match="team limit"):
        st.team_create("m@x.com", "m10")
    st.db.execute("UPDATE profiles SET premium=? WHERE account=?", (time.time() - 1, "m@x.com"))
    assert st.team_limit("m@x.com") == 2 and len(st.teams_of("m@x.com")) == 10   # 到期后已建的不受影响
    orgs = [r["org_id"] for r in st.db.execute("SELECT org_id FROM team_meta WHERE owner='m@x.com'")]
    for org in orgs:                                       # 加入不限
        st.member_add(org, "j@x.com")
    assert len(st.teams_of("j@x.com")) == 10
    st.close()


def test_board_sandbox_confines_team_db(tmp_path):   # PB-96
    import sqlite3
    import pytest
    from pbcore import proto
    from pbserver.store import Store
    from pbserver.sandbox import SandboxError
    st = Store(str(tmp_path / "s.db"), proto.server_config(None))
    a, b = st.team_create("a@x.com", "A"), st.team_create("b@x.com", "B")
    ta, sa, sb = st._t(a["region"]), st.sandbox(a["org"]), st.sandbox(b["org"])
    assert os.path.dirname(sa.path("team.db")) != os.path.dirname(sb.path("team.db"))
    with pytest.raises(sqlite3.DatabaseError):
        ta.execute("ATTACH DATABASE ? AS other", (sb.path("team.db"),))
    with pytest.raises(sqlite3.DatabaseError):
        ta.execute("VACUUM INTO ?", (str(tmp_path / "leak.db"),))
    for bad in ("../x", "/etc/passwd", "C:/x", "", "a/../../b"):
        with pytest.raises(SandboxError):
            sa.path(bad)
    out = sa.backup(ta, "20261220-012500", keep=1); sa.backup(ta, "20261220-012600", keep=1)
    assert not os.path.exists(out) and os.listdir(sa.path("backup")) == ["20261220-012600.db"]
    u = {x["org"]: x for x in st.sandboxes()}
    assert u[a["org"]]["db"] > 0 and u[a["org"]]["backups"] == 1
    st.close()


def test_board_snapshot_members_and_isolation(tmp_path):   # PB-68
    from pbcore import proto
    from pbserver.store import Store
    st = Store(str(tmp_path / "s.db"), proto.server_config(None))
    a = st.team_create("a@x.com", "A"); b = st.team_create("b@x.com", "B")
    mid = st.enroll_web(bytes(range(32)), "a@x.com", "台式机")
    st.enroll_web(bytes(range(1, 33)), "b@x.com", "别家")
    snap = st.board_snapshot(a["region"], {mid})
    assert snap["schema"] == "pbb.1" and [m["name"] for m in snap["members"]] == ["成员 " + __import__("pbserver.store", fromlist=["x"]).account_tag("a@x.com")[:4]]
    assert snap["members"][0]["online"] and snap["members"][0]["account"] == __import__("pbserver.store", fromlist=["x"]).account_tag("a@x.com") != "a"
    assert [m["name"] for m in st.board_snapshot(b["region"], set())["members"]] == ["成员 " + __import__("pbserver.store", fromlist=["x"]).account_tag("b@x.com")[:4]]
    assert st.board_snapshot("nope", set()) is None
    st.close()


def test_team_link_pending(tmp_path):   # PBS-26
    import pytest
    from pbcore import proto
    from pbserver.store import Store, StoreError
    st = Store(str(tmp_path / "s.db"), proto.server_config(None))
    t = st.team_create("a@x.com", "A")
    r = st.team_link(t["org"], "a@x.com", "repo", "Project-quibit/quibit-board")
    assert r["state"] == "pending" and len(r["link_state"]) == 32
    st.team_link(t["org"], "a@x.com", "org", "my-org")
    assert [x["name"] for x in st.team_info(t["org"])["links"]] == ["Project-quibit/quibit-board", "my-org"]
    for bad in (("repo", "nope"), ("org", "a/b"), ("repo", "a/b.git"), ("x", "a")):
        with pytest.raises(StoreError):
            st.team_link(t["org"], "a@x.com", *bad)
    with pytest.raises(StoreError):
        st.team_link(t["org"], "b@x.com", "org", "my-org")
    st.close()


def test_team_leave_and_rejoin_24h(tmp_path):   # WEB-48
    import pytest
    from pbcore import proto
    from pbserver.store import Store, StoreError
    st = Store(str(tmp_path / "s.db"), proto.server_config(None))
    t = st.team_create("a@x.com", "A"); org = t["org"]
    code = st.invite_create(org, "a@x.com")["code"]
    assert st.invite_redeem("b@x.com", code)
    r = st.team_leave(org, "b@x.com")
    assert r["rejoin_until"] and not st.is_member(org, "b@x.com")
    st.db.execute("UPDATE invites SET uses_left=0, expires_at=0")      # 原码已失效
    assert st.invite_redeem("b@x.com", code)["org"] == org             # 24 小时内照样能回来
    st.db.execute("UPDATE invites SET uses_left=5, expires_at=?", (1e12,))   # 原码重新有效也不行
    assert st.team_leave(org, "b@x.com")["rejoin_until"] is None      # WEB-48-5：回来过一次
    assert st.invite_redeem("b@x.com", code) is None
    code2 = st.invite_create(org, "a@x.com")["code"]
    assert st.invite_redeem("b@x.com", code2)                          # 新码可以
    st.team_leave(org, "b@x.com")
    st.db.execute("UPDATE invites SET uses_left=0, expires_at=0")
    st.db.execute("UPDATE member_left SET left_at=left_at-90000")      # 超过 24 小时
    assert st.invite_redeem("b@x.com", code2) is None
    assert st.invite_redeem("c@x.com", code) is None                  # 别人不能用失效码
    with pytest.raises(StoreError):
        st.team_leave(org, "c@x.com")
    assert st.team_leave(org, "a@x.com")["rejoin_until"] is None      # 建队人没有入队码
    st.close()


def test_avatar_saved_and_checked(tmp_path):
    """PBE-39：完整形象存到账号、进快照；字段和范围不对就拒绝。"""
    import json, pytest
    from pbcore import proto
    from pbserver import member
    from pbserver.store import Store
    st = Store(str(tmp_path / "s.db"), proto.server_config(None))
    a = st.team_create("a@x.com", "A"); st.enroll_web(bytes(range(32)), "a@x.com", "台式机")
    cfg = {"seed": "s", "hue": 40, "rot": 2, "sym": ["", "Q", "", "", "", ""], "bio": [{"kind": "arc", "at": .5, "len": 6, "bend": .1, "ph": 1}],
           "tech": [{"kind": "fin", "at": .3, "len": 4}], "acc": [{"kind": "halo"}], "extra": "丢掉"}
    p = member.transact(st.db, member.action, st, "a@x.com", "avatar", "", json.dumps(cfg))
    assert p["avatar"]["sym"][1] == "Q" and "extra" not in p["avatar"] and p["hue"] == 40
    assert st.board_snapshot(a["region"], set())["members"][0]["appearance"]["avatar"]["acc"] == [{"kind": "halo"}]
    for bad in ({**cfg, "hue": 400}, {**cfg, "sym": ["toolong"] + [""] * 5}, {**cfg, "acc": [{"kind": "halo"}, {"kind": "halo"}]},
                {**cfg, "bio": [{"kind": "x", "at": 0, "len": 1, "bend": 0, "ph": 0}]}):
        with pytest.raises(ValueError):
            member.action(st, "a@x.com", "avatar", "", json.dumps(bad))
    st.close()


def test_account_nick(tmp_path):
    """WEB-63：自己取名字，大屏和成员列表都用它；空值恢复默认；不合规的拒绝。"""
    from pbserver import member
    st = Store(str(tmp_path / "n.db"), proto.server_config({}))
    st.region_create("r1", "org", "free")
    st.member_add("org", "someone@example.test")
    k = O.Ed25519PrivateKey.generate()
    st.enroll(O.pub_bytes(k), "someone@example.test", "笔记本")
    code = "成员 " + __import__("pbserver.store", fromlist=["x"]).account_tag("someone@example.test")[:4]
    def name():
        """PBS-55：每个出口的名字都一样，数据里没有设备名和邮箱前缀。"""
        from pbserver import chat
        snap = st.board_snapshot("r1", set())
        assert "笔记本" not in str(snap) and "someone" not in str(snap), snap
        got = {m["name"] for m in snap["members"]} | {w["n"] for c in snap["chat"]["channels"] for w in c["who"]}
        got |= {st.shown_name(k_mid), chat._name(st, "someone@example.test", chat._devices(st, "r1")), st.p2p_key_get("r1", k_mid)["devices"][0]["name"]}
        got |= {p["name"] for p in member.view(st.db, "org", st.db.execute("SELECT 'x'").fetchone()[0])["people"]}
        assert len(got) == 1, got
        return got.pop()
    k_mid = O.machine_id_from_pub(O.pub_bytes(k))
    assert name() == code
    assert member.action(st, "someone@example.test", "nick", value="  阿  七 ")["nick"] == "阿 七"
    assert name() == "阿 七"
    assert member.members(st.db, "org")[0]["nick"] == "阿 七"
    for bad in ("a" * 21, "me@example.test", "官方客服", "Qui bit", "ａｄｍｉｎ", "a\u202eb", "a\u200bb", "x\ny\x07", "!!!"):   # 全角 admin、藏了方向符和零宽字符的也拒绝
        with pytest.raises(ValueError):
            member.action(st, "someone@example.test", "nick", value=bad)
    assert name() == "阿 七"
    assert member.clean_nick("Badminton") == "Badminton"
    assert member.action(st, "someone@example.test", "nick", value="")["nick"] is None and name() == code
    st.close()


def test_team_kind(tmp_path):   # PBS-60：协作板 / 学术板；旧库里的团队按协作板
    import sqlite3
    from pbserver.admin import web_call
    p = str(tmp_path / "k.db")
    cfg = proto.server_config(None)
    Store(p, cfg).close()
    db = sqlite3.connect(p)
    db.executescript("DROP TABLE team_meta; CREATE TABLE team_meta(org_id TEXT PRIMARY KEY, name TEXT NOT NULL, owner TEXT NOT NULL, created_at REAL NOT NULL);"
                     "INSERT INTO team_meta VALUES('t000000000001','旧队','o@x.test',1); INSERT INTO org_members VALUES('t000000000001','a@x.test');")
    db.commit()
    db.close()
    st = Store(p, cfg)
    try:
        assert web_call(st, "team-create", "a@x.test", "研究", "thesis")["kind"] == "thesis"
        assert web_call(st, "team-create", "a@x.test", "代码")["kind"] == "collab"
        assert web_call(st, "team-create", "b@x.test", "乱", "<b>") == {"error": "bad team kind"}
        assert {t["name"]: t["kind"] for t in web_call(st, "teams", "a@x.test")["teams"]} == {"旧队": "collab", "研究": "thesis", "代码": "collab"}
    finally:
        st.close()

# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

import json
import time
import pytest
from pbcore import proto, content
from pbserver import member, ghapp, pools
from pbserver.store import Store
from pb.apply import apply_one, merge, target
from pb.gitlayer import blob_id


@pytest.fixture
def team():
    st = Store(":memory:", proto.server_config(None))
    org = st.team_create("a", "test")["org"]
    yield st, org
    st.close()


def test_roles_kick_and_owner_override(team):
    st, o = team
    db = st.db
    code = st.invite_create(o, "a")["code"]
    st.invite_redeem("b", code)
    with pytest.raises(ValueError):
        member.action(st, "b", "mode", o, "manual")
    member.action(st, "a", "mode", o, "github")
    assert st.content_policy(o + "-main") == ("github", [])
    member.action(st, "a", "kick", o, member.digest("b"))
    assert not st.invite_redeem("b", code)
    st.invite_redeem("b", st.invite_create(o, "a")["code"])
    db.execute("UPDATE profiles SET github=101 WHERE account='b'")
    db.execute("UPDATE policy SET owners='[101]'")
    assert member.managers(db, o) == {"b"}
    assert not st.teams_of("a")[0]["admin"]
    assert st.invite_create(o, "a")
    st.team_leave(o, "b")
    assert member.managers(db, o) == {"a"}


def test_wallet(team):
    st, o = team
    db = st.db

    def act(op, value=""):
        return member.transact(db, member.action, st, "a", op, o, value)

    with pytest.raises(ValueError):
        act("contribute", "1")
    # synthetic fixture only
    db.execute(
        "INSERT INTO vouchers VALUES(?,?,?)",
        (member.digest("fixture"), 3000, time.time() + 20),
    )
    assert act("redeem", "fixture")["balance"] == 3000
    with pytest.raises(ValueError):
        act("redeem", "fixture")
    assert act("premium")["premium"] > time.time()
    assert act("contribute", "2000")["balance"] == 10
    act("plan", "week")
    assert st.region(o + "-main")["tier"] == "paid"
    db.execute("UPDATE policy SET expiry=?", (time.time() + 1000,))
    st.region(o + "-main")
    assert member.policy(db, o)["fund"] == 0
    assert st.board_snapshot(o + "-main", set())["gift"][1] == 2000
    db.execute("UPDATE profiles SET qualified=1")
    assert act("contribute", 510)["balance"] == -500
    with pytest.raises(ValueError):
        act("contribute", 1)
    with pytest.raises(ValueError):
        act("premium")
    assert (
        act("preferences", json.dumps(dict(hue=80, style=6, lang="en")))["lang"] == "en"
    )


def test_device_identity(team, monkeypatch):
    st, o = team
    db = st.db

    def mock(path, **kw):
        return (
            dict(device_code="mock", user_code="ABC", expires_in=100)
            if path == "device/code"
            else dict(access_token="fake")
        )

    monkeypatch.setattr(ghapp, "device", mock)
    monkeypatch.setattr(
        ghapp,
        "_call",
        lambda *args: (
            200,
            dict(
                id=12, login="sample", created_at="2017-01-01T00:00:00Z", total_count=10
            ),
        ),
    )
    assert ghapp.identity(db, "a", True)["code"] == "ABC"
    assert ghapp.identity(db, "a", False)["pending"]
    db.execute("UPDATE device_login SET next=0")
    assert ghapp.identity(db, "a", False)["qualified"]
    assert not db.execute("SELECT 1 FROM device_login").fetchone()
    ghapp.identity(db, "b", True)
    db.execute("UPDATE device_login SET next=0")
    with pytest.raises(ghapp.GhError):
        ghapp.identity(db, "b", False)


def test_pools(team):
    st, o = team
    for a in ("b", "c", "d"):
        st.member_add(o, a)
    member.action(st, "b", "role", "", "premium")
    r = o + "-main"
    for period, seconds in [("speed", 10), ("hour", 3600), ("month", 31 * 86400)]:
        assert pools.advance(st.db, r, 400, 10000, {period: 1000}) > 10000
        assert tuple(
            st.db.execute(
                "SELECT regular,vip FROM usage_pool WHERE period=?", (period,)
            ).fetchone()
        ) == (300, 100)
        assert pools.advance(st.db, r, 0, 10000 + seconds, {period: 1000}) == 0


def test_paths_and_merge(tmp_path):
    assert content.allowed("design/doc.md", "github")
    assert not content.allowed("src/file.py", "manual")
    assert content.allowed("guide/a", "manual", ["guide/**"])
    for p in (
        ".git/config",
        "../x",
        "C:/bad",
        "a/.git/hooks",
        "file:stream",
        ".pb/manual",
    ):
        with pytest.raises(ValueError):
            target(tmp_path, p)
    a, b, c = b"A\nb\n", b"a\nb\n", b"a\nB\n"
    assert merge(a, b, c) == b"A\nB\n"
    assert merge(a, b, a) == a
    file = tmp_path / "a"
    file.write_bytes(a)
    with pytest.raises(ValueError):
        apply_one(tmp_path, "a", [b, b"x"], [blob_id(b), blob_id(b"x")])
    assert file.read_bytes() == a
    assert apply_one(tmp_path, "a", [b, c], [blob_id(b), blob_id(c)]) == "applied"
    assert file.read_bytes() == b"A\nB\n"


def test_local_conflict(tmp_path):
    from test_store import setup, Dev, put

    st = setup(tmp_path)
    a, b = Dev(st, "a"), Dev(st, "b")
    try:
        st.slot_acquire("r1", a.mid, 3, 0)
        seq = put(st, a, a.bundle("x.py"))["seq"]
        req = dict(t="conflict.report", path="x.py", seq=seq)
        assert not st.collab("r1", b.mid, dict(req, path="bad.py"))["ok"]
        c = st.collab("r1", b.mid, req)["conflict"]
        assert c["machine_early"] == a.mid and c["assignee"] == b.mid
        assert st.collab("r1", b.mid, req)["idempotent"]
        req = dict(t="conflict.negotiate", cid=c["id"])
        assert st.collab("r1", b.mid, dict(req, action="yield"))["ok"]
        assert (
            st.collab("r1", a.mid, dict(req, action="accept"))["conflict"]["state"]
            == "closed"
        )
    finally:
        st.close()


def test_hosting_is_prepaid_per_gb_month(team):
    """PB-78：买一份用完再收；只有 100 MB 时一份管 10 个月。"""
    st, o = team
    db, mb, day = st.db, 10**6, 86400
    member.policy(db, o)
    db.execute("UPDATE policy SET fund=50")
    fund = lambda: member.policy(db, o)["fund"]
    run = lambda size, settle, d: member.transact(db, member.storage, db, o, size, settle, 1e9 + d * day)
    assert run(10**9, False, 0)["points"] == 32 and run(2500 * mb, False, 0) == dict(settled=False, bytes=2500 * mb, points=96, days=36)
    assert run(0, False, 0)["points"] == 0
    r = run(100 * mb, True, 0)
    assert (r["points"], r["days"], fund()) == (32, 300, 18)
    assert run(100 * mb, True, 0)["points"] == 0 and run(100 * mb, True, 150)["days"] == 150 and fund() == 18   # 没用完，不再收
    assert run(200 * mb, True, 200)["days"] == 50                    # 变大以后用得快：剩 100 天的量只管 50 天
    assert run(200 * mb, False, 249)["points"] == 0 and run(200 * mb, False, 250)["points"] == 32
    with pytest.raises(ValueError, match="insufficient funds"):
        run(200 * mb, True, 250)
    assert fund() == 18
    db.execute("UPDATE policy SET fund=32")
    assert run(200 * mb, True, 250)["days"] == 150 and fund() == 0

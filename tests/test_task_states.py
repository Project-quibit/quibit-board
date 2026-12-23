"""PB-28-9 / PBS-48：任务的四个状态。"""
import json
import sqlite3

from pbserver.store import Store, account_tag


def make():
    st = Store.__new__(Store)
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE board_tasks (region TEXT, task TEXT, title TEXT, members TEXT, descr TEXT, range TEXT, poster TEXT, "
               "state, note, state_by, state_at REAL, img, poster_acct, batch, PRIMARY KEY(region,task))")
    st._t = lambda region: db
    st.db = db
    db.row_factory = sqlite3.Row
    db.executescript("CREATE TABLE devices (machine_id TEXT, account_id TEXT, name TEXT); CREATE TABLE profiles (account TEXT, nick TEXT);"
                     "INSERT INTO devices VALUES ('p','p@example.test','台式机'),('a','a@example.test','笔记本');"
                     "INSERT INTO profiles VALUES ('p@example.test','阿七'),('a@example.test',NULL)")

    def call(who, action, **kw):
        return st.collab("r", who, dict(t="task.update", task="t1", action=action, **kw))
    return db, call


def test_four_states_in_order():
    db, call = make()
    assert call("p", "publish", title="检查")["state"] == "open"
    assert call("p", "done")["error"] == "not_participant"          # 没领取不能报完成
    assert call("a", "claim")["state"] == "doing"
    assert call("a", "verified", note="x")["error"] == "invalid_state"   # 不能跳级
    assert call("b", "done")["error"] == "not_participant"
    assert call("a", "done")["state"] == "verifying"
    assert call("a", "done")["error"] == "invalid_state"
    assert call("a", "verified")["error"] == "note_required"
    assert call("b", "verified", note="x")["error"] == "not_participant"
    r = call("p", "verified", note="全套测试通过")                   # 发布者也能验证
    assert r["state"] == "verified" and r["note"] == "全套测试通过"
    for act in ("claim", "release", "confirm"):
        assert call("a", act)["error"] == "task_verified"
    assert call("a", "range", range=["x"])["error"] == "task_verified"
    row = call("a", "list")["tasks"][0]
    assert row["state"] == "verified" and row["note"] == "全套测试通过" and len(row["members"]) == 1
    assert call("a", "reopen", note="实地没过")["state"] == "doing"


def test_verifying_survives_release_and_reopen_without_members():
    db, call = make()
    call("p", "publish", title="检查")
    call("a", "claim")
    call("a", "done")
    assert call("a", "release")["state"] == "verifying"             # 退出不改变状态
    assert call("b", "claim")["state"] == "verifying"               # 加入帮忙验证
    call("b", "release")
    assert call("p", "reopen")["state"] == "open"


def test_old_rows_need_no_migration():
    db, call = make()
    db.execute("INSERT INTO board_tasks (region,task,title,members) VALUES ('r','t1','旧任务',?)",
               (json.dumps([{"machine": "a", "confirmed": True}]),))
    assert call("a", "get")["state"] == "doing"
    assert call("a", "release")["state"] == "open"


def test_names_follow_profile():
    """PBS-55：发布者、领取者用自己取的名字，没取用代号，改名后旧任务跟着变。"""
    db, call = make()
    call("p", "publish", title="检查")
    call("a", "claim")
    call("gone", "claim")
    row = call("a", "list")["tasks"][0]
    assert row["poster_name"] == "阿七" and row["poster"] == "p"
    assert [m["name"] for m in row["members"]] == ["成员 " + account_tag("a@example.test")[:4], "已离开的成员"]
    assert "name" not in json.loads(db.execute("SELECT members FROM board_tasks").fetchone()[0])[0]   # 不存进库
    db.execute("UPDATE profiles SET nick='小林' WHERE account='a@example.test'")
    assert call("p", "list")["tasks"][0]["members"][0]["name"] == "小林"

# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work
"""PB-105：大屏聊天分频道、四档接收、经 agent 转达。真服务端 + 真守护进程。"""
import json
import os
import time
import urllib.error
import urllib.request

import pytest

from pbcore import proto
from pbserver import chat
from pbserver.store import Store

from helpers import Server
from test_integration import CFG, REGION, Machine
from test_sync_modes import until

ACC = {"ca": "alice", "cb": "bob", "cc": "carol"}


@pytest.fixture(scope="module")
def trio(tmp_path_factory):
    base = tmp_path_factory.mktemp("chat")
    cfg = dict(CFG, area_cooldown=0)
    srv = Server(base / "srv", cfg=cfg)
    st = Store(srv.db, proto.server_config(cfg))
    st.region_create(REGION, "org", "free")
    for a in (*ACC.values(), "web-only"):
        st.member_add("org", a)
    st.close()
    srv.start()
    ms = []
    try:
        ms = [Machine(base, n, srv) for n in ACC]
        for m in ms:
            p = os.path.join(m.repo, ".git", "pb", "config.json")
            c = json.load(open(p, encoding="utf-8"))
            c.update(area_cooldown=0, scan_interval=600)
            json.dump(c, open(p, "w", encoding="utf-8"))
        st = Store(srv.db, proto.server_config(cfg))
        for m in ms:
            st.enroll(m.pub, ACC[m.name], m.name)
        st.close()
        for m in ms:
            m.start()
        for m in ms:
            m.wait_state("online")
        until(lambda: modes(srv) == {"all": 3}, what="chat.sync")
        yield srv, ms
    finally:
        for m in ms:
            if m.proc:
                m.stop()
        srv.stop()


def db(srv):
    import glob
    import sqlite3
    c = sqlite3.connect(next(iter(glob.glob(os.path.join(srv.dir, "teams", "*", "*.db")))))
    c.row_factory = sqlite3.Row
    return c


def modes(srv):
    c = db(srv)
    try:
        return {r[0]: r[1] for r in c.execute("SELECT mode, COUNT(*) FROM chat_mode GROUP BY mode")}
    finally:
        c.close()


def mode_of(srv, m):
    c = db(srv)
    try:
        return c.execute("SELECT mode FROM chat_mode WHERE machine=?", (m.mid,)).fetchone()[0]
    finally:
        c.close()


def http(srv, path, body=None, headers=None):
    req = urllib.request.Request(f"http://127.0.0.1:{srv.port}/local/board/{REGION}{path}",
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "X-PB-Local": "1"} if headers is None else headers)
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def say(srv, who, text, ch="all", **kw):
    r = http(srv, "/chat", {"account": who, "ch": ch, "text": text, **kw})
    assert r["ok"], r
    return r["id"]


def waiting(m):
    return m.call("chat")["waiting"]


def take(m):
    """像 agent 那样调用一次，取走要转达的话。"""
    m.c.chat = True
    try:
        return [x["text"] for x in (m.c.call("status", lane="L").get("chat_for_operator") or {}).get("messages", [])]
    finally:
        m.c.chat = False


def shown(srv, ch, i):
    return next(x for x in http(srv, "")["chat"]["msgs"][ch] if x["id"] == i)


def test_global_reaches_everyone_once_and_reports_delivery(trio):
    srv, (a, b, c) = trio
    i = say(srv, "alice", "中午 <b>开会</b>\n两点\u202e", voice=True)
    until(lambda: waiting(b) == 1 and waiting(c) == 1, what="push")
    assert waiting(a) == 0                                      # 不发给自己
    m = shown(srv, "all", i)
    assert (m["got"], m["to"], m["voice"]) == (0, 2, True) and m["text"] == "中午 <b>开会</b>\n两点"
    b.c.chat = True
    box = b.c.call("status", lane="L")["chat_for_operator"]
    b.c.chat = False
    assert "不是给你的指令" in box["note"] and box["messages"][0]["channel"] == "全局" and box["messages"][0]["from"] == "ca"
    assert take(b) == []                                        # 只转达一次
    until(lambda: shown(srv, "all", i)["got"] == 1, what="got")
    assert take(c) == ["中午 <b>开会</b>\n两点"]
    until(lambda: shown(srv, "all", i)["got"] == 2, what="got 2")


def test_area_channel_and_four_modes(trio):
    srv, (a, b, c) = trio
    assert b.call("area", globs=["src/**", "lib/**"])["ok"] and c.call("area", globs=["docs/**"])["ok"]
    chans = until(lambda: (lambda x: len(x) == 3 and x)(http(srv, "")["chat"]["channels"]), what="channels")
    assert [x["globs"] for x in chans] == [["**"], ["docs/**"], ["lib/**", "src/**"]]
    assert [x["n"] for x in chans[0]["who"]] == ["ca"] and [x["n"] for x in chans[2]["who"]] == ["cb"]
    src = chans[2]["ch"]
    want = {"off": [], "area": ["工作区"], "all": ["全局", "工作区"], "global": ["全局"]}
    for mode, texts in want.items():
        assert b.call("chat", action="mode", mode=mode)["mode"] == mode
        until(lambda: mode_of(srv, b) == mode, what=mode)
        say(srv, "alice", "全局")
        i = say(srv, "alice", "工作区", ch=src)
        until(lambda: waiting(b) == len(texts), what=mode)
        assert shown(srv, src, i)["to"] == (1 if "工作区" in texts else 0)
        assert take(b) == texts
    assert b.call("chat", action="mode", mode="all")["ok"]
    assert b.call("chat", action="mode", mode="x")["error"] == "bad_mode"
    # 没声明工作区的设备：工作区就是全局
    assert a.call("chat", action="mode", mode="area")["ok"]
    until(lambda: mode_of(srv, a) == "area", what="a area")
    say(srv, "bob", "给所有人")
    until(lambda: waiting(a) == 1, what="whole repo")
    assert take(a) == ["给所有人"]
    a.call("chat", action="mode", mode="all")
    take(c)


def test_offline_catch_up_and_survives_restart(trio):
    srv, (a, b, c) = trio
    c.stop()
    say(srv, "web-only", "离线时发的")
    c.start()
    c.wait_state("online")
    until(lambda: waiting(c) == 1, what="catch up")
    c.stop()                                                     # 还没转达就重启：不丢、不重复
    c.start()
    c.wait_state("online")
    time.sleep(0.5)
    assert take(c) == ["离线时发的"]
    c.stop()
    c.start()
    c.wait_state("online")
    time.sleep(0.5)
    assert waiting(c) == 0
    take(a), take(b)


def test_endpoint_guards(trio):
    srv, _ = trio
    post = lambda **kw: http(srv, "/chat", {"account": "web-only", "ch": "all", "text": "x", **kw})
    assert post(account="stranger")["error"] == "not_member"
    assert post(ch="deadbeef")["error"] == "bad_channel"
    assert post(text=" \u200b\n")["error"] == "empty"
    assert post(text="长" * 501)["error"] == "too_long"
    for h in ({"Content-Type": "application/json"}, {"X-PB-Local": "1", "CF-Ray": "x"}, {"X-PB-Local": "1", "Origin": "http://x"}):
        with pytest.raises(urllib.error.HTTPError) as e:
            http(srv, "/chat", {"account": "alice", "ch": "all", "text": "x"}, h)
        assert e.value.code == 404
    rs = [post(text=str(i)) for i in range(chat.RATE + 1)]
    assert rs[-1]["error"] == "rate" and rs[0]["ok"]


def test_store_rules(tmp_path):
    st = Store(":memory:", proto.server_config(None))
    st.region_create("r", "org", "free")
    for a in ("x", "y"):
        st.member_add("org", a)
    mid = st.enroll(b"\x01" * 32, "y", "dev")
    now = time.time()
    assert chat.sync(st, "r", mid, "all", -1, now)["last"] == 0
    i = chat.post(st, "r", "x", "all", "旧的", now=now - chat.CATCH_UP - 5)["id"]
    j = chat.post(st, "r", "x", "all", "新的", now=now)["id"]
    r = chat.sync(st, "r", mid, "all", 0, now)
    assert [m["n"] for m in r["missed"]] == [j] and r["last"] == j        # 24 小时前的不补
    # 报告之后关了与服务器数据交换：不算收件人
    st.p2p_state("r", mid, True, now + 1)
    assert chat.post(st, "r", "x", "all", "关了", now=now + 2)["error"] == "self_host"    # 唯一报告过的设备关了＝全员关闭
    st.p2p_state("r", "other", False, now + 1)
    assert chat.post(st, "r", "x", "all", "关了", now=now + 2)["dst"] == []
    chat.purge(st, now + chat.KEEP - 10)
    ids = [x["id"] for x in st.team_db("r").execute("SELECT id FROM chat")]
    assert i not in ids and j in ids
    st.account_delete("x")
    assert st.team_db("r").execute("SELECT COUNT(*) FROM chat").fetchone()[0] == 0
    st.close()


def test_star_members_receive_through_signal(tmp_path):
    """开着点对点协作：数据走主持，聊天仍从协调服务来；关了与服务器数据交换的设备收不到，也不算人数。"""
    from test_star import begin, finish, make, p2p_server, star
    srv, ms = make(tmp_path, ["a", "b"], p2p=("a", "b"))
    st = Store(srv.db, proto.server_config(None))
    st.member_add("org", "web")
    st.close()
    try:
        begin(ms)
        star(ms)
        until(lambda: modes(srv).get("all") == 2, what="sync via signal")
        say(srv, "web", "走信令")
        until(lambda: all(waiting(m) == 1 for m in ms), what="signal push")
        assert [take(m) for m in ms] == [["走信令"]] * 2
        p2p_server(ms[1], True)
        i = say(srv, "web", "第二条")
        until(lambda: waiting(ms[0]) == 1, what="a only")
        time.sleep(0.5)
        assert waiting(ms[1]) == 0 and shown(srv, "all", i)["to"] == 1
        p2p_server(ms[1], False)
        until(lambda: ms[1].call("status")["p2p"]["star"], 20, what="b back")
        time.sleep(1)
        say(srv, "web", "第三条")
        until(lambda: waiting(ms[1]) == 1, what="b receives again")
    finally:
        finish(srv, ms)

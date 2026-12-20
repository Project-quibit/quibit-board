# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work
"""PB-106-11：操作员本人的话送到自己开了 own 的设备，hook 用 pb chat wait 取；PB-43-5 / PBS-46-1 板布局数据。"""
import json
import os
import subprocess
import sys
import time

from pbcore import proto
from pbserver import chat
from pbserver.store import Store

from helpers import Server
from test_integration import CFG, REGION, ROOT, Machine
from test_sync_modes import until
from test_chat import http, say


def test_own_store_rules():
    st = Store(":memory:", proto.server_config(None))
    st.region_create("r", "org", "free")
    for a in ("x", "y"):
        st.member_add("org", a)
    d1, d2 = st.enroll(b"\x01" * 32, "x", "desk"), st.enroll(b"\x02" * 32, "x", "laptop")
    d3 = st.enroll(b"\x03" * 32, "y", "other")
    now = time.time()
    for d in (d1, d2, d3):
        chat.sync(st, "r", d, "all", -1, now, own=(d == d2))
    r = chat.post(st, "r", "x", "all", "继续做登录页", now=now + 1)
    assert set(r["dst"]) == {d2, d3} and r["mine"] == [d2] and r["to"] == 1     # 没开 own 的 d1 不收；本人不算进人数
    r = chat.post(st, "r", "x", "all", "设备代发", now=now + 2, machine=d2)
    assert set(r["dst"]) == {d3} and r["mine"] == []                          # 发出这条的设备自己不收
    r = chat.post(st, "r", "y", "all", "队友说的", now=now + 3)
    assert set(r["dst"]) == {d1, d2} and r["mine"] == []                      # 队友的话照旧两台都收
    missed = chat.sync(st, "r", d2, "all", 0, now + 4, own=True)["missed"]
    assert [(m["text"], m.get("mine")) for m in missed] == [("继续做登录页", True), ("队友说的", None)]
    chat.sync(st, "r", d2, "off", 0, now + 5, own=True)
    assert d2 not in chat.post(st, "r", "x", "all", "关了接收", now=now + 6)["dst"]
    st.close()


def test_layout_rules():
    st = Store(":memory:", proto.server_config(None))
    st.region_create("r", "org", "free")
    st.member_add("org", "x")
    assert st.layout_set("r", "x", "subs:src", "refs")["ok"]
    assert st.layout_set("r", "stranger", "subs:src", "dir")["error"] == "not_member"
    assert st.layout_set("r", "x", "subs:src", "weird")["error"] == "bad_layout"
    assert st.layout_set("r", "x", "pos:src", "dir")["error"] == "bad_layout"
    assert st.board_snapshot("r", set())["layout"] == {"subs:src": "refs"}
    assert st.layout_set("r", "x", "subs:src", "auto")["ok"]
    assert st.board_snapshot("r", set())["layout"] == {}
    st.close()


def test_own_message_reaches_hook(tmp_path):
    cfg = dict(CFG, area_cooldown=0)
    srv = Server(tmp_path / "srv", cfg=cfg)
    st = Store(srv.db, proto.server_config(cfg))
    st.region_create(REGION, "org", "free")
    st.member_add("org", "alice")
    st.close()
    srv.start()
    ms = []
    try:
        ms = [Machine(tmp_path, n, srv) for n in ("oa", "ob")]
        st = Store(srv.db, proto.server_config(cfg))
        for m in ms:
            st.enroll(m.pub, "alice", m.name)
        st.close()
        for m in ms:
            m.start()
            m.wait_state("online")
        a, b = ms
        assert b.call("chat", action="own", mode="on")["own"] is True
        assert b.call("chat", action="own", mode="maybe")["error"] == "bad_mode"
        until(lambda: http(srv, "/layout", {"account": "alice", "key": "subs:x", "value": "dir"})["ok"], what="layout route")
        time.sleep(1)                                         # 等 chat.sync 把 own 报上去
        say(srv, "alice", "把登录页的超时改成 60 秒")
        until(lambda: b.call("chat")["own_waiting"] == 1, what="own push")
        assert a.call("chat")["waiting"] == 0                 # 没开 own 的设备不收自己的话
        env = dict(b.env)
        run = lambda *x: subprocess.run([sys.executable, "-m", "pb", "--repo", b.repo, "chat", "wait", *x], cwd=ROOT, env=env,
                                        stdout=subprocess.PIPE, timeout=60).stdout.decode("utf-8").strip()
        out = json.loads(run("--own", "--hook", "--timeout", "5"))
        assert out["decision"] == "block" and "把登录页的超时改成 60 秒" in out["reason"]
        assert b.call("chat")["waiting"] == 0                 # 交给 hook 就算转达过
        t0 = time.monotonic()
        assert run("--own", "--hook", "--timeout", "2") == "" and time.monotonic() - t0 >= 2   # 等不到：不输出，正常退出
    finally:
        for m in ms:
            if m.proc:
                m.stop()
        srv.stop()


def test_wait_without_daemon_is_silent(tmp_path):
    r = subprocess.run([sys.executable, "-m", "pb", "--repo", str(tmp_path), "chat", "wait", "--own", "--hook", "--timeout", "1"],
                       cwd=ROOT, env=dict(os.environ, PYTHONPATH=ROOT, PB_HOME=str(tmp_path / "h")), stdout=subprocess.PIPE, timeout=60)
    assert r.returncode == 0 and r.stdout.strip() == b""

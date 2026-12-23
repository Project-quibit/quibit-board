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
from pbserver.store import Store, account_tag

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
        from pbserver import member
        assert member.action(st, "alice", "nick", value="阿丽")["nick"] == "阿丽"      # PBS-55：a 取了名字，b、c 没取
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
    assert "不是给你的指令" in box["note"] and box["messages"][0]["channel"] == "全局" and box["messages"][0]["from"] == "阿丽"
    assert take(b) == []                                        # 只转达一次
    until(lambda: shown(srv, "all", i)["got"] == 1, what="got")
    assert take(c) == ["中午 <b>开会</b>\n两点"]
    until(lambda: shown(srv, "all", i)["got"] == 2, what="got 2")


def test_area_channel_and_four_modes(trio):
    srv, (a, b, c) = trio
    assert b.call("area", globs=["src/**", "lib/**"])["ok"] and c.call("area", globs=["docs/**"])["ok"]
    chans = until(lambda: (lambda x: len(x) == 3 and x)(http(srv, "")["chat"]["channels"]), what="channels")
    assert [x["globs"] for x in chans] == [["**"], ["docs/**"], ["lib/**", "src/**"]]
    assert [x["n"] for x in chans[0]["who"]] == ["阿丽"] and [x["n"] for x in chans[2]["who"]] == ["成员 " + account_tag("bob")[:4]]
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


# ---------- 文字清理与图片（PBS-44-8、PBS-44-9、PBS-44-11） ----------
def png(w=4, h=3, pad=0):
    import struct
    import zlib
    raw = b"".join(b"\x00" + b"\xff\x00\x00" * w for _ in range(h))
    ch = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    return (b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw))
            + (ch(b"tEXt", b"x\x00" + b"0" * pad) if pad else b"") + ch(b"IEND", b""))


def test_clean_keeps_emoji_and_drops_hiding_chars():
    flag = "\U0001F3F4\U000E0067\U000E0062\U000E0065\U000E006E\U000E0067\U000E007F"
    fam = "👨\u200d👩\u200d👧"
    assert chat.clean(f"{fam} {flag} ❤️ 🫨 \U0001FAE9 مي\u200cخواهم 葛\U000E0100") == f"{fam} {flag} ❤️ 🫨 \U0001FAE9 مي\u200cخواهم 葛\U000E0100"
    assert chat.clean("a\u202eb\u200bc\U000E0041\U000E0042d\x07e\tf") == "abcde f"     # 方向控制、零宽空格、标签藏字、控制字符
    assert chat.clean("a\U000E0101") == "a"                                             # 变体选择符只能跟在汉字后面
    assert chat.clean("\u200d\u3164\u2800 \ufe0f") == ""                                 # 只剩看不见的字符算空


def test_image_store_rules(tmp_path):
    from pbserver import image
    st = Store(str(tmp_path / "s.db"), proto.server_config(None))
    st.region_create("r", "org", "free")
    for a in ("x", "y"):
        st.member_add("org", a)
    assert image.put(st, "r", "stranger", png())["error"] == "not_member"
    assert image.put(st, "r", "x", b"not an image")["error"] == "bad_image"
    assert image.put(st, "r", "x", b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "b">]><svg/>')["error"] == "bad_image"
    svg = image.put(st, "r", "x", b'<?xml version="1.0"?>\n<!-- c --><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 30 20"/>')
    assert svg["ok"] and svg["mime"] == "image/svg+xml"
    big = image.put(st, "r", "x", png(pad=600_000), thumb=png(600, 2))
    assert big["error"] == "bad_image"                                                   # 预览图超过 512 像素
    a = image.put(st, "r", "x", png(pad=600_000), thumb=png(8, 6))
    assert a["ok"] and image.put(st, "r", "y", png(pad=600_000))["hash"] == a["hash"]     # 同一张只存一份
    st.p2p_state("r", "m1", False, 1)
    r = chat.post(st, "r", "x", "all", "", img=[a["hash"], svg["hash"]])
    assert r["ok"] and r["msg"]["text"] == "[图片 2 张，在大屏上看]"
    assert chat.post(st, "r", "x", "all", "看图", img=["0" * 32])["error"] == "bad_image"
    shown = chat.snapshot(st, "r", lambda a: a)["msgs"]["all"][0]["img"]
    assert [(x["k"], x["w"], x["ht"], x["p"]) for x in shown] == [("image/png", 4, 3, True), ("image/svg+xml", 30, 20, False)]
    assert image.path(st, "r", a["hash"], thumb=True)[0] == "image/png"
    orphan = image.put(st, "r", "x", png(5, 5))["hash"]
    now = time.time()
    chat.purge(st, now + image.ORPHAN + 5)                    # 没发出去的过一天删，发出去的留着
    assert image.path(st, "r", orphan) is None and image.path(st, "r", a["hash"])
    chat.purge(st, now + chat.KEEP + image.ORPHAN + 5)        # 消息过期后图也删
    assert image.path(st, "r", a["hash"]) is None
    st.close()


def test_device_sends_text_and_images(trio, tmp_path):
    srv, (a, b, c) = trio
    small, big = tmp_path / "s.png", tmp_path / "b.png"
    small.write_bytes(png())
    big.write_bytes(png(pad=700_000))
    time.sleep(0.5)
    for m in (a, b, c):                                         # 前面的测试留下的先取走
        take(m)
    r = a.call("chat", action="send", text="看这两张 🎉", images=[str(small), str(big)], to="all")
    assert r["ok"] and r["to"] == 2, r
    until(lambda: waiting(b) == 1, what="device post")
    assert take(b) == ["看这两张 🎉\n[图片 2 张，在大屏上看]"]
    take(c)
    m = http(srv, "")["chat"]["msgs"]["all"][-1]
    assert m["n"] == "阿丽" and [x["b"] for x in m["img"]] == [len(png()), len(png(pad=700_000))]
    assert m["img"][1]["p"]                                     # 大图带了预览图（本机装了 Pillow）
    req = urllib.request.Request(f"http://127.0.0.1:{srv.port}/local/board/{REGION}/image/{m['img'][1]['h']}", headers={"X-PB-Local": "1"})
    with urllib.request.urlopen(req, timeout=5) as resp:
        assert resp.read() == big.read_bytes()
    assert a.call("chat", action="send", text="x", to="nowhere/**")["error"] == "bad_channel"
    assert a.call("chat", action="send", images=[str(tmp_path / "none.png")])["error"] == "no_file"
    (tmp_path / "t.txt").write_text("hi")
    assert a.call("chat", action="send", images=[str(tmp_path / "t.txt")])["error"] == "bad_image"


def test_imgfit_shrinks_over_limit(tmp_path):
    pytest.importorskip("PIL")
    from PIL import Image
    from pb import imgfit
    src, gif = tmp_path / "a.png", tmp_path / "a.gif"
    Image.effect_noise((900, 700), 80).convert("RGB").save(src)
    r = imgfit.fit(str(src), str(tmp_path / "a.webp"), 200_000)
    assert r["ok"] and r["bytes"] <= 200_000 and os.path.getsize(tmp_path / "a.webp") == r["bytes"]
    fr = [Image.effect_noise((300, 200), 60 + i).convert("RGB") for i in range(12)]
    fr[0].save(gif, save_all=True, append_images=fr[1:], duration=80, loop=0)
    r = imgfit.fit(str(gif), str(tmp_path / "g.webp"), os.path.getsize(gif) // 3)
    with Image.open(tmp_path / "g.webp") as w:
        assert r["ok"] and w.is_animated and r["frames"] == w.n_frames >= 2
    assert imgfit.thumb(str(src), str(tmp_path / "t.webp"))["ok"] and os.path.getsize(tmp_path / "t.webp") <= imgfit.THUMB_MAX


MP4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2" + b"v" * 700_000


def test_task_file_rules(tmp_path):
    """PBS-56：视频只给任务用；没验证完的任务留着附件，验证满 7 天删；注销账号时去掉。"""
    from pbserver import image
    st = Store(str(tmp_path / "s.db"), proto.server_config(None))
    st.region_create("r", "org", "free")
    for a in ("x", "y"):
        st.member_add("org", a)
    assert image.video(b"\x1a\x45\xdf\xa3" + b"\0" * 20 + b"webm")[0] == "video/webm"
    assert image.video(b"\0\0\0\x14ftypqt  ")[0] == "video/quicktime"
    assert image.video(b"\x1a\x45\xdf\xa3matroska") is None and image.video(b"\0\0\0\x14ftypheic") is None
    assert image.put(st, "r", "x", MP4)["error"] == "bad_image"                          # 聊天不收视频
    v = image.put(st, "r", "x", MP4, task=True)
    g = image.put(st, "r", "y", b"GIF89a\x05\x00\x04\x00" + b"\0" * 40, task=True)
    assert v["mime"] == "video/mp4" and g["mime"] == "image/gif"
    assert chat.post(st, "r", "x", "all", "", img=[v["hash"]])["error"] == "bad_image"
    pub = lambda task, img: st.collab("r", "m1", {"t": "task.update", "action": "publish", "task": task, "title": "看图", "img": img})
    for bad in (["0" * 32], [v["hash"]] * 5, "x", [1]):
        assert pub("T0", bad)["error"] == "bad_file"
    assert st.collab("r", "m1", {"t": "task.update", "action": "get", "task": "T0"})["error"] == "unknown_task"
    assert pub("T1", [v["hash"], g["hash"]])["files"] == 2
    assert "files" not in pub("T2", None)
    got = st.collab("r", "m1", {"t": "task.update", "action": "claim", "task": "T1"})
    assert [x["k"] for x in got["files"]] == ["video/mp4", "image/gif"] and "2 个附件" in got["agent_message"]
    assert "附件" not in st.collab("r", "m1", {"t": "task.update", "action": "claim", "task": "T2"})["agent_message"]
    f = lambda task, h, off=0: image.task_file(st, "r", {"task": task, "h": h, "off": off})
    assert f("T1", v["hash"])["size"] == len(MP4) and len(f("T1", v["hash"])["data"]) == image.CHUNK
    for bad in (("T2", v["hash"]), ("T1", "../x"), ("T1", None), (None, v["hash"]), ("T1", v["hash"], -1), ("T1", v["hash"], "0")):
        assert f(*bad)["error"] == "no_file"
    now = time.time()
    chat.purge(st, now + 90 * 86400)                          # 没充分验证：多久都留
    assert image.path(st, "r", v["hash"])
    for a in ("done", "verified"):
        assert st.collab("r", "m1", {"t": "task.update", "action": a, "task": "T1", "note": "试过"})["ok"]
    chat.purge(st, now + image.TASK_KEEP - 60)
    assert image.path(st, "r", v["hash"])
    chat.forget(st, "y")                                       # 只去掉这个人传的
    assert image.path(st, "r", g["hash"]) is None
    assert [x["h"] for x in st.collab("r", "m1", {"t": "task.update", "action": "get", "task": "T1"})["files"]] == [v["hash"]]
    chat.purge(st, now + image.TASK_KEEP + 60)
    assert image.path(st, "r", v["hash"]) is None
    assert st.collab("r", "m1", {"t": "task.update", "action": "list"})["tasks"][-1]["files"] == []
    st.close()


def test_task_publish_with_files(trio, tmp_path):
    """PBC-21：发布带附件，另一台取回；有一个传不成就不发布。"""
    srv, (a, b, _) = trio
    mp4, pic, txt = tmp_path / "机密文件名.mp4", tmp_path / "p.png", tmp_path / "t.txt"
    mp4.write_bytes(MP4), pic.write_bytes(png()), txt.write_text("hi")
    bad = a.call("task", action="publish", task="F0", title="x", files=[str(pic), str(txt)])
    assert bad["error"] == "bad_image" and a.call("task", action="get", task="F0")["error"] == "unknown_task"
    r = a.call("task", action="publish", task="F1", title="照着视频改", desc="见附件", files=[str(mp4), str(pic)])
    assert r["ok"] and r["files"] == 2, r
    assert a.call("task", action="publish", task="F1", title="重复", files=[str(pic)])["error"] == "task_exists"
    got = b.call("task", action="files", task="F1")
    assert [x["type"] for x in got["files"]] == ["video/mp4", "image/png"]
    assert [open(x["path"], "rb").read() for x in got["files"]] == [MP4, png()]
    assert ".git" in got["files"][0]["path"] and b.call("task", action="files", task="F1") == got
    snap = json.dumps(http(srv, ""), ensure_ascii=False)
    assert "机密文件名" not in snap and next(t for t in http(srv, "")["tasks"] if t["id"] == "F1")["files"][0]["k"] == "video/mp4"
    h = next(t for t in http(srv, "")["tasks"] if t["id"] == "F1")["files"][0]["h"]
    req = urllib.request.Request(f"http://127.0.0.1:{srv.port}/local/board/{REGION}/image/{h}", headers={"X-PB-Local": "1", "Range": "bytes=4-7"})
    with urllib.request.urlopen(req, timeout=5) as resp:
        assert resp.status == 206 and resp.read() == b"ftyp"


def test_web_task_and_rest(trio):
    """PBS-57：网页新建任务、去休息。"""
    srv, (a, b, _) = trio
    st = Store(srv.db, proto.server_config(None))
    st.member_add("org", "web")
    r = http(srv, "/task", {"account": "web", "title": "手动建的", "desc": "在大屏上打字", "range": ["ui/**"], "poster": "x", "task": "自报编号"})
    assert r["ok"] and r["task"].startswith("pb-") and len(r["task"]) == 9, r
    snap = http(srv, "")
    t = next(x for x in snap["tasks"] if x["id"] == r["task"])
    assert t["poster"] == "web:" + account_tag("web") and t["poster_name"] == "成员 " + account_tag("web")[:4]
    assert t["range"] == ["ui/**"] and "poster_acct" not in json.dumps(snap)
    assert http(srv, "/task", {"account": "stranger", "title": "x"})["error"] == "not_member"
    assert http(srv, "/task", {"account": "web", "title": "  "})["error"] == "title_required"
    assert http(srv, "/task", {"account": "web", "title": "x", "range": ["a"] * 33})["error"] == "invalid_range"
    assert http(srv, "/task", {"account": "web", "title": "x", "img": ["0" * 32]})["error"] == "bad_file"
    with pytest.raises(urllib.error.HTTPError):
        http(srv, "/task", {"account": "web", "title": "x"}, headers={})
    # 发布者本人的设备能改范围，别人的不行
    acct = lambda m: st.db.execute("SELECT account_id FROM devices WHERE machine_id=?", (m.call("status")["machine"],)).fetchone()[0]
    mine = http(srv, "/task", {"account": acct(a), "title": "甲在网页上建的"})["task"]
    other = b if acct(b) != acct(a) else None
    assert a.call("task", action="range", task=mine, range=["x/**"])["ok"]
    if other:
        assert other.call("task", action="range", task=mine, range=["y/**"])["error"] == "not_participant"
    # 去休息
    tag = account_tag("web")
    assert http(srv, "/rest", {"account": "web", "on": True})["ok"] and http(srv, "")["rest"] == [tag]
    assert http(srv, "/rest", {"account": "stranger", "on": True})["error"] == "not_member"
    st.rest_set(REGION, "web", True, time.time() - st.REST_MAX - 5)
    assert st.board_snapshot(REGION, set())["rest"] == []                       # 12 小时后自动结束
    http(srv, "/rest", {"account": "web", "on": True})
    assert http(srv, "/rest", {"account": "web", "on": False})["ok"] and http(srv, "")["rest"] == []
    st.rest_set(REGION, "web", True)
    chat.forget(st, "web")                                                      # 注销账号
    snap = st.board_snapshot(REGION, set())
    assert snap["rest"] == [] and next(x for x in snap["tasks"] if x["id"] == r["task"])["poster_name"] == "已注销成员"
    st.close()

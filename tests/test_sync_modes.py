# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work
"""PB-102：三种同步方式、工作区节奏、最多 4 个工作区重叠。两台以上真守护进程 + 真服务端。"""
import os
import stat
import subprocess
import time

import pytest

from pbcore import proto
from pbcore.objects import machine_id_from_pub
from pbserver.store import Store

from helpers import Server
from test_integration import CFG, REGION, Machine


def until(fn, timeout=15, what=""):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.05)
    raise AssertionError(f"timeout {what}")


def read(m, path):
    try:
        with open(os.path.join(m.repo, *path.split("/")), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def edit(m, path, text, intent="改"):
    assert m.call("declare", lane="L", intent=intent, files=[path])["ok"]
    m.write(path, text)
    assert m.call("commit", lane="L", intent=intent, files=[path])["ok"]


@pytest.fixture(scope="module")
def pair(tmp_path_factory):
    base = tmp_path_factory.mktemp("modes")
    cfg = dict(CFG, area_cooldown=0)
    srv = Server(base / "srv", cfg=cfg)
    st = Store(srv.db, proto.server_config(cfg))
    st.region_create(REGION, "org", "free")
    st.member_add("org", "acc")
    st.close()
    srv.start()
    ms = []
    try:
        ms = [Machine(base, n, srv) for n in ("sa", "sb")]
        for m in ms:
            p = os.path.join(m.repo, ".git", "pb", "config.json")
            import json
            c = json.load(open(p, encoding="utf-8"))
            c.update(area_cooldown=0, sync_outside=3, scan_interval=600)
            json.dump(c, open(p, "w", encoding="utf-8"))
        st = Store(srv.db, proto.server_config(cfg))
        for m in ms:
            st.enroll(m.pub, "acc", m.name)
        st.close()
        for m in ms:
            m.start()
        for m in ms:
            m.wait_state("online")
        yield srv, ms
    finally:
        for m in ms:
            if m.proc:
                m.stop()
        srv.stop()


def mode(m, name):
    r = m.call("sync", action="mode", mode=name, confirmed=True)
    assert r["ok"] and r["mode"] == name


def test_force_needs_operator_and_writes_at_once(pair):
    _, (a, b) = pair
    r = b.call("sync", action="mode", mode="force")
    assert r["error"] == "need_confirm" and "不经审查" in r["change"]
    assert b.call("sync", action="status")["mode"] == "review"
    mode(b, "force")
    mode(a, "force")
    t = time.time()
    edit(a, "src/f.txt", "1\n2\n3\n")
    until(lambda: read(b, "src/f.txt") == "1\n2\n3\n", 5, "force")
    assert time.time() - t < 5


def clash(a, b, path, base, ta, tb):
    """a、b 各自改同一行，都已上报。返回 (要合并的一方, 另一方)。"""
    edit(a, path, base)
    until(lambda: read(b, path) == base, what="seed")
    assert a.call("declare", lane="L", files=[path])["ok"] and b.call("declare", lane="L", files=[path])["ok"]
    a.write(path, ta)
    b.write(path, tb)
    a.call("commit", lane="L", intent="a 改", files=[path])
    b.call("commit", lane="L", intent="b 改", files=[path])
    return until(lambda: next(((x, y) for x, y in ((a, b), (b, a)) if x.call("sync", action="status")["merge"]), None), what="clash")


def test_same_line_merged_by_agent(pair):
    """PB-102-9：撞行不覆盖，日志里较旧的一方合并，结果自动到另一方。"""
    _, (a, b) = pair
    p = "src/clash.txt"
    lose, win = clash(a, b, p, "base\n1\n2\n3\n4\n5\nend\n", "from a\n1\n2\n3\n4\n5\nend\n", "from b\n1\n2\n3\n4\n5\nend\n")
    mine, theirs = read(lose, p), read(win, p)
    time.sleep(1)
    assert read(lose, p) == mine != theirs and not win.call("sync", action="status")["merge"]          # 只有一方要合并，谁都没被覆盖
    it = lose.call("sync", action="status")["merge"][0]
    assert it["path"] == p and any(n["kind"] == "merge" for n in lose.call("status")["notices"])
    assert lose.call("declare", lane="Z", files=[p])["merge_first"]["files"] == [p]
    lose.call("release", lane="Z")
    assert lose.call("sync", action="merged", ids=[it["id"]])["error"] == "merge_first"
    # 对方又改了别处：一起并进来
    edit(win, p, theirs.replace("end", "END"))
    until(lambda: lose.call("sync", action="now")["ok"] and lose.call("sync", action="merge", ids=[it["id"]])["conflicts"] == 1)
    until(lambda: "END" in open(lose.call("sync", action="merge", ids=[it["id"]])["draft"], encoding="utf-8").read())
    d = lose.call("sync", action="merge", ids=[it["id"]])
    text = open(d["draft"], encoding="utf-8").read()
    assert ".git" in d["draft"] and "from a" in text and "from b" in text and "base" in text and d["intent"]
    assert lose.call("sync", action="merged", ids=[it["id"]])["error"] == "unmerged"
    with open(d["draft"], "w", encoding="utf-8", newline="\n") as f:
        f.write("from a and b\n1\n2\n3\n4\n5\nEND\n")
    assert "a and b" in open(lose.call("sync", action="merge", ids=[it["id"]])["draft"], encoding="utf-8").read()   # 再取不冲掉已改的
    r = lose.call("sync", action="merged", ids=[it["id"]], note="两边都留")
    assert r["ok"] and r["step"] and not r["merge"], r
    until(lambda: read(win, p) == read(lose, p) == "from a and b\n1\n2\n3\n4\n5\nEND\n", what="converge")
    got = subprocess.run(["git", "-C", lose.repo, "show", r["backup"]], capture_output=True, check=True).stdout
    assert got.decode().splitlines()[0] == mine.splitlines()[0]
    time.sleep(1)
    assert not any(m.call("sync", action="status")["merge"] for m in (a, b)) and read(win, p) == read(lose, p)


def test_merge_choices_and_changes(pair):
    """take=theirs / mine；没上报的本机改动也不被覆盖；合并期间又上报就换对方合并。"""
    _, (a, b) = pair
    for take in ("theirs", "mine"):
        p = f"src/take-{take}.txt"
        lose, win = clash(a, b, p, "x\n", "A\n", "B\n")
        i = lose.call("sync", action="status")["merge"][0]["id"]
        want = read(win if take == "theirs" else lose, p)
        assert lose.call("sync", action="merge", ids=[i])["ok"]
        r = lose.call("sync", action="merged", ids=[i], take=take)
        assert r["ok"] and ("step" in r) == (take == "mine"), r
        until(lambda: read(a, p) == read(b, p) == want, what=take)
    p = "src/dirty.txt"                                              # 本机改了但没上报
    edit(a, p, "x\ny\n")
    until(lambda: read(b, p) == "x\ny\n")
    b.write(p, "local\ny\n")
    edit(a, p, "remote\ny\n")
    i = until(lambda: b.call("sync", action="status")["merge"], what="dirty")[0]["id"]
    assert read(b, p) == "local\ny\n" and b.call("sync", action="merge", ids=[i])["conflicts"] == 1
    b.write(p, "local2\ny\n")
    assert b.call("sync", action="merged", ids=[i], take="mine")["error"] == "local_changed"
    edit(b, p, "local2\ny\n")                                       # 直接上报：b 变成较新的一方，改由 a 合并
    j = until(lambda: not b.call("sync", action="status")["merge"] and a.call("sync", action="status")["merge"], what="swap")[0]["id"]
    assert a.call("sync", action="merge", ids=[j])["ok"] and a.call("sync", action="merged", ids=[j], take="theirs")["ok"]
    until(lambda: read(a, p) == read(b, p) == "local2\ny\n")
    p = "src/gone.txt"                                               # 一边删除：没有合并稿
    edit(a, p, "x\n")
    until(lambda: read(b, p) == "x\n")
    b.write(p, "keep\n")
    assert a.call("declare", lane="L", files=[p])["ok"]
    os.unlink(os.path.join(a.repo, *p.split("/")))
    assert a.call("commit", lane="L", intent="删", files=[p])["ok"]
    i = until(lambda: b.call("sync", action="status")["merge"], what="delete")[0]["id"]
    assert b.call("sync", action="merge", ids=[i])["draft"] is None and read(b, p) == "keep\n"
    assert b.call("sync", action="merged", ids=[i], take="mine")["ok"]
    until(lambda: read(a, p) == "keep\n", what="restored")


def test_busy_files_wait_then_catch_up(pair):
    _, (a, b) = pair
    edit(a, "src/busy.txt", "v1\n")
    until(lambda: read(b, "src/busy.txt") == "v1\n")
    p = os.path.join(b.repo, "src", "busy.txt")
    assert b.call("declare", lane="L2", files=["src/busy.txt"])["ok"]     # 本机 agent 正在改
    edit(a, "src/busy.txt", "v2\n")
    until(lambda: any(w["path"] == "src/busy.txt" for w in b.call("sync", action="status")["waiting"]), what="declared")
    assert read(b, "src/busy.txt") == "v1\n"
    b.call("release", lane="L2")
    until(lambda: read(b, "src/busy.txt") == "v2\n", what="released")
    os.chmod(p, stat.S_IREAD)                                            # 只读
    edit(a, "src/busy.txt", "v3\n")
    until(lambda: b.call("sync", action="status")["waiting"], what="readonly")
    assert read(b, "src/busy.txt") == "v2\n"
    os.chmod(p, stat.S_IREAD | stat.S_IWRITE)
    until(lambda: read(b, "src/busy.txt") == "v3\n", what="writable")


def test_outside_area_waits_for_the_minute(pair):
    _, (a, b) = pair
    assert b.call("area", globs=["src/**"])["ok"]
    time.sleep(0.3)
    edit(a, "far/x.txt", "outside\n")
    edit(a, "src/near.txt", "inside\n")
    until(lambda: read(b, "src/near.txt") == "inside\n", 3, "inside at once")
    until(lambda: b.call("sync", action="status")["held"] == 1 or read(b, "far/x.txt"), 2)
    until(lambda: read(b, "far/x.txt") == "outside\n", 8, "outside by interval")
    # 区域变化完毕：攒着的立刻到期
    edit(a, "far/y.txt", "y\n")
    until(lambda: b.call("sync", action="status")["held"] or read(b, "far/y.txt"), 3)
    assert b.call("area", globs=["**"])["ok"]
    until(lambda: read(b, "far/y.txt") == "y\n", 2, "area change")


def test_review_list_apply_reject(pair):
    _, (a, b) = pair
    mode(b, "review")
    edit(a, "src/ok.txt", "fine\n", "加文件")
    edit(a, "tools/run.sh", "echo hi\n", "加脚本")
    until(lambda: b.call("sync", action="status")["review"] == 2, what="review")
    assert read(b, "src/ok.txt") is None
    assert b.call("sync", action="apply", ids=["1:0"])["error"] == "not_listed"
    items = {i["path"]: i for i in b.call("sync", action="list")["items"]}
    assert "+fine" in items["src/ok.txt"]["diff"] and items["src/ok.txt"]["intent"] == ["加文件"]
    assert "受保护" in items["tools/run.sh"]["flags"][0]
    r = b.call("sync", action="apply", ids=[items["src/ok.txt"]["id"]])
    assert r["ok"] and r["changes"][0]["status"] == "applied" and read(b, "src/ok.txt") == "fine\n"
    r = b.call("sync", action="reject", ids=[items["tools/run.sh"]["id"]], note="来历不明")
    assert r["rejected"][0]["path"] == "tools/run.sh" and r["review"] == 0
    time.sleep(0.5)
    assert read(b, "tools/run.sh") is None
    # 同一个文件要按先后决定
    edit(a, "src/ok.txt", "fine\n2\n")
    assert a.call("sync_wait", timeout=10)["ok"]        # 等第一步发完，免得两步合成一批
    edit(a, "src/ok.txt", "fine\n2\n3\n")
    until(lambda: b.call("sync", action="status")["review"] == 2)
    ids = [i["id"] for i in b.call("sync", action="list")["items"]]
    assert b.call("sync", action="apply", ids=ids[1:])["error"] == "need_earlier"
    assert b.call("declare", lane="Q", files=["src/ok.txt"])["review_first"]["files"] == ["src/ok.txt"]
    b.call("release", lane="Q")
    assert b.call("sync", action="apply", ids="all")["ok"]
    until(lambda: read(b, "src/ok.txt") == "fine\n2\n3\n")


def test_manual_moves_only_on_request(pair):
    _, (a, b) = pair
    mode(b, "manual")
    edit(a, "src/m.txt", "from a\n")
    edit(b, "src/n.txt", "from b\n")
    time.sleep(1.5)
    assert read(b, "src/m.txt") is None and read(a, "src/n.txt") is None
    r = b.call("sync", action="now")
    assert r["ok"] and read(b, "src/m.txt") == "from a\n"
    until(lambda: read(a, "src/n.txt") == "from b\n", what="upload on request")
    mode(b, "force")


def test_at_most_four_areas_overlap(tmp_path):
    from pbcore import objects as O
    cfg = proto.server_config(CFG)
    st = Store(str(tmp_path / "b.db"), cfg)
    st.region_create("r", "org", "free")
    st.member_add("org", "acc")
    ids = [st.enroll(O.pub_bytes(O.Ed25519PrivateKey.generate()), "acc", f"D{i}") for i in range(6)]
    on = set(ids)
    for i in ids[:4]:
        assert st.area_set("r", i, ["src/net/**"], 0, 0, on)["ok"]
    r = st.area_set("r", ids[4], ["src/**"], 0, 0, on)
    assert r["error"] == "area_full" and r["limit"] == 4 and sorted(ids[:4]) == r["machines"]
    assert st.area_set("r", ids[4], ["docs/**"], 0, 0, on)["ok"]                 # 不重叠
    assert st.area_set("r", ids[5], ["**"], 0, 0, on)["ok"]                      # 没声明（整个仓库）不计入
    assert st.area_set("r", ids[4], ["src/**"], 0, 0, on - {ids[0]})["ok"]        # 有一台离线就有空位
    st.close()


def test_merge_follower_review_and_crlf(tmp_path):
    """PB-102-9：只跟着同步的第三台不参与合并；审查方式先审后合；CRLF 文件经命令行合并后仍是 CRLF。"""
    import json
    import sys
    cfg = dict(CFG, area_cooldown=0)
    srv = Server(tmp_path / "srv", cfg=cfg)
    st = Store(srv.db, proto.server_config(cfg))
    st.region_create(REGION, "org", "free")
    st.member_add("org", "acc")
    st.close()
    srv.start()
    ms = []
    try:
        ms = [Machine(tmp_path, n, srv) for n in ("ma", "mb", "mc")]
        st = Store(srv.db, proto.server_config(cfg))
        for m in ms:
            p = os.path.join(m.repo, ".git", "pb", "config.json")
            c = json.load(open(p, encoding="utf-8"))
            c.update(area_cooldown=0, sync_outside=3, scan_interval=600)
            json.dump(c, open(p, "w", encoding="utf-8"))
            st.enroll(m.pub, "acc", m.name)
        st.close()
        for m in ms:
            m.start()
        for m in ms:
            m.wait_state("online")
            mode(m, "force")
        a, b, c = ms
        p = "src/three.txt"
        lose, win = clash(a, b, p, "base\nz\n", "from a\nz\n", "from b\nz\n")
        until(lambda: read(c, p) == read(win, p), what="follower takes newer")
        assert not c.call("sync", action="status")["merge"]
        i = lose.call("sync", action="status")["merge"][0]["id"]
        with open(lose.call("sync", action="merge", ids=[i])["draft"], "w", encoding="utf-8", newline="\n") as f:
            f.write("both\nz\n")
        assert lose.call("sync", action="merged", ids=[i])["ok"]
        until(lambda: read(a, p) == read(b, p) == read(c, p) == "both\nz\n", what="three converge")

        # 审查方式：先列出，应用时撞行不写入，转成等合并；本机文件是 CRLF
        p = "src/crlf.txt"
        edit(a, p, "x\ny\n")
        until(lambda: read(b, p) == "x\ny\n")
        mode(b, "review")
        full = os.path.join(b.repo, *p.split("/"))
        with open(full, "wb") as f:
            f.write(b"mine\r\ny\r\n")
        edit(a, p, "yours\ny\n")
        until(lambda: b.call("sync", action="status")["review"] == 1)
        it = b.call("sync", action="list")["items"][0]
        assert "改到同一行" in it["flags"][0]
        r = b.call("sync", action="apply", ids=[it["id"]])
        assert r["changes"][0]["status"] == "need_merge" and [x["id"] for x in r["merge"]] == [it["id"]]
        assert open(full, "rb").read() == b"mine\r\ny\r\n"
        root = os.path.join(os.path.dirname(__file__), "..")
        pb = lambda *x: subprocess.run([sys.executable, "-m", "pb", "--repo", b.repo, "sync", *x], cwd=root, capture_output=True,
                                       env=dict(os.environ, PYTHONUTF8="1")).stdout.decode("utf-8")
        out = pb("merge", it["id"])
        draft = out.split("合并稿：")[1].split("（1 处")[0]
        with open(draft, "wb") as f:
            f.write(b"mine yours\r\ny\r\n")                        # 编辑器存成 CRLF 也行
        assert "已合并并上报" in pb("merged", it["id"], "--note", "合")
        assert open(full, "rb").read() == b"mine yours\r\ny\r\n"
        until(lambda: (read(a, p) or "").splitlines() == ["mine yours", "y"], what="crlf converge")
    finally:
        for m in ms:
            if m.proc:
                m.stop()
        srv.stop()

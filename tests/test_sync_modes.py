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


def test_same_line_newest_wins_everywhere_with_backup(pair):
    _, (a, b) = pair
    edit(a, "src/clash.txt", "base\nkeep\n")
    until(lambda: read(b, "src/clash.txt") == "base\nkeep\n", what="seed")
    # 两边同时改同一行：日志里较新的一份为准，两台内容一致
    assert a.call("declare", lane="L", files=["src/clash.txt"])["ok"]
    assert b.call("declare", lane="L", files=["src/clash.txt"])["ok"]
    a.write("src/clash.txt", "from a\nkeep\n")
    b.write("src/clash.txt", "from b\nkeep\n")
    a.call("commit", lane="L", intent="a 改", files=["src/clash.txt"])
    b.call("commit", lane="L", intent="b 改", files=["src/clash.txt"])
    until(lambda: read(a, "src/clash.txt") == read(b, "src/clash.txt") and read(a, "src/clash.txt") in
          ("from a\nkeep\n", "from b\nkeep\n"), what="converge")
    lose = a if read(a, "src/clash.txt").startswith("from b") else b
    n = until(lambda: next((n for n in lose.call("status")["notices"] if n["kind"] == "overwritten"), None), what="notice")
    got = subprocess.run(["git", "-C", lose.repo, "show", n["backup"] + ":src/clash.txt"], capture_output=True, check=True).stdout
    assert got.decode().splitlines()[0] == ("from a" if lose is a else "from b")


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

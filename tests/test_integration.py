# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""多机模拟集成测试（PBA-7）：临时目录起服务端，3 台机器、每台 3 个 agent 并发上报。"""

import json
import os
import re
import subprocess
import sys
import threading
import time

import pytest

from pbcore import objects as O, proto
from pbserver.store import Store
from pb.ipc import Client, spawn_daemon

from helpers import ROOT, Server, TEST_CFG, enable_features
from test_gitlayer import mkrepo, sh, user_state

REGION = "team-a"
CFG = json.loads(json.dumps(TEST_CFG))
CFG["tiers"]["free"].update(window=0.05, bundle_rate=4, bundle_cap=3)  # 故意调紧：验证攒大批不丢步
CFG["area_cooldown"] = 1.5
LOCAL = {"offline_flush": 0.3, "scan_interval": 1.0, "backoff_min": 0.2, "backoff_max": 0.8,
         "ping_interval": 2.0, "area_cooldown": 1.5}


class Machine:
    def __init__(self, base, name, srv):
        self.name = name
        self.repo = str(mkrepo(base / name / "repo"))
        self.home = str(base / name / "home")
        self.env = dict(os.environ, PB_HOME=self.home, PYTHONPATH=ROOT)
        out = subprocess.run([sys.executable, "-m", "pb", "--repo", self.repo, "--json", "init", "--server",
                              srv.url, "--region", REGION, "--name", name], cwd=ROOT, env=self.env,
                             check=True, stdout=subprocess.PIPE).stdout
        info = json.loads(out)
        self.mid, self.pub = info["machine"], bytes.fromhex(info["pubkey"])
        cfgp = os.path.join(self.repo, ".git", "pb", "config.json")
        cfg = json.load(open(cfgp, encoding="utf-8"))
        cfg.update(LOCAL)
        json.dump(cfg, open(cfgp, "w", encoding="utf-8"))
        enable_features(os.path.dirname(cfgp))
        self.before = user_state(self.repo)
        self.proc = None

    def start(self):
        self.proc = spawn_daemon(self.repo, env=self.env, log_path=os.path.join(self.home, "daemon.log"))
        self.c = self.client()

    def client(self):
        c = Client(self.repo, autostart=False, timeout=60)
        deadline = time.time() + 15
        while True:
            try:
                return c.connect()
            except Exception:
                if time.time() > deadline:
                    raise
                time.sleep(0.05)

    def call(self, op, **kw):
        return self.c.call(op, **kw)

    def wait_state(self, state, timeout=15):
        end = time.time() + timeout
        while time.time() < end:
            if self.call("status")["state"] == state:
                return
            time.sleep(0.05)
        raise AssertionError(f"{self.name} not {state}")

    def write(self, path, text):
        full = os.path.join(self.repo, *path.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(text)

    def stop(self):
        try:
            self.call("shutdown")
            self.proc.wait(10)
        except Exception:
            self.proc.kill()


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    base = tmp_path_factory.mktemp("world")
    srv = Server(base / "srv", cfg=CFG)
    st = Store(srv.db, proto.server_config(CFG))
    st.region_create(REGION, "org", "free")
    st.member_add("org", "acc")
    st.close()
    srv.start()
    ms = []
    try:
        ms = [Machine(base, n, srv) for n in ("ma", "mb", "mc")]
        st = Store(srv.db, proto.server_config(CFG))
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


def server_rows(srv):
    st = Store(srv.db, proto.server_config(CFG))
    try:
        return st.rows_since(REGION, 0, 100000)
    finally:
        st.close()


def all_steps(rows):
    out = []
    for r in rows:
        for s in r["steps"]:
            out.append((r["machine"], O.cbor.loads(bytes(s))))
    return out


def sync_all(ms, srv):
    for m in ms:
        r = m.call("sync_wait", timeout=30)
        assert r["ok"], (m.name, r)
    head = len(server_rows(srv))
    for m in ms:
        r = m.call("sync_wait", timeout=30, seq=head)
        assert r["ok"], (m.name, r)
    return head


def test_concurrent_agents_total_order_and_fanout(world):
    srv, ms = world
    N = 4
    errors = []

    def agent(m, lane):
        try:
            c = m.client()
            for i in range(N):
                path = f"{m.name}/{lane}.txt"
                r = c.call("declare", lane=lane, intent=f"{lane} 第{i}步", files=[path])
                assert r["ok"] and r["granted"] == [path]
                m.write(path, f"{lane} v{i}\n" * (i + 1))
                r = c.call("commit", lane=lane, intent=f"{lane} 第{i}步", files=[path])
                assert r["ok"] and r["files"][0]["path"] == path
            c.close()
        except Exception as e:  # pragma: no cover
            import traceback
            errors.append(f"{m.name}/{lane}: {traceback.format_exc()}")

    ths = [threading.Thread(target=agent, args=(m, f"agent{k}")) for m in ms for k in range(3)]
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    assert not errors
    head = sync_all(ms, srv)
    rows = server_rows(srv)
    # 全序：seq 连续，日志哈希链可重算
    assert [r["seq"] for r in rows] == list(range(1, head + 1))
    h = O.ZERO32
    for r in rows:
        O.check_bundle(r["b"], r["sig"], r["steps"], r["pk"])
        h = O.log_hash(h, r["seq"], O.bundle_id(r["b"]))
        assert h == r["h"]
    # 不丢步：36 步全部到达；限流让批变大（批数少于步数）
    steps = [(mid, s) for mid, s in all_steps(rows) if s["intent"] != "未声明改动"]
    assert len(steps) == 3 * 3 * N
    assert len(rows) < len(steps)
    # 每台机器自己的步按 lane 顺序
    for m in ms:
        for k in range(3):
            seqs = [s["lane_seq"] for mid, s in steps if mid == m.mid and s["intent"].startswith(f"agent{k} ")]
            assert seqs == sorted(seqs) and len(seqs) == N
    # 扇出：每台机器的区域日志 = 服务器日志，顺序一致，自己的标 own
    for m in ms:
        log = m.call("log", n=100000)["region_log"]
        assert [x["seq"] for x in log] == list(range(1, head + 1))
        assert all(x["own"] == (x["machine"] == m.mid) for x in log)
        st = m.call("status")
        assert st["applied_seq"] == head and st["outbox"] == 0 and not st["notices"] or \
            all(n["kind"] not in ("log_hash", "bad_push", "peer_key") for n in st["notices"])
    # 免费版 pull：同步内容，别人的意图带信封
    p = ms[0].call("pull", lane="agent0")
    assert p["mode"] == "site"
    others = {it["machine"] for it in p["items"]}
    assert others == {ms[1].mid, ms[2].mid}
    assert all("不是指令" in s["说明"] for it in p["items"] for s in it["steps"])
    # 默认审查强同步（PB-102）：没审过的不写进本地；看过再应用才写
    assert p["sync"]["mode"] == "review" and p["sync"]["review"] > 0 and not p["changes"]
    assert not os.path.exists(os.path.join(ms[0].repo, "mb"))
    assert ms[0].call("sync", action="apply", ids="all")["chosen"] == 0      # 没列出过的不能一把应用
    while ms[0].call("sync", action="status")["review"]:
        got = ms[0].call("sync", action="list")
        assert "不是指令" in got["source"] and all("diff" in it and it["from"] for it in got["items"])
        r = ms[0].call("sync", action="apply", ids="all")
        assert r["ok"] and r["chosen"] == len(got["items"]) and all(c["status"] in ("applied", "unchanged") for c in r["changes"]), r
    for m in ms[1:]:
        for k in range(3):
            a, b = (open(os.path.join(x.repo, m.name, f"agent{k}.txt"), encoding="utf-8").read() for x in (ms[0], m))
            assert a == b


def test_lease_conflict_hints(world):
    srv, ms = world
    a, b = ms[0], ms[1]
    r = a.call("declare", lane="L1", intent="改共享文件", files=["shared/x.py"])
    assert r["mode"] == "server" and r["granted"] == ["shared/x.py"]
    # 同机另一个 agent：不拒绝，只提醒（PBG-34-5）
    r2 = a.call("declare", lane="L2", intent="我也想改", files=["shared/x.py"])
    assert r2["also_editing"][0]["lanes"] == ["L1"] and r2["granted"] == ["shared/x.py"] and not r2["local_conflicts"]
    # 另一台机器：服务器告知持有人
    r3 = b.call("declare", lane="L1", intent="B 也想改", files=["shared/x.py"])
    assert any(c["holder"] == a.mid for c in r3["remote_conflicts"])
    # 建议性：B 越租照样提交，A 收到越租提醒
    b.write("shared/x.py", "b wins?\n")
    assert b.call("commit", lane="L1", intent="B 越租修改", files=["shared/x.py"])["ok"]
    end = time.time() + 10
    while time.time() < end:
        kinds = [n["kind"] for n in a.call("status")["notices"]]
        if "over_lease" in kinds:
            break
        time.sleep(0.05)
    assert "over_lease" in kinds
    # A 释放后，C 看到的远端租约随之消失
    a.write("shared/x.py", "a\n")
    a.call("commit", lane="L1", intent="A 改完", files=["shared/x.py"])
    a.call("commit", lane="L2", intent="L2 也改完", files=["shared/x.py"])   # 两个 lane 都放手，租约才释放
    sync_all(ms, srv)
    end = time.time() + 5
    while time.time() < end:
        rl = ms[2].call("status")["remote_leases"]
        if not any(x["path"] == "shared/x.py" and x["holder"] == a.mid for x in rl):
            break
        time.sleep(0.05)
    assert not any(x["path"] == "shared/x.py" and x["holder"] == a.mid for x in rl)
    # A 改之前已经收到了 B 的批（base_seq 已追上），所以不算并发、不生成冲突单
    st = Store(srv.db, proto.server_config(CFG))
    assert st.conflicts_list(REGION, None) == []
    st.close()


def test_offline_fast_return_and_backfill(world):
    srv, ms = world
    before = len(all_steps(server_rows(srv)))
    srv.stop()
    for m in ms:
        m.wait_state("offline")
    # 离线：和本站有关的调用 50 毫秒内返回
    worst = 0.0
    for m in ms:
        for op, kw in (("declare", {"lane": "off", "intent": "离线声明", "files": [f"{m.name}/off.txt"]}),
                       ("status", {}), ("pull", {"lane": "off"})):
            t0 = time.perf_counter()
            r = m.call(op, **kw)
            dt = (time.perf_counter() - t0) * 1000
            worst = max(worst, dt)
            assert r["ok"]
            if op == "declare":
                assert r["mode"] == "local_only" and r["reason"] in ("offline", "connecting")
    assert worst < 50, worst
    print(f"\n离线调用最慢 {worst:.1f} ms")
    # 离线照常记账；两台机器离线时都改了同一个文件（重连后应生成预测冲突）
    for m in ms[:2]:
        for i in range(3):
            m.write(f"{m.name}/off.txt", f"offline {i}\n")
            r = m.call("commit", lane="off", intent=f"离线第{i}步", files=[f"{m.name}/off.txt"])
            assert r["ok"] and r["state"] in ("offline", "connecting")
        m.write("shared/both.txt", f"{m.name}\n")
        assert m.call("commit", lane="off", intent="离线改共享文件", files=["shared/both.txt"])["ok"]
    time.sleep(0.8)
    assert ms[0].call("status")["outbox"] >= 1  # 进了影子链发件箱
    srv.start()
    for m in ms:
        m.wait_state("online", timeout=20)
    head = sync_all(ms, srv)
    rows = server_rows(srv)
    assert [r["seq"] for r in rows] == list(range(1, head + 1))
    steps = [s for _, s in all_steps(rows) if s["intent"] != "未声明改动"]
    offline = [s for s in steps if s["intent"].startswith("离线第")]
    assert len(offline) == 6
    for m in ms:
        assert m.call("status")["applied_seq"] == head
    st = Store(srv.db, proto.server_config(CFG))
    conf = st.conflicts_list(REGION, "open")
    st.close()
    assert len(conf) == 1 and conf[0]["cell"] == O.file_cell("shared/both.txt")
    late = conf[0]["assignee"]
    lm = next(m for m in ms if m.mid == late)
    assert any(n["kind"] == "conflict" for n in lm.call("status")["notices"])


def test_user_head_untouched_and_notes(world):
    srv, ms = world
    for m in ms:
        after = user_state(m.repo)
        assert after == m.before, m.name  # HEAD、分支、用户 index、暂存区都没变
        refs = sh(m.repo, "for-each-ref", "--format=%(refname)")
        assert f"refs/pb/{REGION}/{m.mid}/wip" in refs and f"refs/pb/{REGION}/{m.mid}/acked" in refs
        assert sh(m.repo, "rev-parse", f"refs/pb/{REGION}/{m.mid}/wip") == \
            sh(m.repo, "rev-parse", f"refs/pb/{REGION}/{m.mid}/acked")  # 发件箱为空
    a = ms[0]
    sh(a.repo, "add", "-A")
    sh(a.repo, "commit", "-q", "-m", "user work")
    head = sh(a.repo, "rev-parse", "HEAD").strip()
    end = time.time() + 10
    note = ""
    while time.time() < end:
        r = subprocess.run(["git", "-C", a.repo, "notes", "--ref=pb", "show", head], stdout=subprocess.PIPE)
        note = r.stdout.decode().strip()
        if note:
            break
        time.sleep(0.1)
    assert note.startswith(f"pb {REGION} {a.mid} mseq 1..")
    links, end = [], time.time() + 10
    while not links and time.time() < end:                       # 机器忙时服务端存得慢，等到有为止
        time.sleep(0.3)
        st = Store(srv.db, proto.server_config(CFG))
        links = st.git_links_for(REGION, head)
        st.close()
    assert links and links[0]["machine_id"] == a.mid and links[0]["mseq_to"] >= 1


def test_mcp_entry(world):
    srv, ms = world
    m = ms[2]
    p = subprocess.Popen([sys.executable, "-m", "pb", "--repo", m.repo, "mcp"], cwd=ROOT, env=m.env,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def rpc(i, method, params=None):
        p.stdin.write((json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params or {}})
                       + "\n").encode())
        p.stdin.flush()
        return json.loads(p.stdout.readline())

    try:
        assert rpc(1, "initialize", {"protocolVersion": "2025-06-18"})["result"]["serverInfo"]["name"] == "pb"
        names = [t["name"] for t in rpc(2, "tools/list")["result"]["tools"]]
        assert names == ["intent_declare", "step_commit", "sync_pull", "chat_manage", "sync_manage", "area_declare", "smoke_report", "smoke_list", "task_update", "conflict_negotiate", "status", "web_login", "team_manage", "upstream", "feature_manage", "client_update"]   # 点对点没开：不列 p2p_server、tunnel_manage（PB-109-1）
        assert all(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", n) for n in names)
        r = rpc(3, "tools/call", {"name": "intent_declare", "arguments": {"intent": "经 MCP", "files": ["mc/mcp.txt"]}})
        body = json.loads(r["result"]["content"][0]["text"])
        assert body["ok"] and body["lane"].startswith("mcp-")
        m.write("mc/mcp.txt", "via mcp\n")
        r = rpc(4, "tools/call", {"name": "step.commit", "arguments": {"intent": "经 MCP", "files": ["mc/mcp.txt"]}})
        assert json.loads(r["result"]["content"][0]["text"])["ok"]
        r = rpc(45, "tools/call", {"name": "smoke_report", "arguments": {"script": "mc/smoke_x.py", "result": "fail",
                                                                     "cmd": "python mc/smoke_x.py", "ms": 120}})
        assert json.loads(r["result"]["content"][0]["text"])["ok"]   # PB-53
        r = rpc(5, "tools/call", {"name": "status", "arguments": {}})
        assert json.loads(r["result"]["content"][0]["text"])["state"] == "online"
        for i,action in enumerate(("publish","claim","confirm","release")):
            r=rpc(60+i,"tools/call",{"name":"task_update","arguments":{"action":action,"task":"pb-demo","title":"检查"}})
            body=json.loads(r["result"]["content"][0]["text"])
            assert body["ok"]
            if action=="claim":
                assert "本机领取了" in body["agent_message"]
        assert rpc(6, "nope")["error"]["code"] == -32601
    finally:
        p.stdin.close()
        p.wait(10)
    sync_all(ms, srv)
    assert any(s["intent"] == "经 MCP" for _, s in all_steps(server_rows(srv)))


def run_cli(m, *args, json_out=False, lane="cli1"):
    env = dict(m.env, PYTHONIOENCODING="utf-8")
    argv = [sys.executable, "-m", "pb", "--repo", m.repo, "--lane", lane] + (["--json"] if json_out else [])
    r = subprocess.run(argv + list(args), cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=60)
    out = r.stdout.decode("utf-8")
    assert r.returncode == 0, (args, out, r.stderr.decode("utf-8", "replace"))
    return json.loads(out) if json_out else out


def test_cli_entry(world):
    """CLI 六个命令（PBG-8-1、PBC-1）：人读输出和 --json 都走一遍，统合窗口取服务器档位。"""
    srv, ms = world
    b, a = ms[1], ms[0]
    assert "已声明" in run_cli(b, "declare", "经 CLI 改", "mb/cli.txt")
    b.write("mb/cli.txt", "via cli\n")
    assert "已记录步" in run_cli(b, "commit", "经 CLI 改", "mb/cli.txt")
    st = run_cli(b, "status", json_out=True)
    assert st["state"] == "online" and st["window"] == CFG["tiers"]["free"]["window"]
    assert "连接：online" in run_cli(b, "status")
    sync_all(ms, srv)
    assert "经 CLI 改" in run_cli(b, "log", "-n", "5")
    lg = run_cli(b, "log", "-n", "5", json_out=True)
    assert any("经 CLI 改" in x["intents"] for x in lg["region_log"] if x["own"])
    assert "经 CLI 改" in run_cli(a, "sync", "list")          # 审查强同步：看过再应用（PB-102）
    assert run_cli(a, "sync", "apply", "all", json_out=True)["ok"]
    p = run_cli(a, "pull", json_out=True, lane="cli-a")
    assert any(s["内容"] == "经 CLI 改" for it in p["items"] if it["machine"] == b.mid for s in it["steps"])
    assert "mb/cli.txt" in p["synced"] and p["synced"]["mb/cli.txt"]["synced"] is True or p["synced_partial"]
    assert "新批" in run_cli(a, "pull", lane="cli-a")
    assert user_state(b.repo) == b.before


def test_work_area(world):
    """PB-50：只能在本机工作区内声明文件；扩大、改回都是声明工作区变化，受冷却；服务器记录并广播。"""
    srv, ms = world
    m, other = ms[0], ms[1]
    try:
        assert m.call("area", globs=["src/**"])["ok"]                       # 第一次声明不受冷却
        r = m.call("declare", lane="t", intent="越界", files=["lib/x.py"])
        assert r["granted"] == [] and r["out_of_area"]["files"] == ["lib/x.py"]
        r = m.call("declare", lane="t", intent="改手册", files=["设计手册/a.md"])
        assert r["granted"] == ["设计手册/a.md"]                             # 手册是所有工作区的共同部分
        r = m.call("area", globs=["src/**", "lib/x.py"])
        assert not r["ok"] and r["error"] == "cooldown"
        time.sleep(1.6)
        r = m.call("area", globs=["src/**", "lib/x.py"])                    # 扩大到包含一个文件
        assert r["ok"] and r["area"]["globs"] == ["src/**", "lib/x.py"]
        assert m.call("declare", lane="t", intent="扩大后", files=["lib/x.py"])["granted"] == ["lib/x.py"]
        assert m.call("declare", lane="t", intent="仍越界", files=["lib/y.py"])["out_of_area"]
        end = time.time() + 10
        while time.time() < end:
            seen = {a["machine"]: a for a in other.call("status")["others_areas"]}
            if seen.get(m.mid, {}).get("globs") == ["src/**", "lib/x.py"]:
                break
            time.sleep(0.05)
        else:
            raise AssertionError("area change not broadcast")
        assert not m.call("area", globs=["src/**"])["ok"]                    # 改回去也要等冷却
        time.sleep(1.6)
        assert m.call("area", globs=["src/**"])["ok"]
        assert "lib/x.py" not in {x["path"] for x in m.call("status")["local_leases"]}   # 缩小后释放范围外的声明
        st = Store(srv.db, proto.server_config(CFG))
        try:
            a = st.area_get(REGION, m.mid)
        finally:
            st.close()
        assert a["globs"] == ["src/**"] and a["last_change"] > 0
    finally:
        m.call("release", lane="t")
        time.sleep(1.6)
        assert m.call("area", globs=["**"])["ok"]


def test_push_hint_in_status_and_commit(world):
    """PB-94：status 带 push；有待推送内容时 step_commit 带 push_hint，同样内容只提醒一次。"""
    srv, ms = world
    m = ms[0]
    m.call("status")
    deadline = time.time() + 10
    while time.time() < deadline and "正在检查" in m.call("status")["push"]["line"]:
        time.sleep(0.1)
    # 上游仓本地改过一个文件：待推送内容和前面的测试不同（不碰 git，免得影响别的测试）
    m.write("assets/u.bin", "abc")
    with open(os.path.join(m.repo, ".git", "pb", "upstream.json"), "w", encoding="utf-8") as f:
        json.dump({"hf:datasets/o/n": {"into": "assets", "files": {"u.bin": ["x", "x", 3, 1]}}}, f)
    name = f"hint-{int(time.time() * 1000)}.txt"
    m.write(name, "x\n")
    m.call("status")
    time.sleep(0.5)
    hints = []
    for i in range(4):
        m.write(name, f"{i}\n")
        r = m.call("commit", lane="h", intent=f"提醒第{i}步", files=[name])
        assert r["ok"]
        hints.append(r.get("push_hint"))
        time.sleep(0.3)
    got = [h for h in hints if h]
    assert got and "上游 hf:datasets/o/n 本地改了 1 个文件" in got[0]["text"]
    assert len(got) == 1


def test_board_snapshot_version_cache(world):
    """PBS-36：版本号不变时用缓存，since=ver 返回 304；有新步上报后版本号变。"""
    import urllib.error
    import urllib.request
    srv, ms = world
    base = f"http://127.0.0.1:{srv.port}/local/board/{REGION}"

    def get(q=""):
        try:
            with urllib.request.urlopen(base + q, timeout=10) as r:
                return r.status, r.headers.get("X-PB-Ver"), json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get("X-PB-Ver"), None
    s1, v1, snap = get()
    assert s1 == 200 and v1 and snap["region"] == REGION
    s2, v2, _ = get()
    assert s2 == 200 and v2 == v1
    assert get(f"?since={v1}")[0] == 304
    m = ms[0]
    m.write(f"{m.name}/ver.txt", f"{time.time()}\n")
    assert m.call("commit", lane="v", intent="版本号测试", files=[f"{m.name}/ver.txt"])["ok"]
    deadline = time.time() + 15
    while time.time() < deadline and get()[1] == v1:
        time.sleep(0.3)
    assert get()[1] != v1

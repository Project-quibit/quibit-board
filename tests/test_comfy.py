# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""ComfyUI 工作流（CU-10）和算力全链路（CA-12）：真服务端、真客户端，ComfyUI 是本机的假接口。"""

import asyncio
import http.server
import io
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

import pytest

from helpers import Server
from pb import comfy as P, features as F, mcp
from pb.localstore import load_or_create_key
from pbcompute import link
from pbcompute.agent import Agent
from pbcompute.comfyapi import Comfy
from pbcompute.memory import Memory
from pbcompute.node import Node
from pbcore import comfy as C, compute as K, objects as O, proto
from pbserver import comfy as S, compute as SC
from pbserver.store import Store

OPS = [{"op": "add_node", "node": "1", "class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "a.safetensors"}, "title": "<script>alert(1)</script>"},
       {"op": "add_node", "node": "2", "class_type": "CLIPTextEncode", "inputs": {"text": "柴犬"}},
       {"op": "connect", "from": ["1", 1], "to": ["2", "clip"]},
       {"op": "add_node", "node": "3", "class_type": "EmptyLatentImage", "inputs": {"width": 512, "height": 512, "batch_size": 1}},
       {"op": "add_node", "node": "4", "class_type": "KSampler", "inputs": {"steps": 20, "seed": 1}},
       {"op": "connect", "from": ["1", 0], "to": ["4", "model"]}, {"op": "connect", "from": ["2", 0], "to": ["4", "positive"]},
       {"op": "connect", "from": ["3", 0], "to": ["4", "latent_image"]},
       {"op": "set_param", "name": "steps", "node": "4", "input": "steps", "type": "int", "min": 1, "max": 50}]


class Dev:
    def __init__(self, base, name, srv=None, region="r"):
        self.home, self.repo = str(base / f"{name}-home"), str(base / f"{name}-repo")
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        self.pb = os.path.join(self.repo, ".git", "pb")
        os.makedirs(self.pb)
        if srv:
            with open(os.path.join(self.pb, "config.json"), "w") as f:
                json.dump({"server": srv.url, "region": region}, f)
        F.save(self.pb, {"on": {"comfy": {"at": 0, "via": "test", "ver": 1}}, "log": []})
        self.key = load_or_create_key(self.home)
        self.pub = O.pub_bytes(self.key)

    def __call__(self, action, name="", file="", **kw):
        os.environ["PB_HOME"] = self.home
        return P.run(self.repo, self.pb, action, name, file, **kw)

    def make(self, name="a"):
        base = self("new", name)["base"]
        r = self("patch", name, diff_doc={"format": 1, "base": base, "intent": "从零构建", "ops": OPS})
        assert r["ok"], r
        return r

    def patch(self, name, *ops, **kw):
        return self("patch", name, diff_doc={"format": 1, "base": self("check", name)["base"], "intent": "改", "ops": list(ops)}, **kw)

    def file(self, name, f="workflow.api.json"):
        with open(os.path.join(self.repo, "comfy", name, f), encoding="utf-8") as h:
            return h.read()


@pytest.fixture
def dev(tmp_path, monkeypatch):
    monkeypatch.setenv("PB_HOME", str(tmp_path / "none"))
    return Dev(tmp_path, "solo")


@pytest.fixture
def team(tmp_path, monkeypatch):
    monkeypatch.setenv("PB_HOME", str(tmp_path / "none"))
    srv = Server(tmp_path / "srv")
    ds = [Dev(tmp_path, n, srv) for n in "abc"]
    st = Store(srv.db, proto.server_config(None))
    st.region_create("r", "org", "free"), st.region_create("other", "org2", "free")
    st.member_add("org", "alice"), st.member_add("org", "bob"), st.member_add("org2", "eve")
    for d, who in zip(ds, ("alice", "bob", "eve")):
        st.enroll(d.pub, who, who)
    srv.start()
    yield srv, st, *ds
    srv.stop()
    st.close()


# ------------------------------------------------------------------ 本机（CU-10-1 至 5）

def test_build_adjust_and_diff_roundtrip(dev):
    dev.make()
    w1 = json.loads(dev.file("a"))
    assert w1["4"]["inputs"]["positive"] == ["2", 0]
    with open(os.path.join(dev.repo, "old.json"), "w", encoding="utf-8") as f:
        json.dump(w1, f)
    assert dev.patch("a", {"op": "set_input", "node": "4", "input": "steps", "value": 30, "was": 20})["ok"]
    d = dev("diff", "a", os.path.join(dev.repo, "old.json"))["diff"]
    w, ps = C.apply(C.workflow_of(w1), {}, d)
    assert C.state_hash(w, ps) == dev("check", "a")["base"]
    assert os.path.isdir(os.path.join(dev.pb, "comfy-backup", "a"))


@pytest.mark.parametrize("op", [
    {"op": "set_input", "node": "4", "input": "steps", "value": 30, "was": 21},
    {"op": "add_node", "node": "1", "class_type": "KSampler", "inputs": {}},
    {"op": "connect", "from": ["4", 0], "to": ["1", "x"]},
    {"op": "remove_node", "node": "99"},
    {"op": "set_input", "node": "4", "input": "steps", "value": 99},
    {"op": "exec", "code": "1"}])
def test_bad_diff_changes_nothing(dev, op):
    dev.make()
    old = dev.file("a")
    r = dev.patch("a", {"op": "set_input", "node": "4", "input": "seed", "value": 7}, op)
    assert not r["ok"] and dev.file("a") == old, r
    r = dev("patch", "a", diff_doc={"format": 1, "base": "0" * 64, "intent": "", "ops": []})
    assert not r["ok"]


def test_package_tamper_and_trust(dev, tmp_path):
    dev.make()
    b = dev("build", "a")
    assert dev("verify", file=b["file"])["ok"]
    other = Dev(tmp_path, "other")
    r = other("verify", file=b["file"])
    assert r["error"] == "untrusted"
    assert other("trust", r["signer"])["error"] == "need_confirm"
    assert other("trust", r["signer"], confirmed=True)["ok"] and other("verify", file=b["file"])["ok"]
    with open(b["file"], "rb") as f:
        doc = C.unpack(f.read())
    bad = os.path.join(dev.repo, "bad.cwf")

    def check(data):
        with open(bad, "wb") as f:
            f.write(data)
        return dev("verify", file=bad)["ok"]
    assert not check(C.pack({**doc, "files": {**doc["files"], "params.json": "{}"}}))
    assert not check(C.pack({**doc, "manifest": {**doc["manifest"], "pk": other.pub.hex()}}))
    buf = io.BytesIO(C.pack(doc))
    with zipfile.ZipFile(buf, "a") as z:
        z.writestr("x.py", "1")
    assert not check(buf.getvalue()) and not check(b"zip?")


def test_default_safety(dev):
    dev.make()
    assert dev.patch("a", {"op": "set_input", "node": "1", "input": "ckpt_name", "value": "a.ckpt"})["ok"]
    b = dev("build", "a")
    assert dev("verify", file=b["file"])["error"] == "risky" and dev("verify", file=b["file"], accept_risk=True)["ok"]
    for v in ("C:\\Users\\x\\a.safetensors", "../../a.safetensors", "sk-ant-api03-" + "a" * 60):
        dev.patch("a", {"op": "set_input", "node": "2", "input": "text", "value": v})
        assert dev("build", "a")["error"] == "blocked", v


def test_feature_gate_and_mcp(dev):
    F.save(dev.pb, {"on": {}, "log": []})
    assert not dev("status")["ok"]
    assert mcp.NEEDS["comfy_manage"] == "comfy" and any(t["name"] == "comfy_manage" for t in mcp.TOOLS)
    enum = next(t for t in mcp.TOOLS if t["name"] == "comfy_manage")["inputSchema"]["properties"]["action"]["enum"]
    assert set(enum) == set(P.ACTIONS)


# ------------------------------------------------------------------ 服务器（CU-10-6 至 8）

def test_push_pull_conflict_isolation(team):
    srv, st, a, b, c = team
    a.make()
    assert a("push", "a")["error"] == "need_confirm"
    assert a("push", "a", confirmed=True)["version"] == 1
    assert a("push", "a")["unchanged"]
    assert b("pull", "a")["updated"] and json.loads(b.file("a")) == json.loads(a.file("a"))
    b.patch("a", {"op": "set_input", "node": "4", "input": "steps", "value": 30})
    a.patch("a", {"op": "set_input", "node": "4", "input": "steps", "value": 40})
    assert b("push", "a")["version"] == 2 and a("push", "a")["error"] == "stale"
    mine = a.file("a")
    r = a("pull", "a")
    assert len(r["conflicts"]) == 3 and a.file("a") == mine and a("push", "a")["error"] == "unmerged"
    assert len(a("log", "a")["versions"]) == 2
    with open(os.path.join(c.pb, "config.json"), "w") as f:
        json.dump({"server": srv.url, "region": "r"}, f)
    assert c("list")["error"] == c("pull", "a")["error"] == "no_access"
    fid = a("list")["flows"][0]["flow"]
    assert S.page(st, "eve", "r", fid) is None and S.page(st, "", "r", fid) is None and S.page(st, "bob", "r", "c" + "0" * 12) is None
    h = S.page(st, "bob", "r", fid)
    assert "<script" not in h and "&lt;script&gt;" in h and "第 2 版" in h and S.page(st, "bob", "r", fid, "1") and S.page(st, "bob", "r", fid, "9") is None
    assert b("delete", "a", confirmed=True)["error"] == "not_owner" and a("delete", "a", confirmed=True)["ok"]
    assert not a("list")["flows"]


# ------------------------------------------------------------------ 信箱（PBS-53）

def test_box_rules(team):
    srv, st, a, b, c = team
    now = time.time()
    msg = lambda k, kind, to, **kw: C.canon(K.make(k, kind, to, "r", {}, **kw))
    B, post = b.pub.hex(), lambda who, d, doc: SC.post(st, "r", who, d.pub, {"doc": doc})
    with pytest.raises(ValueError, match="bad_signature"):
        post("bob", b, msg(a.key, "beat", B))                        # 不能替别人寄
    with pytest.raises(ValueError):
        SC.post(st, "other", "eve", c.pub, {"doc": msg(c.key, "beat", B)})   # 换团队就验不过
    for _ in range(3):
        post("alice", a, msg(a.key, "beat", B))
    post("alice", a, msg(a.key, "cancel", B))
    assert not SC.take(st, "r", b.pub, {"role": "node"})["items"] and not SC.take(st, "r", a.pub, {"role": "agent"})["items"]
    it = SC.take(st, "r", b.pub, {"role": "agent"})["items"]
    assert [json.loads(x)["kind"] for _, x in it] == ["beat", "cancel"]
    assert len(SC.take(st, "r", b.pub, {"role": "agent"})["items"]) == 2          # 没确认就还在
    SC.take(st, "r", a.pub, {"role": "agent", "ack": [n for n, _ in it]})          # 别人确认不了
    assert not SC.take(st, "r", b.pub, {"role": "agent", "ack": [n for n, _ in it]})["items"]
    with pytest.raises(ValueError):
        post("alice", a, msg(a.key, "cancel", B, ttl=5, now=now - 60))
    with pytest.raises(ValueError):
        for _ in range(SC.MAX_MSGS + 1):
            post("alice", a, msg(a.key, "cancel", B))
    evil = {"label": "<script>1</script>", "nodes": [{"label": "<b>", "state": ["x"], "gpu": {}}, 3], "runs": [{"name": "<i>", "t": "x"}], "queue": {}}
    post("alice", a, C.canon(K.make(a.key, "report", a.pub.hex(), "r", evil)))
    h = SC.page(st, "bob")
    assert "<script" not in h and "<b>" not in h and "&lt;script&gt;" in h and "script" not in SC.page(st, "eve")


# ------------------------------------------------------------------ 结果转交（CA-13、PBS-54）

def started(st, a, b):
    """alice 发起、b 设备既是调度端又是节点。返回运行号。"""
    B = b.pub.hex()
    w, ps = C.apply({}, {}, {"format": 1, "base": C.state_hash({}, {}), "intent": "", "ops": OPS})
    run = K.make(a.key, "run", B, "r", {"doc": C.seal(a.key, "图", w, ps, []), "params": {}, "priority": 1, "may_repeat": False})
    SC.post(st, "r", "alice", a.pub, {"doc": C.canon(run)})
    go = lambda d, who, to: SC.post(st, "r", who, d.pub, {"doc": C.canon(K.make(d.key, "start", to, "r", {"request": run, "attempt": 1, "before": 0}))})
    return run["id"], go


def test_result_rules(team, monkeypatch):
    srv, st, a, b, c = team
    st.member_add("org", "carol")
    rid, go = started(st, a, b)
    data = os.urandom(K.CHUNK + 1000)
    sha = C.sha(data)
    m = {"run": rid, "sha": sha, "name": "..\\..\\图 1.png", "size": len(data)}
    put = lambda d, off, x, **kw: SC.put(st, "r", d.pub, {**m, "off": off, "data": x, **kw})
    with pytest.raises(ValueError, match="not_allowed"):
        put(b, 0, data[:K.CHUNK])                                    # 还没派到
    go(a, "alice", a.pub.hex())                                      # 不是调度端发的 start 不算数
    with pytest.raises(ValueError, match="not_allowed"):
        put(a, 0, b"x")
    go(b, "bob", b.pub.hex())
    assert put(b, 0, data[:K.CHUNK]) == {"ok": True, "have": K.CHUNK}
    assert not SC.files(st, "r", "alice")["runs"]                    # 没传完看不到
    assert put(b, 0, data[:K.CHUNK]) == {"ok": True, "have": K.CHUNK}   # 重传不重复写，告诉它从哪接
    assert put(b, K.CHUNK, data[K.CHUNK:])["done"] and put(b, 0, b"")["done"]
    f = SC.files(st, "r", "alice")["runs"][0]
    assert f["name"] == "图" and f["files"][0]["name"] == "图_1.png"
    assert SC.locate(st, "r", "alice", rid, sha)[0] == "图_1.png"
    for who in ("bob", "carol", "eve", "", None):                    # 同团队、算力主人、外人都不行
        assert SC.locate(st, "r", who, rid, sha) is None
        assert who is None or not [r for r in SC.files(st, "r", who)["runs"]]
    with pytest.raises(ValueError):
        SC.discard(st, "r", "bob", rid)
    for bad in ({"run": "../x"}, {"sha": "..", "off": 0}, {"size": -1}, {"size": K.MAX_FILE + 1, "sha": "1" * 64}, {"off": -1}, {"data": "x"}, {"data": b"x" * (K.CHUNK + 1)}):
        with pytest.raises(ValueError):
            SC.put(st, "r", b.pub, {**m, "off": 0, "data": b"", **bad})
    with pytest.raises(ValueError, match="bad_blob"):
        put(b, 0, b"abc", sha="2" * 64, size=3)
    assert put(b, 0, b"abc", sha=C.sha(b"abc"), size=3)["done"]
    monkeypatch.setattr(SC, "MAX_TEAM", len(data) + 3)
    with pytest.raises(ValueError, match="full"):
        put(b, 0, b"q", sha=C.sha(b"q"), size=1)
    page = SC.page(st, "alice")
    assert f"/compute/file/r/{rid}/{sha}" in page and "我的结果" not in SC.page(st, "bob")
    path = SC.locate(st, "r", "alice", rid, sha)[1]
    late = time.time() + K.KEEP + 10
    assert SC.locate(st, "r", "alice", rid, sha, late) is None and os.path.exists(path)
    SC.purge(st, late)
    assert not os.path.exists(path) and not os.listdir(os.path.dirname(path))
    # 提前删除之后，没传完的也不再收
    assert put(b, 0, b"abc", sha=C.sha(b"abc"), size=3)["done"]
    assert SC.discard(st, "r", "alice", rid)["deleted"] == 1
    with pytest.raises(ValueError, match="not_allowed"):
        put(b, 0, b"abc", sha=C.sha(b"abc"), size=3)


def test_forget_account_deletes_results(team):
    srv, st, a, b, c = team
    rid, go = started(st, a, b)
    go(b, "bob", b.pub.hex())
    assert SC.put(st, "r", b.pub, {"run": rid, "sha": C.sha(b"abc"), "name": "a", "size": 3, "off": 0, "data": b"abc"})["done"]
    path = SC.locate(st, "r", "alice", rid, C.sha(b"abc"))[1]
    SC.forget(st, "alice")
    assert not os.path.exists(path) and not SC.files(st, "r", "alice")["runs"]


# ------------------------------------------------------------------ 全链路

PNG = os.urandom(K.CHUNK * 10 + 77)                                  # 要分两轮以上才传完

class FakeComfy(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def out(self, x, code=200):
        b = x if isinstance(x, bytes) else json.dumps(x).encode()
        self.send_response(code), self.send_header("Content-Length", str(len(b))), self.end_headers(), self.wfile.write(b)

    def do_GET(self):
        s, u = self.server, urllib.parse.urlsplit(self.path)
        busy = [p for p, (_, end) in s.jobs.items() if end > time.time()]
        if u.path == "/object_info":
            i = {k: {"input": {}} for k in C.CORE}
            i["CheckpointLoaderSimple"] = {"input": {"required": {"ckpt_name": [["a.safetensors", "sub\\b.safetensors"], {}]}}}
            self.out(i)
        elif u.path == "/system_stats":
            self.out({"system": {"comfyui_version": "0.4"}, "devices": [{"name": "cuda:0 NVIDIA GeForce RTX 3060 : cudaMallocAsync", "vram_total": 12 << 30}]})
        elif u.path == "/queue":
            self.out({"queue_running": [[0, p, {}, {}, []] for p in busy], "queue_pending": []})
        elif u.path.startswith("/history/"):
            p = u.path.split("/")[-1]
            if p not in s.jobs or p in busy:
                return self.out({})
            t = s.jobs[p][1] * 1000
            self.out({p: {"status": {"status_str": "success", "completed": True, "messages": [["execution_start", {"timestamp": t - 500}], ["execution_success", {"timestamp": t}]]},
                          "outputs": {"9": {"images": [{"filename": "../../evil.png", "subfolder": "", "type": "output"}]}}}})
        else:
            self.out(PNG)

    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/prompt":
            self.server.jobs[b["prompt_id"]] = (b["prompt"], time.time() + 0.5)
            self.out({"prompt_id": b["prompt_id"], "number": 1, "node_errors": {}})


def test_end_to_end_through_real_server(team, tmp_path, monkeypatch):
    srv, st, a, b, _ = team
    monkeypatch.setattr(link, "ACTIVE", 0.2), monkeypatch.setattr(link, "IDLE", 0.3), monkeypatch.setattr(link, "RETRY", (0.3, 1))
    ui = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeComfy)
    ui.jobs = {}
    threading.Thread(target=ui.serve_forever, daemon=True).start()
    a.make()
    assert a("run", "a", confirmed=True)["error"] == "no_pool"
    B = b.pub.hex()
    assert a("pool", B)["error"] == "need_confirm" and a("pool", B, confirmed=True)["ok"]
    assert a("run", "a", params={"steps": 99}, confirmed=True)["error"] == "bad_param"
    q = a("run", "a")
    assert q["error"] == "need_confirm" and q["repeatable"]
    rid = a("run", "a", params=["steps=5"], confirmed=True)["run"]   # 调度端还没开，信先在服务器等着

    # 调度端和节点端在同一台设备 b 上，共用一把密钥
    os.environ["PB_HOME"] = b.home
    stop, loop = asyncio.Event(), {}

    def work():
        async def go():
            loop["l"] = asyncio.get_running_loop()
            ag = Agent(b.key, "r", {"label": "池", "nodes": {B: "机房一号"}, "requesters": [a.pub.hex()]}, Memory(str(tmp_path / "agent.db")))
            nd = Node(b.key, "r", {"agent": B, "trust": "agent", "accepted": [], "max_secs": 60}, Comfy(f"http://127.0.0.1:{ui.server_port}"), str(tmp_path / "node"))
            await asyncio.gather(link.serve(b.pb, ag, "agent", stop=stop), link.serve(b.pb, nd, "node", stop=stop))
        asyncio.run(go())
    th = threading.Thread(target=work)
    th.start()
    try:
        time.sleep(3)
        srv.stop(), srv.start()                                      # 中途重启服务器
        os.environ["PB_HOME"] = a.home
        end = time.time() + 30
        while time.time() < end:
            r = a("runs")
            if r["ok"] and r["runs"][0]["state"] == "done":
                break
            time.sleep(0.3)
        r = r["runs"][0]
        assert r["state"] == "done" and r["run"] == rid and r["node"] == "机房一号", r
        assert r["outputs"][0]["name"] == "evil.png"
        for _ in range(60):
            f = a("fetch", rid[:8])
            if f["ok"]:
                break
            assert f["error"] in ("missing", "offline"), f
            time.sleep(0.3)
        dst = os.path.join(a.repo, "comfy-results", rid[:8])
        with open(os.path.join(dst, "evil.png"), "rb") as h:
            assert h.read() == PNG
        assert os.listdir(dst) == ["evil.png"] and not (tmp_path / "node" / "results" / rid).exists()   # 传完本机不留
        assert subprocess.run(["git", "status", "--porcelain", "comfy-results"], cwd=a.repo, capture_output=True).stdout == b""
        with open(os.path.join(dst, "evil.png"), "wb") as h:
            h.write(b"mine")
        assert a("fetch", rid)["error"] == "exists_local" and a("fetch", rid, str(tmp_path / "out"))["ok"]
        assert a("discard", rid)["error"] == "need_confirm" and a("discard", rid, confirmed=True)["deleted"] == 1
        assert a("fetch", rid, str(tmp_path / "out2"))["error"] == "missing" and a("fetch", rid, str(tmp_path / "out"))["ok"]
        assert len(ui.jobs) == 1 and next(iter(ui.jobs.values()))[0]["4"]["inputs"]["steps"] == 5
        for _ in range(60):
            n = a("nodes")
            if n["ok"] and n["pools"] and n["pools"][0]["nodes"][0]["state"] == "idle":
                break
            time.sleep(0.3)
        assert n["pools"][0]["mine"] and n["pools"][0]["nodes"][0]["gpu"] == "NVIDIA GeForce RTX 3060", n
        page = f"http://127.0.0.1:{srv.port}/local/comfy/compute?account=bob"
        with urllib.request.urlopen(urllib.request.Request(page, headers={"X-PB-Local": "1"}), timeout=5) as x:
            assert "机房一号" in x.read().decode()
    finally:
        loop["l"].call_soon_threadsafe(stop.set)
        th.join(20)
        ui.shutdown()
    assert not th.is_alive()

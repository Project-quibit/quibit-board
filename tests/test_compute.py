# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""算力调度 Agent（CA-12）：虚拟时钟下的多机调度、学习、断线、信任；不连网、不用真 ComfyUI。"""

import json
import os
import random

import pytest

from pbcompute import sched as S, tune as T
from pbcompute.agent import Agent
from pbcompute.comfyapi import Comfy, Down, Rejected
from pbcompute.memory import Memory
from pbcompute.node import Node
from pbcore import comfy as C, compute as K, objects as O

GB = 1 << 30
SECRET = "一只穿宇航服的柴犬"
key = O.Ed25519PrivateKey.generate
pub = lambda k: O.pub_bytes(k).hex()


def flow(model="a.safetensors", steps=20, extra=None):
    w = {"1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": model}},
         "2": {"class_type": "CLIPTextEncode", "inputs": {"text": SECRET, "clip": ["1", 1]}},
         "3": {"class_type": "EmptyLatentImage", "inputs": {"width": 1024, "height": 1024, "batch_size": 1}},
         "4": {"class_type": "KSampler", "inputs": {"steps": steps, "seed": 1, "model": ["1", 0], "positive": ["2", 0], "latent_image": ["3", 0]}}}
    if extra:
        w["5"] = {"class_type": extra, "inputs": {"x": ["4", 0]}}
    return C.workflow_of(w)


PS = {"steps": {"node": "4", "input": "steps", "type": "int", "min": 1, "max": 100}}


class Gpu:
    """假 ComfyUI：按虚拟时钟走，换模型要 20 秒。"""

    def __init__(self, world, rate, vram=24, need=None, classes=None, models=("a.safetensors", "b.safetensors")):
        self.w, self.rate, self.vram, self.need, self.dead, self.other = world, rate, vram * GB, need or {}, False, False
        self.classes, self.models = classes or sorted(C.CORE), list(models)
        self.jobs, self.loaded, self.count, self.saved, self.fail = {}, "", 0, 0, ""

    def up(self):
        if self.dead:
            raise Down("x")

    def capability(self):
        self.up()
        c = {"classes": self.classes, "models": self.models, "gpu": "Fake", "vram": self.vram, "comfy": "1"}
        return {**c, "hash": C.sha(C.canon(c))}

    def queue(self):
        self.up()
        return [k for k, j in self.jobs.items() if j["end"] > self.w.t] + (["someone"] if self.other else []), []

    def submit(self, wf, pid):
        self.up()
        if self.fail == "reject":
            raise Rejected("KSampler")
        m = wf["1"]["inputs"]["ckpt_name"]
        secs = (0 if m == self.loaded else 20) + self.rate * K.units(wf)
        bad = "oom" if self.need.get(m, 0) * GB > self.vram else self.fail
        self.count += 1
        self.jobs[pid] = {"start": self.w.t, "end": self.w.t + (3 if bad else secs), "bad": bad}
        self.loaded = m
        return pid

    def history(self, pid):
        self.up()
        j = self.jobs.get(pid)
        if j is None or j["end"] > self.w.t:
            return None
        ms = [["execution_start", {"timestamp": j["start"] * 1000}]]
        if j["bad"]:
            ms.append(["execution_error", {"timestamp": j["end"] * 1000, "node_type": "KSampler", "exception_message": SECRET,
                                           "exception_type": "torch.OutOfMemoryError" if j["bad"] == "oom" else "ValueError"}])
            return {"status": {"status_str": "error", "completed": False, "messages": ms}, "outputs": {}}
        ms.append(["execution_success", {"timestamp": j["end"] * 1000}])
        return {"status": {"status_str": "success", "completed": True, "messages": ms}, "outputs": {"9": {"images": [{"filename": "x.png", "type": "output"}]}}}

    def stop(self, pid):
        if pid in self.jobs:
            self.jobs[pid].update(end=self.w.t, bad="x")

    def save(self, o, folder):
        self.saved += 1
        return {"name": o["filename"], "bytes": 3, "sha256": "0" * 64}


class World:
    def __init__(self, tmp, **gpus):
        self.t, self.tmp, self.box, self.updates, self.off = 1_800_000_000.0, tmp, {}, {}, set()
        self.user, self.akey, self.keys = key(), key(), {n: key() for n in gpus}
        self.gpus = {n: Gpu(self, **g) for n, g in gpus.items()}
        self.cfg = {"label": "池", "nodes": {pub(k): n for n, k in self.keys.items()}, "requesters": [pub(self.user)]}
        self.mem = Memory(str(tmp / "agent.db"))
        self.agent = Agent(self.akey, "r", self.cfg, self.mem, lambda: self.t)
        self.nodes = {n: self.node(n) for n in gpus}

    def node(self, n):
        return Node(self.keys[n], "r", {"agent": pub(self.akey), "trust": [pub(self.user)], "accepted": [], "max_secs": 3600}, self.gpus[n], str(self.tmp / n), lambda: self.t)

    def post(self, doc):
        m = json.loads(doc)
        if m["kind"] == "report":
            self.report = m["body"]
        elif m["role"] == "client":
            self.updates.setdefault(m["body"]["run"], []).append(m["body"])
        else:
            self.box.setdefault((m["to"], m["role"]), []).append(doc)

    def pump(self, actor, role):
        for n, d in actor.outbox():
            self.post(d)
            actor.sent(n)
        return [actor.handle(d) for d in self.box.pop((actor.me, role), [])]

    def run(self, secs, step=2):
        for _ in range(int(secs / step)):
            self.t += step
            for n, x in self.nodes.items():
                if n not in self.off:
                    x.step()
                    self.pump(x, "node")
            self.pump(self.agent, "agent")
            self.agent.tick()
            self.pump(self.agent, "agent")

    def submit(self, wf=None, who=None, params=None, priority=1, may_repeat=False, ttl=K.MAX_TTL, custom=()):
        k = who or self.user
        doc = C.seal(k, "wf", wf or flow(), PS, list(custom))
        m = K.make(k, "run", self.agent.me, "r", {"doc": doc, "params": params or {}, "priority": priority, "may_repeat": may_repeat}, ttl, self.t)
        self.post(C.canon(m))
        return m["id"]

    def state(self, rid):
        r = self.mem.one("SELECT * FROM run WHERE id=?", rid)
        return (r["state"], self.cfg["nodes"].get(r["node"], "")) if r else None

    def spread(self, ids):
        out = {}
        for i in ids:
            out[self.state(i)[1]] = out.get(self.state(i)[1], 0) + 1
        return out


def settle(w, ids, limit=6000):
    for _ in range(limit // 20):
        w.run(20)
        if all(w.state(i) and w.state(i)[0] in ("done", "failed", "unknown", "cancelled", "expired") for i in ids):
            return
    raise AssertionError([w.state(i) for i in ids])


def one_by_one(w, n, **kw):
    ids = []
    for _ in range(n):
        ids.append(w.submit(**kw))
        settle(w, ids[-1:])
    return ids


# ------------------------------------------------------------------ 调度与学习

def test_learns_fast_machine_and_uses_both_when_busy(tmp_path):   # CA-12-1、9
    w = World(tmp_path, fast=dict(rate=1), slow=dict(rate=4))
    w.run(30)
    one_by_one(w, 6)
    assert w.spread(one_by_one(w, 6)) == {"fast": 6}
    ids = [w.submit() for _ in range(12)]
    settle(w, ids)
    got = w.spread(ids)
    assert got["fast"] > got["slow"] > 0, got
    assert all(w.state(i)[0] == "done" for i in ids)
    n = w.updates[ids[0]][-1]
    assert n["state"] == "done" and n["outputs"][0]["name"] == "x.png"
    w.mem.db.execute("VACUUM")
    w.mem.close()
    for p in tmp_path.rglob("*"):
        if p.is_file():
            b = p.read_bytes()
            assert SECRET.encode() not in b and json.dumps(SECRET)[1:-1].encode() not in b, p


def test_warm_model_preferred_and_waits(tmp_path):   # CA-12-2
    m = S.Model({("f", "a"): (1, 9), ("f", "b"): (1, 9)}, {("M", "a"): (100, 9), ("M", "b"): (100, 9)})
    j = [S.Job("j", "f", "M", 20)]
    pol = S.DEFAULT
    p = S.plan(j, [S.Node("a", warm="M"), S.Node("b")], m, pol, 0)
    assert p["j"]["node"] == "a" and p["j"]["dispatch"]
    p = S.plan(j, [S.Node("a", warm="M", free_at=30), S.Node("b")], m, pol, 0)
    assert p["j"]["node"] == "a" and not p["j"]["dispatch"]          # 等 30 秒比换模型 100 秒快
    p = S.plan(j + [S.Job("k", "g", "", 1, t=1)], [S.Node("a", warm="M", free_at=30), S.Node("b")], m, pol, 1)
    assert p["k"] == {**p["k"], "node": "b", "dispatch": True}       # 后面的任务照常用空闲机器
    p = S.plan(j, [S.Node("a", warm="M", free_at=500), S.Node("b")], m, pol, 0)
    assert p["j"]["node"] == "b" and p["j"]["dispatch"]


def test_slowdown_moves_away_and_recovers(tmp_path):   # CA-12-3
    w = World(tmp_path, a=dict(rate=1), b=dict(rate=2))
    w.run(30)
    one_by_one(w, 8)
    assert w.spread(one_by_one(w, 2)) == {"a": 2}
    w.gpus["a"].rate = 8
    one_by_one(w, 5)
    assert w.spread(one_by_one(w, 3)) == {"b": 3}
    w.gpus["a"].rate = 1
    w.t += 86400
    w.agent.linked()
    w.run(60)
    one_by_one(w, 2)
    assert w.spread(one_by_one(w, 3)) == {"a": 3}


def test_oom_teaches_vram(tmp_path):   # CA-12-4
    w = World(tmp_path, small=dict(rate=1, vram=8, need={"a.safetensors": 12}), big=dict(rate=3, vram=24))
    w.run(30)
    ids = one_by_one(w, 5)
    assert all(w.state(i) == ("done", "big") for i in ids)
    assert w.gpus["small"].count <= 1
    other = one_by_one(w, 4, wf=flow("b.safetensors"))
    assert "small" in w.spread(other)                                # 别的任务不受影响


def test_missing_model_reports_why_then_recovers(tmp_path):
    w = World(tmp_path, a=dict(rate=1, models=("b.safetensors",)))
    w.run(30)
    i = w.submit()
    w.run(60)
    assert w.state(i)[0] == "queued" and w.updates[i][-1]["why"] == {"a": "missing_model"}
    w.gpus["a"].models.append("a.safetensors")
    w.run(400)
    assert w.state(i)[0] == "done"


def test_external_use_and_pause(tmp_path):
    w = World(tmp_path, a=dict(rate=1))
    w.gpus["a"].other = True
    w.run(30)
    i = w.submit()
    w.run(60)
    assert w.state(i)[0] == "queued" and w.report["nodes"][0]["state"] == "external"
    w.gpus["a"].other, w.nodes["a"].cfg["paused"] = False, True
    w.run(60)
    assert w.state(i)[0] == "queued" and w.updates[i][-1]["why"] == {"a": "paused"}
    w.nodes["a"].cfg["paused"] = False
    settle(w, [i])
    assert w.state(i)[0] == "done"


def test_fair_and_no_starvation():
    now = 1000
    js = [S.Job(f"x{i}", "f", "", 1, "heavy", 1, 900 + i) for i in range(3)] + [S.Job("y", "f", "", 1, "light", 1, 950)]
    assert S.order(js, S.DEFAULT, now, {"heavy": 600})[0].id == "y"
    old = S.Job("old", "f", "", 1, "z", 0, now - 700)
    assert S.order([old, S.Job("new", "f", "", 1, "q", 1, now)], S.DEFAULT, now, {})[0].id == "old"


# ------------------------------------------------------------------ 出错与断线

def test_lost_machine_builtin_reruns(tmp_path):   # CA-12-5
    w = World(tmp_path, a=dict(rate=5), b=dict(rate=6))
    w.run(30)
    i = w.submit()
    w.run(20)
    st, n = w.state(i)
    assert st == "running"
    w.off.add(n)
    w.run(600)
    assert w.state(i)[0] == "done" and w.state(i)[1] != n
    assert w.gpus["a"].count == w.gpus["b"].count == 1


def test_lost_machine_third_party_is_unknown_then_late_result(tmp_path):   # CA-12-5
    cls = sorted(C.CORE) + ["PaidApi"]
    w = World(tmp_path, a=dict(rate=5, classes=cls), b=dict(rate=6, classes=cls))
    wf, cust = flow(extra="PaidApi"), [{"repo": "https://github.com/x/y", "commit": "a" * 40, "classes": ["PaidApi"]}]
    w.run(30)
    i = w.submit(wf, custom=cust)
    w.run(20)
    n = w.state(i)[1]
    w.off.add(n)
    w.run(400)
    assert w.state(i)[0] == "unknown" and w.gpus["a"].count + w.gpus["b"].count == 1
    w.off.clear()
    w.run(60)
    assert w.state(i) == ("done", n) and w.gpus["a"].count + w.gpus["b"].count == 1


def test_our_own_link_down_is_not_node_lost(tmp_path):
    w = World(tmp_path, a=dict(rate=5))
    w.run(30)
    i = w.submit()
    w.run(20)
    w.t += 1000                                                      # 服务器停机，谁也没收发
    w.agent.linked()
    w.run(20)
    assert w.state(i)[0] == "done" and w.gpus["a"].count == 1


def test_restarts_keep_everything(tmp_path):   # CA-12-7
    w = World(tmp_path, a=dict(rate=3))
    w.run(30)
    i = w.submit()
    w.run(20)
    j = w.submit()
    w.run(4)
    assert w.state(i)[0] == "running" and w.state(j)[0] == "queued"
    w.mem.close(), w.nodes["a"].db.close()
    w.mem = Memory(str(tmp_path / "agent.db"))
    w.agent = Agent(w.akey, "r", w.cfg, w.mem, lambda: w.t)
    w.nodes["a"] = w.node("a")
    settle(w, [i, j])
    assert w.state(i)[0] == w.state(j)[0] == "done" and w.gpus["a"].count == 2


def test_comfy_crash_cools_down(tmp_path):
    w = World(tmp_path, a=dict(rate=5))
    w.run(30)
    i = w.submit()
    w.run(20)
    w.gpus["a"].dead = True
    w.run(100)
    w.gpus["a"].dead, w.gpus["a"].jobs = False, {}
    settle(w, [i])
    assert w.state(i)[0] in ("done", "failed")
    assert w.mem.one("SELECT ok FROM node")["ok"] < 0.95 or w.state(i)[0] == "done"


def test_bad_workflow_stops_after_all_machines(tmp_path):
    w = World(tmp_path, a=dict(rate=1), b=dict(rate=1))
    for g in w.gpus.values():
        g.fail = "error"
    w.run(30)
    i = w.submit()
    settle(w, [i])
    u = w.updates[i][-1]
    assert u["state"] == "failed" and u["code"] == "node_error" and u["class"] == "KSampler" and SECRET not in json.dumps(u, ensure_ascii=False)
    assert w.gpus["a"].count + w.gpus["b"].count == 2


def test_cancel_and_expire(tmp_path):
    w = World(tmp_path, a=dict(rate=9))
    w.run(30)
    i, j, k = w.submit(), w.submit(), w.submit(ttl=60)
    w.run(20)
    for x in (i, j):
        w.post(C.canon(K.make(w.user, "cancel", w.agent.me, "r", {"run": x}, now=w.t)))
    w.run(30)
    assert w.state(i)[0] == w.state(j)[0] == "cancelled"
    settle(w, [k])
    assert w.mem.one("SELECT COUNT(*) FROM run WHERE body IS NOT NULL")[0] == 0


def test_upload_queue_resumes_and_keeps_failures(tmp_path):   # CA-13
    w = World(tmp_path, a=dict(rate=1))
    n, run = w.nodes["a"], "ab" * 16
    d = tmp_path / "a" / "results" / run
    d.mkdir(parents=True)
    body = os.urandom(K.CHUNK + 5)
    (d / "x.png").write_bytes(body), (d / "y.png").write_bytes(b"y")
    for name, b in (("x.png", body), ("y.png", b"y")):
        n.db.execute("INSERT INTO up VALUES (?,?,?,?,?,?,0)", (run, C.sha(b), name, len(b), "wait", w.t))
    p = n.next_put()
    assert p["off"] == 0 and len(p["data"]) == K.CHUNK
    n.put_ok(p, {"have": K.CHUNK})
    assert n.next_put()["data"] == body[K.CHUNK:]
    n.db.close()
    n = w.nodes["a"] = w.node("a")                                   # 重启：从头问一次，服务器告诉它接到哪
    p = n.next_put()
    assert p["off"] == 0
    n.put_ok(p, {"have": K.CHUNK})
    n.put_ok(n.next_put(), {"done": True})
    p = n.next_put()
    assert p["name"] == "y.png" and d.exists()
    n.put_bad(p, "full")
    assert n.next_put() is None
    w.t += 601
    p = n.next_put()
    n.put_bad(p, "too_big")
    assert n.next_put() is None and (d / "y.png").exists()           # 传不上去的留在本机


# ------------------------------------------------------------------ 信任

def test_rejects_strangers_tampering_replay(tmp_path):   # CA-12-6
    w = World(tmp_path, a=dict(rate=1))
    w.run(30)
    eve = key()
    r = w.submit(who=eve)
    w.run(10)
    assert w.state(r) is None and w.updates[r][-1]["code"] == "untrusted"
    ok = K.make(w.user, "run", w.agent.me, "r", {"doc": C.seal(w.user, "wf", flow(), PS, []), "params": {"steps": 5}, "priority": 1, "may_repeat": False}, 600, w.t)
    bad = json.loads(C.canon(ok))
    bad["body"]["params"]["steps"] = 99
    h = w.agent.handle
    assert h(C.canon(bad)) == "bad_signature"
    assert h(C.canon({**ok, "region": "other"})) == "bad_signature"
    assert h(C.canon(ok)) == "ok" and h(C.canon(ok)) == "seen"
    assert h(C.canon(K.make(w.user, "run", pub(eve), "r", ok["body"], now=w.t))) == "wrong_target"
    assert h(C.canon(K.make(w.user, "run", w.agent.me, "r", ok["body"], 60, w.t - 100))) == "expired"
    # 节点：不听别人的；调度端也造不出名单外的请求；同一次不跑两遍
    n = w.nodes["a"]
    send = lambda k, req, att=1: n.handle(C.canon(K.make(k, "start", n.me, "r", {"request": req, "attempt": att, "before": w.t + 60}, 90, w.t)))
    assert send(eve, ok) == "untrusted"
    forged = K.make(w.akey, "run", w.agent.me, "r", ok["body"], now=w.t)
    assert send(w.akey, forged) == "untrusted" and send(w.akey, bad, 1) == "bad_signature"
    assert w.gpus["a"].count == 0
    assert send(w.akey, ok) == "ok" and send(w.akey, ok) == "seen" and w.gpus["a"].count == 1


def test_params_and_risk(tmp_path):
    w = World(tmp_path, a=dict(rate=1, classes=sorted(C.CORE) + ["Odd"], models=("a.safetensors", "a.ckpt")))
    w.run(30)
    for ps in ({"steps": 101}, {"steps": True}, {"nope": 1}):
        i = w.submit(params=ps)
        w.run(4)
        assert w.updates[i][-1]["code"] == "bad_param"
    wf = flow("a.ckpt")
    i = w.submit(wf)
    settle(w, [i])
    assert w.updates[i][-1]["code"] == "risk" and w.gpus["a"].count == 0
    w.nodes["a"].cfg["accepted"] = [C.state_hash(wf, PS)]
    i = w.submit(wf)
    settle(w, [i])
    assert w.state(i)[0] == "done"


def test_comfy_url_local_only():
    for u in ("http://10.0.0.2:8188", "https://127.0.0.1", "http://127.0.0.1:1/x", "http://127.0.0.1@evil.com", "file:///x"):
        with pytest.raises(ValueError):
            Comfy(u)


# ------------------------------------------------------------------ 记忆与自我调整

def filled(tmp=None):
    mem = Memory()
    for p in "ab":
        mem.node_seen(p, {"gpu": p}, 0)
    return mem


def rec(mem, i, node="a", outcome="ok", secs=20, t=None, **kw):
    t = i * 30.0 if t is None else t
    return mem.record(**{**dict(id=f"r{i}", attempt=1, t0=t, family="f", models="M", node=node, units=20, warm=True, secs=secs, predicted=20, outcome=outcome, vram=GB, now=t + secs), **kw})


def test_memory_hardware_change_export(tmp_path):
    mem = filled()
    for i in range(5):
        assert rec(mem, i)
    assert not rec(mem, 0)                                            # 重复上报只算一次
    assert mem.model(200).rate["f", "a"] == (pytest.approx(1), 5)
    assert mem.node_seen("a", {"gpu": "new"}, 200) == 2
    assert mem.model(200).rate["f", "a"][1] == 0
    rec(mem, 9, secs=60)
    assert mem.model(400).rate["f", "a"] == (pytest.approx(3), 1)     # 换了显卡，新数据直接取代
    x = json.loads(json.dumps(mem.export()))
    m2 = Memory()
    m2.load(x)
    assert m2.export() == mem.export()
    x["policy"][0]["x"] = '{"explore": 9}'
    with pytest.raises(ValueError):
        m2.load(x)
    assert m2.export() == mem.export()
    m2.forget("a")
    assert ("f", "a") not in m2.model(400).rate


def test_infra_cooldown_and_reliability():
    mem = filled()
    rec(mem, 1, outcome="infra", t=0, secs=1)
    rec(mem, 2, outcome="lost", t=100, secs=1)
    n = mem.one("SELECT * FROM node WHERE pk='a'")
    assert n["until"] == 101 + 120 and n["ok"] < 0.8
    m = mem.model(1000)
    m.rate = {("f", "a"): (1, 9), ("f", "b"): (1.1, 9)}
    assert S.plan([S.Job("j", "f", "", 20)], [S.Node("a"), S.Node("b")], m, S.DEFAULT, 0)["j"]["node"] == "b"


def test_policy_rolls_back(tmp_path):   # CA-12-8
    mem = filled()
    for i in range(20):
        rec(mem, i)
    mem.adopt({**S.DEFAULT, "explore": 0.6}, "advisor", "", 1000)
    for i in range(20, 40):
        rec(mem, i, t=2000 + i, now=2000 + i + 60)                    # 总时间变成执行时间的 3 倍
    assert mem.rollback_if_worse(5000)
    p = mem.policy()
    assert p["source"] == "rollback" and p["x"] == S.DEFAULT and not mem.rollback_if_worse(5001)


def test_advisor_is_bounded(tmp_path):   # CA-12-8
    mem = filled()
    for i in range(30):
        rec(mem, i, node="ab"[i % 2], secs=20 + 20 * (i % 2))
    ns = [S.Node("a", vram=8 * GB), S.Node("b", vram=8 * GB)]
    data, N, F = T.digest(mem, ns, 2000)
    assert '"a"' not in json.dumps(data["nodes"]) and "r1" not in json.dumps(data)
    before = mem.policy()
    for bad in (None, [], "x", {"policy": {"explore": 5}}, {"policy": {"trust": 1}}, {"policy": {"risk": "1"}}, {"policy": [1]}, {"avoid": [{"family": "f0", "node": "n0", "hours": 99}]},
                {"avoid": [{"family": "f9", "node": "n0", "hours": 1}]}, {"avoid": [{"family": ["f0"], "node": {}, "hours": 1}]}, {"avoid": 3}):
        assert T.advise(mem, ns, bad, N, F, 2000) == [], bad
    assert mem.policy() == before
    both = {"avoid": [{"family": "f0", "node": "n0", "hours": 2}, {"family": "f0", "node": "n1", "hours": 2}]}
    assert T.advise(mem, ns, both, N, F, 2000) == ["avoid"]           # 不能让一类任务没机器可用
    assert mem.model(2000 + 7201).avoid == {}
    with pytest.raises(ValueError):
        T.ask({"url": "http://example.com/v1", "model": "m", "key_file": os.devnull}, {})


def test_tune_adopts_only_if_replay_is_better():
    mem, rng = filled(), random.Random(3)
    for i in range(60):
        rec(mem, i, node="ab"[i % 2], secs=20 * (1 + 2 * (i % 2)), t=i * 12.0 + rng.random())
    ns = [S.Node("a"), S.Node("b")]
    jobs, m = T._replay(mem, ns), mem.model(9999)
    was = S.simulate(jobs, ns, m, m, mem.policy()["x"])
    T.tune(mem, ns, 9999)
    assert S.simulate(jobs, ns, m, m, mem.policy()["x"]) <= was
    assert T.due(mem, 9999) and not T.due(mem, 10000)


def test_adaptive_beats_round_robin():
    """两快一慢、两种模型：学过之后的平均完成时间明显好于轮流派。"""
    truth = S.Model({("f", "a"): (1, 9), ("f", "b"): (1.2, 9), ("f", "c"): (6, 9)}, {(k, n): (40, 9) for k in "MN" for n in "abc"})
    rng, t, jobs = random.Random(5), 0, []
    for i in range(80):
        t += rng.expovariate(1 / 25)
        jobs.append(S.Job(f"{i:03}", "f", "MN"[rng.random() < 0.4], 20, t=t))
    ns = [S.Node(k) for k in "abc"]
    free, warm, total = dict.fromkeys("abc", 0), dict.fromkeys("abc", ""), 0
    for i, j in enumerate(jobs):
        k = "abc"[i % 3]
        ld, run, _ = truth.predict(j, k, warm[k] == j.models_key)
        free[k] = max(free[k], j.t) + ld + run
        warm[k], total = j.models_key, total + free[k] - j.t
    assert S.simulate(jobs, ns, truth, truth, S.DEFAULT) < total / 80 * 0.6


def test_command_line(tmp_path, monkeypatch, capsys):
    import subprocess
    from pbcompute.__main__ import main, only_one
    monkeypatch.setenv("PB_HOME", str(tmp_path / "home"))
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    go = lambda *a: main(["--repo", str(repo), *a])
    go("id")
    me = capsys.readouterr().out.strip()
    assert C.HASH.fullmatch(me)
    go("agent", "--setup", "--allow", me, "--node", me + "=一号")
    assert json.loads(capsys.readouterr().out) == {"label": "算力", "nodes": {me: "一号"}, "requesters": [me]}
    with pytest.raises(SystemExit):
        go("agent", "--setup", "--node", "f" * 64 + "=一号")
    with pytest.raises(SystemExit):
        go("node", "--setup")
    go("node", "--setup", "--agent", me)
    assert json.loads(capsys.readouterr().out)["trust"] == []        # 默认谁也不信
    go("pause"), go("accept", "a" * 64)
    go("node", "--setup", "--trust", me)
    c = json.loads(capsys.readouterr().out)
    assert c["paused"] and c["accepted"] == ["a" * 64] and c["trust"] == [me]
    out = str(tmp_path / "m.json")
    go("memory", "export", out), go("memory", "import", out), go("memory", "forget", me), go("memory")
    assert json.loads(capsys.readouterr().out)["episodes"] == 0
    home = str(repo / ".git" / "pb" / "compute")
    lock = only_one(home, "agent")
    with pytest.raises(SystemExit):
        go("memory", "import", out)
    lock.close()

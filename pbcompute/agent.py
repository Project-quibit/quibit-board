# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""调度端（CA-1 至 CA-5）。handle 收信、tick 决策，都只写本机库和发件箱；收发在 link.py。"""

from __future__ import annotations

import json
import time

from pbcore import comfy as C, compute as K
from . import sched as S, tune as T

ONLINE, LOST, START, MAX_EXEC, MAX_QUEUE, MAX_EACH = 90, 180, 90, 3, 200, 30
FINAL = ("done", "failed", "unknown", "cancelled", "expired")
OUTCOME = {"oom": "oom", "missing_node": "missing", "missing_model": "missing", "node_error": "error", "comfy_down": "infra", "timeout": "infra"}
AGAIN = ("late", "occupied", "paused")          # 没开始，原样重排
_num = lambda x, hi=1e9: float(x) if type(x) in (int, float) and 0 <= x <= hi else 0.0
_str = lambda x, n=80: x[:n] if isinstance(x, str) else ""


class Agent:
    def __init__(self, priv, region, cfg, mem, now=time.time):
        """cfg：{label, nodes: {公钥: 名字}, requesters: [公钥], advisor?}。"""
        self.priv, self.region, self.cfg, self.mem, self.now = priv, region, cfg, mem, now
        self.me = K.O.pub_bytes(priv).hex()
        self.beats, self.up, self.asked, self.reported, self.caps = {}, now(), {}, (0, ""), {}
        for r in mem.q("SELECT k, v FROM kv WHERE k LIKE 'cap:%'"):
            self.caps[r["k"][4:]] = self._cap(json.loads(r["v"]))

    # -------------------------------------------------------------- 发件箱

    def send(self, kind, to, body, ttl=K.MAX_TTL):
        m = K.make(self.priv, kind, to, self.region, body, ttl, self.now())
        self.mem.db.execute("INSERT INTO outbox(doc,exp) VALUES (?,?)", (C.canon(m), m["exp"]))

    def outbox(self) -> list:
        self.mem.db.execute("DELETE FROM outbox WHERE exp<?", (self.now(),))
        return [(r["n"], r["doc"]) for r in self.mem.q("SELECT * FROM outbox ORDER BY n LIMIT 50")]

    def sent(self, n):
        self.mem.db.execute("DELETE FROM outbox WHERE n=?", (n,))

    def linked(self):
        """（重新）连上服务器：断线期间收不到心跳，不能算机器失联。"""
        self.up = self.now()

    # -------------------------------------------------------------- 收信

    def handle(self, text) -> str:
        """处理一封信，返回结果代码（仅供日志和测试）。坏信丢弃，不影响别的。"""
        now = self.now()
        try:
            m = K.opened(K.loads(text), to=self.me, region=self.region, now=now)
        except C.ComfyError as e:
            return str(e)
        k, who = m["kind"], m["from"]
        if k in ("hello", "beat") and who not in self.cfg["nodes"] or k in ("run", "cancel") and who not in self.cfg["requesters"]:
            if k == "run":
                self.send("update", who, {"run": m["id"], "state": "failed", "code": "untrusted"})
            return "untrusted"
        with self.mem.tx():
            if k != "beat":
                if not self.mem.db.execute("INSERT OR IGNORE INTO seen VALUES (?,?)", (m["id"], m["exp"])).rowcount:
                    return "seen"
            return getattr(self, "_" + k)(m, who, now) or "ok"

    def _run(self, m, who, now):
        n = self.mem.q("SELECT who FROM run WHERE state NOT IN ('done','failed','unknown','cancelled','expired')")
        try:
            if len(n) >= MAX_QUEUE or sum(r["who"] == who for r in n) >= MAX_EACH:
                raise C.ComfyError("queue_full")
            p = K.prepare(m)
        except C.ComfyError as e:
            self.send("update", who, {"run": m["id"], "state": "failed", "code": str(e)})
            return str(e)
        info = {k: p[k] for k in ("family", "models_key", "units", "classes", "models", "repeatable")}
        info.update(priority=m["body"]["priority"], tried=[], execs=0)
        self.mem.db.execute("INSERT INTO run VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (m["id"], who, p["name"], now, m["exp"], "queued", 0, "", 0, 0, C.canon(m), json.dumps(info), now))
        self._tell(m["id"])

    def _cancel(self, m, who, now):
        r = self._row(_str(m["body"].get("run"), 32))
        if r is None or r["who"] != who or r["state"] in FINAL:
            return "not_found"
        if r["state"] == "queued":
            self._set(r, "cancelled")
        else:
            self.send("stop", r["node"], {"run": r["id"]}, 3600)
            r["info"]["stop"] = True
            self._set(r, r["state"])

    def _cap(self, b):
        strs = lambda x: frozenset(s for s in x[:20000] if isinstance(s, str)) if isinstance(x, list) else frozenset()
        return {"hash": _str(b.get("hash"), 64), "classes": strs(b.get("classes")), "models": strs(b.get("models")),
                "gpu": _str(b.get("gpu")), "vram": _num(b.get("vram"), 1 << 50), "comfy": _str(b.get("comfy"), 40)}

    def _hello(self, m, who, now):
        c, old = self._cap(m["body"]), self.caps.get(who)
        self.mem.node_seen(who, {"gpu": c["gpu"], "vram": c["vram"], "comfy": c["comfy"]}, now)
        if old and old["hash"] != c["hash"]:
            self.mem.caps_changed(who)
            for r in self._rows("queued"):      # 能力变了，之前因此跳过的可以再试
                if who in r["info"]["tried"]:
                    r["info"]["tried"].remove(who)
                    self._set(r, "queued", tell=False)
        self.caps[who] = c
        self.mem.db.execute("INSERT OR REPLACE INTO kv VALUES (?,?)", ("cap:" + who, json.dumps(m["body"])))

    def _beat(self, m, who, now):
        b, old = m["body"], self.beats.get(who)
        if old and m["t"] <= old["t"]:
            return "old"
        runs = {}
        for x in (b["runs"] if isinstance(b.get("runs"), list) else [])[:50]:
            if isinstance(x, dict) and isinstance(x.get("run"), str) and type(x.get("attempt")) is int:
                runs[x["run"], x["attempt"]] = x
        self.beats[who] = {"at": now, "t": m["t"], "skew": now - m["t"], "cap": _str(b.get("cap"), 64), "warm": _str(b.get("warm"), 16),
                           "paused": b.get("paused") is True, "down": b.get("down") is True, "external": b.get("external") is True, "runs": set(runs)}
        for (rid, att), x in runs.items():
            self._ledger(who, rid, att, x, now)

    # -------------------------------------------------------------- 运行状态

    def _row(self, rid):
        r = self.mem.one("SELECT * FROM run WHERE id=?", rid)
        return {**dict(r), "info": json.loads(r["info"])} if r else None

    def _rows(self, *states):
        return [{**dict(r), "info": json.loads(r["info"])} for r in self.mem.q(f"SELECT * FROM run WHERE state IN ({','.join('?' * len(states))}) ORDER BY t", *states)]

    def _set(self, r, state, tell=True, **kw):
        r.update(kw, state=state, updated=self.now())
        if state in FINAL:
            r["body"] = None                    # CA-6-2：结束就删原文
        self.mem.db.execute("UPDATE run SET state=?, attempt=?, node=?, sent=?, due=?, body=?, info=?, updated=? WHERE id=?",
                            (state, r["attempt"], r["node"], r["sent"], r["due"], r["body"], json.dumps(r["info"]), r["updated"], r["id"]))
        if tell:
            self._tell(r["id"])

    def _tell(self, rid):
        r = self._row(rid)
        i = r["info"]
        self.send("update", r["who"], {"run": rid, "state": r["state"], "t": self.now(), "node": self.cfg["nodes"].get(r["node"], "") if r["state"] != "queued" else "",
                                       **{k: i[k] for k in ("eta", "why", "code", "class", "secs", "outputs", "execs") if i.get(k)}})

    def _ledger(self, pk, rid, att, x, now):
        """节点台账里的一条。同一条会反复收到，只处理有变化的。"""
        r, st = self._row(rid), x.get("state")
        if r is None:
            return
        mine = r["attempt"] == att and r["node"] == pk and r["state"] in ("sent", "running", "unknown")
        late = r["state"] == "queued" and st == "done" and pk in r["info"]["tried"]   # 以为失联、其实做完了
        if not (mine or late):
            return
        i = r["info"]
        if st == "running":
            if r["state"] != "running":
                if r["state"] == "sent":
                    i["execs"] += 1
                self._set(r, "running")
            return
        if st not in ("done", "failed", "refused", "unknown") or r["state"] == "unknown" and st != "done":
            return
        code, secs, warm = _str(x.get("code"), 40), _num(x.get("secs"), 1e7), x.get("warm") is True
        if r["state"] == "sent" and st in ("done", "failed", "unknown"):
            i["execs"] += 1
        learn = lambda outcome: self.mem.record(id=rid, attempt=att, t0=r["t"], family=i["family"], models=i["models_key"], node=pk, units=i["units"], warm=warm,
                                                secs=secs, predicted=i.get("pred", 0), outcome=outcome, code=code, cls=_str(x.get("class")),
                                                vram=self.caps.get(pk, {}).get("vram", 0), now=now)
        if st == "done":
            outs = [{"name": _str(o.get("name"), 200), "bytes": int(_num(o.get("bytes"), 1 << 50)), "sha256": _str(o.get("sha256"), 64)}
                    for o in (x["outputs"] if isinstance(x.get("outputs"), list) else [])[:100] if isinstance(o, dict)]
            learn("ok")
            i.update(secs=round(secs, 1), outputs=outs)
            i.pop("code", None)
            return self._set(r, "done", node=pk)
        if code == "cancelled" or i.get("stop"):
            return self._set(r, "cancelled")
        i.update(code=code or "failed")
        if x.get("class"):
            i["class"] = _str(x["class"])
        if st == "refused" and code in AGAIN:
            i.pop("code")
            return self._set(r, "queued", tell=False)
        if st == "unknown":
            return self._gone(r, now)
        if code in OUTCOME:
            learn(OUTCOME[code])
        if OUTCOME.get(code) != "infra" and pk not in i["tried"]:
            i["tried"].append(pk)
        if st == "failed" and (not i["repeatable"] or i["execs"] >= MAX_EXEC):
            return self._set(r, "failed")
        self._set(r, "queued", tell=False)

    def _gone(self, r, now, episode=True):
        """执行中失联（CA-5）。"""
        i = r["info"]
        if episode:
            self.mem.record(id=r["id"], attempt=r["attempt"], t0=r["t"], family=i["family"], models=i["models_key"], node=r["node"], units=i["units"], warm=False,
                            secs=max(now - r["sent"], 0), predicted=i.get("pred", 0), outcome="lost", now=now)
        i["code"] = "lost"
        if i.get("stop"):
            return self._set(r, "unknown")
        if i["repeatable"] and i["execs"] < MAX_EXEC:
            if r["node"] not in i["tried"]:
                i["tried"].append(r["node"])
            return self._set(r, "queued", tell=False)
        self._set(r, "unknown")

    # -------------------------------------------------------------- 决策

    def silent(self, pk, now) -> float:
        b = self.beats.get(pk)
        return now - max(b["at"] if b else 0, self.up)

    def state_of(self, pk, now) -> str:
        b, c = self.beats.get(pk), self.caps.get(pk)
        n = self.mem.one("SELECT until FROM node WHERE pk=?", pk)
        if b is None or now - b["at"] > ONLINE:
            return "offline"
        if abs(b["skew"]) > K.SKEW:
            return "clock"
        if c is None or n is None or c["hash"] != b["cap"]:
            return "no_caps"
        return "paused" if b["paused"] else "comfy_down" if b["down"] else "cooldown" if n["until"] > now else ""

    def nodes(self, now) -> list:
        out, busy = [], {r["node"]: r for r in self._rows("sent", "running")}
        for pk in self.cfg["nodes"]:
            c, b, st = self.caps.get(pk) or self._cap({}), self.beats.get(pk), self.state_of(pk, now)
            if st == "no_caps" and now - self.asked.get(pk, -1e9) > 60:
                self.asked[pk] = now
                self.send("ask", pk, {}, 120)
            free = max(busy[pk]["info"].get("eta", 0), now + 5) if pk in busy else now + 120 if b and b["external"] else 0
            out.append(S.Node(pk, c["classes"], c["models"], c["vram"], free, busy[pk]["info"]["models_key"] if pk in busy else b["warm"] if b else "", st))
        return out

    def tick(self):
        now = self.now()
        with self.mem.tx():
            self.mem.db.execute("DELETE FROM seen WHERE exp<?", (now,))
            self.mem.db.execute("DELETE FROM run WHERE updated<? AND state IN ('done','failed','unknown','cancelled','expired')", (now - 7 * 86400,))
            for r in self._rows("sent", "running"):
                b, gone = self.beats.get(r["node"]), self.silent(r["node"], now) > LOST
                listed = b and (r["id"], r["attempt"]) in b["runs"]
                if r["node"] not in self.cfg["nodes"]:
                    self._gone(r, now, False)
                elif r["state"] == "sent" and now > r["due"] and b and b["t"] > r["due"] + 5 and not listed:
                    self._set(r, "queued", tell=False)   # 节点说没收过：没有执行
                elif gone and now > r["due"] + LOST or r["state"] == "running" and b and b["t"] > r["updated"] + LOST and not listed:
                    if r["state"] == "sent":
                        r["info"]["execs"] += 1
                    self._gone(r, now)
            self._dispatch(now)
        self._report(now)

    def _dispatch(self, now):
        rows, live = {}, set(self.cfg["nodes"])
        for r in self._rows("queued"):
            if r["exp"] - 5 < now:
                r["info"]["code"] = "expired"
                self._set(r, "expired")
            elif r["who"] not in self.cfg["requesters"]:
                r["info"]["code"] = "untrusted"
                self._set(r, "failed")
            elif live and live <= set(r["info"]["tried"]):
                self._set(r, "failed")          # 每台都试过了，code 是最后一次的原因
            else:
                rows[r["id"]] = r
        if not rows:
            return
        nodes, m, pol = self.nodes(now), self.mem.model(now), self.mem.policy()["x"]
        used = {}
        for r in self.mem.q("SELECT who, info FROM run WHERE updated>? AND state='done'", now - 3600):
            used[r["who"]] = used.get(r["who"], 0) + json.loads(r["info"]).get("secs", 0)
        jobs = [S.Job(r["id"], i["family"], i["models_key"], i["units"], r["who"], i["priority"], r["t"], tuple(i["classes"]), tuple(i["models"]), frozenset(i["tried"]))
                for r in rows.values() for i in (r["info"],)]
        by = {n.pk: n for n in nodes}
        for rid, d in S.plan(jobs, nodes, m, pol, now, used).items():
            r = rows[rid]
            i = r["info"]
            why = {self.cfg["nodes"][k]: v for k, v in d["why"].items()} if d["node"] is None else {}
            if d["dispatch"]:
                i.update(eta=round(d["eta"]), pred=round(d["eta"] - now, 1), why={})
                left = min(START, r["exp"] - now)
                self._set(r, "sent", attempt=r["attempt"] + 1, node=d["node"], sent=now, due=now + left)
                self.send("start", d["node"], {"request": json.loads(r["body"]), "attempt": r["attempt"], "before": now + left}, left)
                by[d["node"]].free_at = d["eta"]
            elif why != i.get("why", {}):
                i["why"] = why
                self._set(r, "queued")

    def busy(self) -> bool:
        return bool(self.mem.one("SELECT 1 FROM run WHERE state IN ('queued','sent','running') LIMIT 1"))

    def _report(self, now):
        run = {r["node"] for r in self._rows("sent", "running")}
        name, nodes = self.cfg["nodes"], []
        for pk in name:
            c, b = self.caps.get(pk) or self._cap({}), self.beats.get(pk)
            st = self.state_of(pk, now) or ("busy" if pk in run else "external" if b["external"] else "idle")
            nodes.append({"label": name[pk], "gpu": c["gpu"], "vram_gb": round(c["vram"] / 2**30), "state": st})
        runs = [{"id": r["id"][:8], "name": r["name"], "state": r["state"], "node": name.get(r["node"], ""), "t": round(r["t"]), "secs": json.loads(r["info"]).get("secs", 0)}
                for r in self.mem.q("SELECT * FROM run ORDER BY t DESC LIMIT 20")]
        body = {"label": self.cfg.get("label", ""), "nodes": nodes, "runs": runs, "queue": self.mem.one("SELECT COUNT(*) FROM run WHERE state='queued'")[0]}
        t, last = self.reported
        text = C.canon(body)
        if now - t >= (10 if text != last else 120):
            self.reported = (now, text)
            self.send("report", self.me, body)

    # -------------------------------------------------------------- 自我调整

    def think(self, ask=T.ask):
        """CA-7、CA-8。返回要在别的线程里做的参谋提问，没有就返回 None。"""
        now = self.now()
        if not T.due(self.mem, now):
            return None
        nodes = self.nodes(now)
        T.tune(self.mem, nodes, now)
        cfg = self.cfg.get("advisor")
        if not cfg:
            return None
        data, N, F = T.digest(self.mem, nodes, now)
        return lambda: ask(cfg, data), lambda reply: T.advise(self.mem, self.nodes(self.now()), reply, N, F, self.now())

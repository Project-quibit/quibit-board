# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""节点端（CA-5、CA-9）：验签、核对、记台账、调用本机 ComfyUI。一次只跑一个。"""

from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid

from pbcore import comfy as C, compute as K
from .comfyapi import Down, Rejected

BEAT, CAPS, KEEP = 20, 300, 86400
SCHEMA = """
CREATE TABLE IF NOT EXISTS run(run TEXT, attempt INTEGER, state TEXT, t REAL, pid TEXT, models TEXT, warm INTEGER, x TEXT, PRIMARY KEY(run, attempt));
CREATE TABLE IF NOT EXISTS stopped(run TEXT PRIMARY KEY, t REAL);
CREATE TABLE IF NOT EXISTS outbox(n INTEGER PRIMARY KEY, doc TEXT, exp REAL);
"""


class Node:
    def __init__(self, priv, region, cfg, api, home, now=time.time):
        """cfg：{agent, trust: [公钥] 或 "agent", accepted: [状态哈希], paused, max_secs}。"""
        self.priv, self.region, self.cfg, self.api, self.home, self.now = priv, region, cfg, api, home, now
        self.me = K.O.pub_bytes(priv).hex()
        os.makedirs(home, exist_ok=True)
        self.db = sqlite3.connect(os.path.join(home, "node.db"), isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("PRAGMA journal_mode=WAL;PRAGMA synchronous=FULL;" + SCHEMA)
        self.cap, self.cap_at, self.beat_at, self.warm, self.external, self.dirty, self.missed = None, -1e9, -1e9, "", False, True, 0

    # -------------------------------------------------------------- 台账和发件箱

    def _put(self, run, attempt, state, **x):
        self.db.execute("UPDATE run SET state=?, x=? WHERE run=? AND attempt=?", (state, json.dumps(x), run, attempt))
        self.dirty = True

    def current(self):
        return self.db.execute("SELECT * FROM run WHERE state IN ('starting','running') ORDER BY t LIMIT 1").fetchone()

    def send(self, kind, body, ttl):
        m = K.make(self.priv, kind, self.cfg["agent"], self.region, body, ttl, self.now())
        self.db.execute("DELETE FROM outbox WHERE exp<?", (self.now(),))
        self.db.execute("INSERT INTO outbox(doc,exp) VALUES (?,?)", (C.canon(m), m["exp"]))

    def outbox(self):
        return [(r["n"], r["doc"]) for r in self.db.execute("SELECT * FROM outbox WHERE exp>=? ORDER BY n", (self.now(),)).fetchall()]

    def sent(self, n):
        self.db.execute("DELETE FROM outbox WHERE n=?", (n,))

    def linked(self):
        self.dirty = True

    def busy(self):
        return self.current() is not None

    # -------------------------------------------------------------- 收信

    def handle(self, text) -> str:
        now = self.now()
        try:
            m = K.opened(K.loads(text), to=self.me, region=self.region, now=now)
        except C.ComfyError as e:
            return str(e)
        if m["from"] != self.cfg["agent"] or m["role"] != "node":
            return "untrusted"
        if m["kind"] == "ask":
            self.cap_at, self.cap = -1e9, None
        elif m["kind"] == "stop":
            self._stop(m["body"].get("run"), now)
        else:
            return self._start(m["body"], now)
        return "ok"

    def _stop(self, run, now):
        if not isinstance(run, str) or not K.ID.fullmatch(run):
            return
        self.db.execute("INSERT OR IGNORE INTO stopped VALUES (?,?)", (run, now))
        r = self.current()
        if r and r["run"] == run and r["pid"]:
            try:
                self.api.stop(r["pid"])
            except Down:
                pass

    def _start(self, b, now) -> str:
        """拒收和执行都写进台账；同一次派发重复送达时什么也不做。"""
        req, att, before = b.get("request"), b.get("attempt"), b.get("before")
        if not isinstance(req, dict) or type(att) is not int or type(before) not in (int, float):
            return "bad_request"
        try:
            K.opened(req, kind="run", to=self.cfg["agent"], region=self.region, now=now)
        except C.ComfyError as e:
            return str(e)
        rid = req["id"]
        old = self.db.execute("SELECT * FROM run WHERE run=? ORDER BY attempt DESC", (rid,)).fetchall()
        if any(r["attempt"] >= att for r in old):
            return "seen"
        p, code = None, ""
        try:
            trust = self.cfg.get("trust") or []
            if trust != "agent" and req["from"] not in trust:
                raise C.ComfyError("untrusted")
            p = K.prepare(req)
            if C.having(p["findings"], "host") and p["hash"] not in (self.cfg.get("accepted") or []):
                raise C.ComfyError("risk")
            if any(r["state"] != "refused" for r in old) and not p["repeatable"]:
                raise C.ComfyError("ran_before")
            if self.db.execute("SELECT 1 FROM stopped WHERE run=?", (rid,)).fetchone():
                raise C.ComfyError("cancelled")
            if now > before:
                raise C.ComfyError("late")
            if self.cfg.get("paused"):
                raise C.ComfyError("paused")
            if self.current() or self._others():
                raise C.ComfyError("occupied")
            cap = self._caps(True)
            if set(p["classes"]) - set(cap["classes"]):
                raise C.ComfyError("missing_node")
            if set(p["models"]) - set(cap["models"]):
                raise C.ComfyError("missing_model")
        except C.ComfyError as e:
            code = str(e)
        except Down:
            code = "comfy_down"
        pid = str(uuid.uuid4())
        warm = bool(p) and (not p["models_key"] or p["models_key"] == self.warm)
        self.db.execute("INSERT INTO run VALUES (?,?,?,?,?,?,?,?)", (rid, att, "refused" if code else "starting", now, pid, p["models_key"] if p else "", int(warm), json.dumps({"code": code} if code else {})))
        self.dirty = True
        if code:
            return code
        try:                                    # 台账已落盘，才提交
            got = self.api.submit(p["workflow"], pid)
            self.db.execute("UPDATE run SET pid=? WHERE run=? AND attempt=?", (got, rid, att))
            self._put(rid, att, "running")
        except Rejected as e:
            self._put(rid, att, "refused", code="bad_prompt", **{"class": str(e)[:80]})
            return "bad_prompt"
        except Down:
            pass                                # 不知道收没收到：留在 starting，由 step 去查
        self.warm = ""
        return "ok"

    # -------------------------------------------------------------- 每一轮

    def _others(self) -> bool:
        r, (run, wait) = self.current(), self.api.queue()
        self.external = bool(set(run + wait) - {r["pid"] if r else ""})
        if self.external:
            self.warm = ""                      # 主人换过模型了
        return self.external

    def _caps(self, fresh=False) -> dict:
        if self.cap is None or self.now() - self.cap_at > (60 if fresh else CAPS):
            c = self.api.capability()
            if self.cap is None or c["hash"] != self.cap["hash"]:
                self._hello = True
            self.cap, self.cap_at = c, self.now()
        return self.cap

    _hello = False

    def step(self):
        """看一眼正在跑的，更新能力表，该发心跳就发。"""
        now = self.now()
        self.db.execute("DELETE FROM run WHERE t<? AND state NOT IN ('starting','running')", (now - KEEP - 600,))
        self.db.execute("DELETE FROM stopped WHERE t<?", (now - KEEP - 600,))
        up = True
        try:
            if r := self.current():
                self._watch(r, now)
            else:
                self._caps()
            self._others()
            self.missed = 0
        except Down:
            up = False
            self.missed += 1
            self.cap_at, self.warm = -1e9, ""
            r = self.current()
            if r and self.missed >= 5 and now - r["t"] > 60:   # ComfyUI 没了，任务多半也没了，但不能肯定
                self._put(r["run"], r["attempt"], "unknown", code="comfy_down", secs=now - r["t"])
        if self.outbox():
            return                              # 上一封还没寄出；心跳自带台账，晚一封不要紧
        if self._hello and self.cap:
            self._hello, self.dirty = False, True
            self.send("hello", self.cap, K.MAX_TTL)
        elif (self.dirty or now - self.beat_at >= BEAT) and self.cap:
            self.dirty, self.beat_at = False, now
            rows = self.db.execute("SELECT * FROM run ORDER BY t DESC LIMIT 20").fetchall()
            runs = [{"run": r["run"], "attempt": r["attempt"], "state": "running" if r["state"] == "starting" else r["state"], "warm": bool(r["warm"]), **json.loads(r["x"])} for r in rows]
            self.send("beat", {"cap": self.cap["hash"], "warm": self.warm, "paused": bool(self.cfg.get("paused")), "down": not up, "external": self.external, "runs": runs}, 90)

    def _watch(self, r, now):
        h, end = self.api.history(r["pid"]), lambda state, **x: self._put(r["run"], r["attempt"], state, **x)
        if h is None:
            run, wait = self.api.queue()
            if r["pid"] in run + wait:
                if r["state"] == "starting":
                    end("running")
                if now - r["t"] > self.cfg.get("max_secs", 3600):
                    self.api.stop(r["pid"])
                    end("failed", code="timeout", secs=now - r["t"])
                elif self.db.execute("SELECT 1 FROM stopped WHERE run=?", (r["run"],)).fetchone():
                    self.api.stop(r["pid"])
            elif now - r["t"] > 10 and self.api.history(r["pid"]) is None:   # 队列和历史里都没有
                if self.db.execute("SELECT 1 FROM stopped WHERE run=?", (r["run"],)).fetchone():
                    return end("failed", code="cancelled", secs=now - r["t"])   # 还在排队就被撤下
                end("unknown", code="not_found", secs=now - r["t"])
            return
        st = h.get("status") or {}
        ev = {k: v for k, v in (x for x in st.get("messages") or [] if isinstance(x, (list, tuple)) and len(x) == 2) if isinstance(v, dict)}
        t0, t1 = ev.get("execution_start", {}).get("timestamp"), (ev.get("execution_success") or ev.get("execution_error") or {}).get("timestamp")
        secs = (t1 - t0) / 1000 if type(t0) in (int, float) and type(t1) in (int, float) and t1 > t0 else now - r["t"]
        if st.get("status_str") == "success" or st.get("completed"):
            folder, outs = os.path.join(self.home, "results", r["run"]), []
            for n in (h.get("outputs") or {}).values():
                for v in n.values() if isinstance(n, dict) else ():
                    for o in v if isinstance(v, list) else ():
                        if isinstance(o, dict) and o.get("filename") and o.get("type") != "temp" and len(outs) < 100:
                            outs.append(self.api.save(o, folder))
            self.warm = r["models"]
            return end("done", secs=round(secs, 2), outputs=outs)
        self.warm = ""
        err = ev.get("execution_error") or {}
        if "execution_interrupted" in ev or self.db.execute("SELECT 1 FROM stopped WHERE run=?", (r["run"],)).fetchone():
            return end("failed", code="cancelled", secs=round(secs, 2))
        # 只报类别和节点类型：错误原文可能带提示词和路径（CA-9-5）
        end("failed", code="oom" if "OutOfMemory" in str(err.get("exception_type")) else "node_error", secs=round(secs, 2), **{"class": str(err.get("node_type", ""))[:80]})

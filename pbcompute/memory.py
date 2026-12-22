# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""调度端自己的记忆（CA-6）和持久队列。与六库无关；经历、统计、经验里都没有提示词、参数值和发起人。"""

from __future__ import annotations

import json
import math
import sqlite3
import time

from pbcore import comfy as C
from .sched import DEFAULT, Model, policy

ALPHA, KEEP_EP, KEEP_RUN = 0.3, 5000, 7 * 86400
DRIFT_X, DRIFT_N = math.log(2), 3
AVOID, VRAM_TTL, RETEST = 6 * 3600, 30 * 86400, 86400
SCHEMA = """
CREATE TABLE IF NOT EXISTS node(pk TEXT PRIMARY KEY, epoch INTEGER, hw TEXT, ok REAL, streak INTEGER, until REAL, first REAL, last REAL);
CREATE TABLE IF NOT EXISTS episode(n INTEGER PRIMARY KEY, id TEXT, attempt INTEGER, t0 REAL, t REAL, family TEXT, models TEXT, node TEXT, epoch INTEGER, units REAL,
  warm INTEGER, secs REAL, predicted REAL, outcome TEXT, code TEXT, class TEXT, policy INTEGER, UNIQUE(id, attempt));
CREATE TABLE IF NOT EXISTS stat(kind TEXT, key TEXT, node TEXT, epoch INTEGER, v REAL, n INTEGER, drift INTEGER, prev REAL, t REAL, PRIMARY KEY(kind, key, node));
CREATE TABLE IF NOT EXISTS lesson(n INTEGER PRIMARY KEY, kind TEXT, family TEXT, node TEXT, value REAL, status TEXT, hits INTEGER, source TEXT, born REAL, until REAL, UNIQUE(kind, family, node));
CREATE TABLE IF NOT EXISTS policy(id INTEGER PRIMARY KEY, t REAL, x TEXT, source TEXT, status TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS run(id TEXT PRIMARY KEY, who TEXT, name TEXT, t REAL, exp REAL, state TEXT, attempt INTEGER, node TEXT, sent REAL, due REAL, body TEXT, info TEXT, updated REAL);
CREATE TABLE IF NOT EXISTS outbox(n INTEGER PRIMARY KEY, doc TEXT, exp REAL);
CREATE TABLE IF NOT EXISTS seen(id TEXT PRIMARY KEY, exp REAL);
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
"""
TABLES = ("node", "episode", "stat", "lesson", "policy")   # 记忆本体；run、seen、kv 是运行状态，不搬


class Memory:
    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("PRAGMA journal_mode=WAL;PRAGMA secure_delete=ON;" + SCHEMA)
        if not self.db.execute("SELECT 1 FROM policy").fetchone():
            self.db.execute("INSERT INTO policy(t,x,source,status,note) VALUES (?,?,?,?,?)", (time.time(), json.dumps(DEFAULT), "default", "active", ""))

    def close(self):
        self.db.close()

    def tx(self):
        return _Tx(self.db)

    def q(self, sql, *a):
        return self.db.execute(sql, a).fetchall()

    def one(self, sql, *a):
        return self.db.execute(sql, a).fetchone()

    # -------------------------------------------------------------- 机器

    def node_seen(self, pk, hw: dict, now) -> int:
        """登记或更新机器；硬件变了就换新的一期（CA-6-4）。"""
        text = C.canon(hw)
        r = self.one("SELECT * FROM node WHERE pk=?", pk)
        if r is None:
            self.db.execute("INSERT INTO node VALUES (?,?,?,?,?,?,?,?)", (pk, 1, text, 0.95, 0, 0, now, now))
            return 1
        if r["hw"] == text:
            self.db.execute("UPDATE node SET last=? WHERE pk=?", (now, pk))
            return r["epoch"]
        with self.tx():
            e = r["epoch"] + 1
            self.db.execute("UPDATE node SET epoch=?, hw=?, ok=0.95, streak=0, until=0, last=? WHERE pk=?", (e, text, now, pk))
            self.db.execute("UPDATE stat SET epoch=?, n=0, drift=0, prev=NULL WHERE node=?", (e, pk))   # 旧数只当起点：样本数清零，下一次实测直接取代
            self.db.execute("DELETE FROM lesson WHERE node=?", (pk,))
        return e

    def caps_changed(self, pk):
        """能力表变了：因缺东西而避开的可以再试。"""
        self.db.execute("DELETE FROM lesson WHERE node=? AND kind='avoid' AND source='missing'", (pk,))

    # -------------------------------------------------------------- 学习

    def _learn(self, kind, key, node, epoch, x, now, weight=ALPHA):
        r = self.one("SELECT * FROM stat WHERE kind=? AND key=? AND node=?", kind, key, node)
        x = max(x, 1e-3)
        v, n, d, prev = x, 1, 0, None
        if r is not None and r["n"]:
            v, n, prev = r["v"], r["n"], r["prev"]
            if prev and abs(math.log(x / prev)) < math.log(1.5):   # 恢复到变慢以前的水平
                v, n, prev = x, 1, None
            elif abs(math.log(x / v)) > DRIFT_X:    # CA-6-3：偏离时先不混进平均；连续几次才丢掉旧的
                d = r["drift"] + 1
                if d >= DRIFT_N:
                    v, n, d, prev = x, 1, 0, v if v < x else None
            else:
                v, n = math.exp((1 - weight) * math.log(r["v"]) + weight * math.log(x)), r["n"] + 1
        self.db.execute("INSERT OR REPLACE INTO stat VALUES (?,?,?,?,?,?,?,?,?)", (kind, key, node, epoch, v, n, d, prev, now))

    def lesson(self, kind, family, node, value, source, until, now):
        r = self.one("SELECT * FROM lesson WHERE kind=? AND family=? AND node=?", kind, family, node)
        if r and kind == "min_vram":
            value = max(value, r["value"])
        self.db.execute("INSERT OR REPLACE INTO lesson(n,kind,family,node,value,status,hits,source,born,until) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (r["n"] if r else None, kind, family, node, value, "active", (r["hits"] if r else 0) + 1, source, r["born"] if r else now, until))

    def record(self, *, id, attempt, t0, family, models, node, units, warm, secs, predicted, outcome, code="", cls="", vram=0, now=None) -> bool:
        """记一次执行并学习。outcome：ok、oom、missing、error（工作流的错）、infra（机器的错）、lost。重复上报只算一次。"""
        now = time.time() if now is None else now
        n = self.one("SELECT * FROM node WHERE pk=?", node)
        if n is None:
            return False
        with self.tx():
            pol = self.one("SELECT id FROM policy WHERE status='active'")["id"]
            cur = self.db.execute("INSERT OR IGNORE INTO episode(id,attempt,t0,t,family,models,node,epoch,units,warm,secs,predicted,outcome,code,class,policy) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                  (id, attempt, t0, now, family, models, node, n["epoch"], units, int(warm), secs, predicted, outcome, code[:40], cls[:80], pol))
            if not cur.rowcount:
                return False
            if outcome == "ok":
                self._ok(family, models, node, n["epoch"], units, warm, secs, now, vram)
            elif outcome == "oom":
                self.lesson("min_vram", family, "", vram, "oom", now + VRAM_TTL, now)
            elif outcome == "missing":
                self.lesson("avoid", family, node, 1, "missing", now + 7 * 86400, now)
            elif outcome == "error":
                last = self.q("SELECT outcome FROM episode WHERE family=? AND node=? ORDER BY n DESC LIMIT 2", family, node)
                if [r["outcome"] for r in last] == ["error", "error"]:
                    self.lesson("avoid", family, node, 1, "error", now + AVOID, now)
            bad = outcome in ("infra", "lost")
            if bad or outcome == "ok":
                streak = n["streak"] + 1 if bad else 0
                self.db.execute("UPDATE node SET ok=?, streak=?, until=? WHERE pk=?",
                                (0.9 * n["ok"] + (0 if bad else 0.1), streak, now + min(60 * 2 ** (streak - 1), 3600) if bad else 0, node))
            self.db.execute("DELETE FROM episode WHERE n <= (SELECT MAX(n) FROM episode) - ?", (KEEP_EP,))
        return True

    def _ok(self, family, models, node, epoch, units, warm, secs, now, vram):
        r = self.one("SELECT * FROM stat WHERE kind='rate' AND key=? AND node=? AND n>0", family, node)
        if warm or not models:
            self._learn("rate", family, node, epoch, secs / units, now)
        elif r:                                 # 已知单位耗时：多出来的是换模型
            self._learn("load", models, node, epoch, max(secs - r["v"] * units, 0.1), now)
            if secs < 0.7 * r["v"] * units:     # 冷启动都比记的快：记的太慢了
                self._learn("rate", family, node, epoch, secs / units, now)
        else:                                   # 第一次就是冷的：先扣掉估计的换模型时间
            ld = self.model(now).load_of(models, node)
            self._learn("rate", family, node, epoch, max(secs - ld, secs * 0.3) / units, now)
            self._learn("load", models, node, epoch, min(ld, secs * 0.7), now)
        self.db.execute("DELETE FROM lesson WHERE kind='avoid' AND family=? AND node=? AND source!='advisor'", (family, node))
        self.db.execute("DELETE FROM lesson WHERE kind='min_vram' AND family=? AND value>=?", (family, vram))   # 反例

    def model(self, now) -> Model:
        s = self.q("SELECT * FROM stat")
        les = self.q("SELECT * FROM lesson WHERE status='active' AND until>?", now)
        val = lambda r: (r["prev"], 0) if r["prev"] and now - r["t"] > RETEST else (r["v"], r["n"])   # 变慢的机器过一天按原来的速度再试一次
        return Model({(r["key"], r["node"]): val(r) for r in s if r["kind"] == "rate"},
                     {(r["key"], r["node"]): val(r) for r in s if r["kind"] == "load"},
                     {r["pk"]: r["ok"] for r in self.q("SELECT pk, ok FROM node")},
                     {r["family"]: r["value"] for r in les if r["kind"] == "min_vram"},
                     {(r["family"], r["node"]): r["until"] for r in les if r["kind"] == "avoid"})

    # -------------------------------------------------------------- 策略

    def policy(self) -> dict:
        r = self.one("SELECT * FROM policy WHERE status='active'")
        return {"id": r["id"], "t": r["t"], "source": r["source"], "x": policy(json.loads(r["x"]))}

    def adopt(self, x, source, note, now):
        x = policy(x)
        with self.tx():
            self.db.execute("UPDATE policy SET status='old' WHERE status='active'")
            self.db.execute("INSERT INTO policy(t,x,source,status,note) VALUES (?,?,?,?,?)", (now, json.dumps(x), source, "active", note))

    def slowdown(self, pid, limit=20):
        """某一版策略下，平均「总时间 ÷ 执行时间」；样本不够返回 None。"""
        r = self.q("SELECT t0, t, secs FROM episode WHERE policy=? AND outcome='ok' AND secs>0 ORDER BY n DESC LIMIT ?", pid, limit)
        return sum(max(x["t"] - x["t0"], x["secs"]) / x["secs"] for x in r) / len(r) if len(r) >= limit else None

    def rollback_if_worse(self, now) -> bool:
        cur = self.one("SELECT * FROM policy WHERE status='active'")
        prev = self.one("SELECT * FROM policy WHERE id<? AND status='old' ORDER BY id DESC LIMIT 1", cur["id"])
        if prev is None or cur["source"] == "rollback":
            return False
        a, b = self.slowdown(prev["id"]), self.slowdown(cur["id"])
        if a is None or b is None or b <= a * 1.25:
            return False
        with self.tx():
            self.db.execute("UPDATE policy SET status='bad', note=? WHERE id=?", (f"{a:.2f} -> {b:.2f}", cur["id"]))
            self.db.execute("INSERT INTO policy(t,x,source,status,note) VALUES (?,?,?,?,?)", (now, prev["x"], "rollback", "active", f"退回第 {prev['id']} 版"))
        return True

    # -------------------------------------------------------------- 查看与搬家

    def show(self, now) -> dict:
        row = lambda rs: [dict(r) for r in rs]
        return {"nodes": row(self.q("SELECT pk, epoch, hw, round(ok,2) AS ok, streak, until FROM node")),
                "stats": row(self.q("SELECT kind, key, node, round(v,3) AS v, n FROM stat ORDER BY kind, key")),
                "lessons": row(self.q("SELECT kind, family, node, value, hits, source, until FROM lesson WHERE until>?", now)),
                "policy": self.policy(), "episodes": self.one("SELECT COUNT(*) FROM episode")[0]}

    def export(self) -> dict:
        return {"format": 1, **{t: [dict(r) for r in self.q(f"SELECT * FROM {t}")] for t in TABLES}}

    def load(self, x) -> None:
        """搬家：整份取代现有记忆。列名必须和本版一致。"""
        if not isinstance(x, dict) or x.get("format") != 1 or set(x) != {"format", *TABLES}:
            raise ValueError("记忆文件格式不对")
        act = [r for r in x["policy"] if r.get("status") == "active"]
        if len(act) != 1:
            raise ValueError("记忆文件格式不对")
        policy(json.loads(act[0]["x"]))
        with self.tx():
            for t in TABLES:
                cols = [r["name"] for r in self.q(f"PRAGMA table_info({t})")]
                self.db.execute(f"DELETE FROM {t}")
                for r in x[t]:
                    if set(r) != set(cols):
                        raise ValueError("记忆文件格式不对")
                    self.db.execute(f"INSERT INTO {t} VALUES ({','.join('?' * len(cols))})", [r[c] for c in cols])

    def forget(self, pk):
        with self.tx():
            for t, c in (("node", "pk"), ("stat", "node"), ("lesson", "node"), ("episode", "node")):
                self.db.execute(f"DELETE FROM {t} WHERE {c}=?", (pk,))


class _Tx:
    """可以嵌套：只有最外层真正提交。"""

    def __init__(self, db):
        self.db = db

    def __enter__(self):
        self.outer = not self.db.in_transaction
        if self.outer:
            self.db.execute("BEGIN IMMEDIATE")

    def __exit__(self, e, *_):
        if self.outer:
            self.db.execute("ROLLBACK" if e else "COMMIT")

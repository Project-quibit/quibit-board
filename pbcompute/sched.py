# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""调度（CA-4）。只算不做：输入任务、机器和记忆的快照，给出这一刻该派什么。"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field

POLICY = {"explore": (0.3, 0.0, 0.6), "risk": (1.0, 0.0, 3.0), "fair": (0.5, 0.0, 2.0), "prio_secs": (600.0, 60.0, 3600.0)}   # 默认, 下限, 上限（CA-7-3）
DEFAULT = {k: v[0] for k, v in POLICY.items()}
RATE, LOAD = 2.0, 30.0                          # 什么都不知道时：每单位 2 秒、换模型 30 秒


def policy(x) -> dict:
    """只收认识的参数；越界或类型不对抛 ValueError。"""
    if not isinstance(x, dict) or not set(x) <= set(POLICY):
        raise ValueError("policy")
    for k, v in x.items():
        if type(v) not in (int, float) or not math.isfinite(v) or not POLICY[k][1] <= v <= POLICY[k][2]:
            raise ValueError("policy")
    return {**DEFAULT, **{k: float(v) for k, v in x.items()}}


@dataclass
class Job:
    id: str
    family: str
    models_key: str
    units: float
    who: str = ""
    priority: int = 1
    t: float = 0.0
    classes: tuple = ()
    models: tuple = ()
    skip: frozenset = frozenset()               # 这次请求里已经失败过的机器


@dataclass
class Node:
    pk: str
    classes: frozenset = frozenset()
    models: frozenset = frozenset()
    vram: float = 0.0
    free_at: float = 0.0                        # 预计什么时候空出来；<= now 表示空闲
    warm: str = ""                              # 现在显存里是哪组模型
    down: str = ""                              # 非空：不可用的原因


@dataclass
class Model:
    """记忆的快照。rate/load：{(类别或模型组, 机器): (秒, 样本数)}。"""
    rate: dict = field(default_factory=dict)
    load: dict = field(default_factory=dict)
    ok: dict = field(default_factory=dict)      # 机器 -> 可靠度
    min_vram: dict = field(default_factory=dict)   # 类别 -> 必须大于这个显存
    avoid: dict = field(default_factory=dict)   # (类别, 机器) -> 到期时间

    def __post_init__(self):
        self._by, self._ratio = {}, {}
        for (f, n), (r, _) in self.rate.items():
            self._by.setdefault(n, {})[f] = r

    def ratio(self, a, b) -> float:
        """a 每单位耗时是 b 的几倍：两机共同任务的中位数。"""
        if (a, b) not in self._ratio:
            x, y = self._by.get(a, {}), self._by.get(b, {})
            r = [x[f] / y[f] for f in x if f in y]
            self._ratio[a, b] = statistics.median(r) if r else 1.0
        return self._ratio[a, b]

    def rate_of(self, fam, pk) -> tuple:
        if (fam, pk) in self.rate:
            return self.rate[fam, pk]
        est = [rs[fam] * self.ratio(pk, n) for n, rs in self._by.items() if fam in rs]
        return (statistics.median(est), 0) if est else (RATE, 0)

    def load_of(self, key, pk) -> float:
        if not key:
            return 0.0
        if (key, pk) in self.load:
            return self.load[key, pk][0]
        same = [s for (k, _), (s, _) in self.load.items() if k == key]
        return statistics.median(same) if same else LOAD

    def predict(self, job: Job, pk, warm: bool) -> tuple:
        """(换模型秒数, 执行秒数, 样本数)。"""
        r, n = self.rate_of(job.family, pk)
        return 0.0 if warm else self.load_of(job.models_key, pk), r * job.units, n


def why_not(job: Job, n: Node, m: Model, now: float) -> str:
    if n.down:
        return n.down
    if n.pk in job.skip:
        return "tried"
    if set(job.classes) - n.classes:
        return "missing_node"
    if set(job.models) - n.models:
        return "missing_model"
    if n.vram <= m.min_vram.get(job.family, 0) and job.family in m.min_vram:
        return "low_vram"
    if m.avoid.get((job.family, n.pk), 0) > now:
        return "avoid"
    return ""


def order(jobs, pol, now, used) -> list:
    key = lambda j: j.priority * pol["prio_secs"] + (now - j.t) - pol["fair"] * used.get(j.who, 0.0)
    return sorted(jobs, key=lambda j: (-key(j), j.t, j.id))


def plan(jobs, nodes, m: Model, pol, now, used=None) -> dict:
    """{任务: {node, start, eta, dispatch, why}}。dispatch 为真的现在就派；其余是当前打算，下次会重算。"""
    free = {n.pk: max(n.free_at, now) for n in nodes}
    warm = {n.pk: n.warm for n in nodes}
    out = {}
    for j in order(jobs, pol, now, used or {}):
        why, best = {}, None
        for n in nodes:
            if r := why_not(j, n, m, now):
                why[n.pk] = r
                continue
            is_warm = not j.models_key or warm[n.pk] == j.models_key
            ld, run, k = m.predict(j, n.pk, is_warm)
            finish = free[n.pk] - now + ld + run
            seen = ld if k else 0.1 * ld        # 没试过的机器：换模型是一次性的投入，不让它挡住试探
            cost = (free[n.pk] - now + (seen + run) * (1 - pol["explore"] / math.sqrt(1 + k))) / max(m.ok.get(n.pk, 0.95), 0.05) ** pol["risk"]
            if best is None or (cost, n.pk) < best[:2]:
                best = (cost, n.pk, finish)
        if best is None:
            out[j.id] = {"node": None, "dispatch": False, "why": why}
            continue
        _, pk, finish = best
        start = free[pk]
        out[j.id] = {"node": pk, "start": start, "eta": now + finish, "dispatch": start <= now, "why": why}
        free[pk], warm[pk] = now + finish, j.models_key or warm[pk]
    return out


def simulate(jobs, nodes, truth: Model, belief: Model, pol) -> float:
    """CA-7-1：按 belief 决策、按 truth 走时间，返回平均完成时间（含排队）。失败按可靠度折成期望重做时间。"""
    todo, state = sorted(jobs, key=lambda j: j.t), {n.pk: n for n in nodes}
    free, warm, queue, used, total, now, i = {k: 0.0 for k in state}, {k: "" for k in state}, [], {}, 0.0, 0.0, 0
    while i < len(todo) or queue:
        if not queue:
            now = max(now, todo[i].t)
        while i < len(todo) and todo[i].t <= now:
            queue.append(todo[i])
            i += 1
        view = [Node(k, n.classes, n.models, n.vram, free[k], warm[k]) for k, n in state.items()]
        p, sent = plan(queue, view, belief, pol, now, used), False
        if all(x["node"] is None for x in p.values()):   # 现在的机器都跑不了：不计入比较
            queue = []
            continue
        for j in list(queue):
            if p[j.id]["dispatch"]:
                k = p[j.id]["node"]
                ld, run, _ = truth.predict(j, k, not j.models_key or warm[k] == j.models_key)
                secs = (ld + run) / max(truth.ok.get(k, 0.95), 0.05)
                free[k], warm[k], sent = now + secs, j.models_key or warm[k], True
                used[j.who] = used.get(j.who, 0.0) + secs
                total += free[k] - j.t
                queue.remove(j)
        if not sent or queue:
            nxt = [t for t in free.values() if t > now] + ([todo[i].t] if i < len(todo) else [])
            now = min(nxt) if nxt else now + 1
    return total / max(len(jobs), 1)

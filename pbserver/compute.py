# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""算力信箱和状态（CA-3、PBS-53）。只核对签名、存放、转交、展示；不调度、不运行、不改内容。"""

from __future__ import annotations

import html
import time

from pbcore import comfy as C, compute as K

from .comfy import CSS, _short
from .thesis import _place

MAX_MSGS, MAX_BYTES, MAX_POOLS, BATCH = 500, 20 * 1024 * 1024, 10, 900 * 1024
SCHEMA = """
CREATE TABLE IF NOT EXISTS compute_box(n INTEGER PRIMARY KEY AUTOINCREMENT, region TEXT, dst TEXT, role TEXT, src TEXT, kind TEXT, id TEXT, account TEXT, exp REAL, size INTEGER, doc TEXT, UNIQUE(region, src, id));
CREATE INDEX IF NOT EXISTS compute_box_dst ON compute_box(region, dst, role, n);
CREATE TABLE IF NOT EXISTS compute_pool(region TEXT, pk TEXT, account TEXT, t REAL, doc TEXT, PRIMARY KEY(region, pk));
"""


def post(store, region, account, pub: bytes, m, now=None) -> dict:
    now = time.time() if now is None else now
    _, t, _ = _place(store, region)
    e = K.opened(K.loads(m.get("doc")), region=region, now=now)
    if e["from"] != bytes(pub).hex():             # 只收当前这台设备自己签的
        raise ValueError("bad_signature")
    text = C.canon(e)
    t.execute("BEGIN IMMEDIATE")
    try:
        if e["kind"] == "report":
            _report(t, region, account, e, text, now)
        else:
            t.execute("DELETE FROM compute_box WHERE exp<?", (now,))
            if e["kind"] in K.REPLACE:
                t.execute("DELETE FROM compute_box WHERE region=? AND src=? AND dst=? AND kind=?", (region, e["from"], e["to"], e["kind"]))
            n, size = t.execute("SELECT COUNT(*), COALESCE(SUM(size),0) FROM compute_box WHERE region=?", (region,)).fetchone()
            size += len(text.encode("utf-8"))
            if n >= MAX_MSGS or size > MAX_BYTES:
                raise ValueError("box_full")
            t.execute("INSERT OR IGNORE INTO compute_box(region,dst,role,src,kind,id,account,exp,size,doc) VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (region, e["to"], e["role"], e["from"], e["kind"], e["id"], account, e["exp"], len(text.encode("utf-8")), text))
        t.execute("COMMIT")
    except Exception:
        if t.in_transaction:
            t.execute("ROLLBACK")
        raise
    return {"ok": True}


def _report(t, region, account, e, text, now):
    if len(text) > 64 * 1024:
        raise ValueError("too_big")
    old = t.execute("SELECT t FROM compute_pool WHERE region=? AND pk=?", (region, e["from"])).fetchone()
    if old is None and t.execute("SELECT COUNT(*) FROM compute_pool WHERE region=? AND t>?", (region, now - 7 * 86400)).fetchone()[0] >= MAX_POOLS:
        raise ValueError("too_many")
    t.execute("DELETE FROM compute_pool WHERE region=? AND t<?", (region, now - 7 * 86400))
    if old is None or old["t"] < e["t"]:
        t.execute("INSERT OR REPLACE INTO compute_pool VALUES (?,?,?,?,?)", (region, e["from"], account, e["t"], text))


def take(store, region, pub: bytes, m, now=None) -> dict:
    """先删掉已确认的，再给没取的。没确认的下次还会给。"""
    now = time.time() if now is None else now
    _, t, _ = _place(store, region)
    me, role, ack = bytes(pub).hex(), m.get("role"), m.get("ack") or []
    if role not in K.ROLES or not isinstance(ack, (list, tuple)) or len(ack) > MAX_MSGS or any(type(x) is not int or not 0 < x < 1 << 62 for x in ack):
        raise ValueError("bad_request")
    if ack:
        t.executemany("DELETE FROM compute_box WHERE n=? AND region=? AND dst=? AND role=?", [(x, region, me, role) for x in ack])
    out, size = [], 0
    for r in t.execute("SELECT n, size, doc FROM compute_box WHERE region=? AND dst=? AND role=? AND exp>=? ORDER BY n", (region, me, role, now)):
        size += r["size"]
        if out and size > BATCH:
            break
        out.append([r["n"], r["doc"]])
    return {"ok": True, "items": out}


def pools(store, region) -> dict:
    _, t, _ = _place(store, region)
    return {"ok": True, "pools": [r["doc"] for r in t.execute("SELECT doc FROM compute_pool WHERE region=? ORDER BY t DESC LIMIT ?", (region, MAX_POOLS))]}


def forget(store, account) -> None:
    for (org,) in store.db.execute("SELECT org_id FROM teams").fetchall():
        t = store._team_by_org(org)
        if t is not None:
            t.execute("DELETE FROM compute_box WHERE account=?", (account,))
            t.execute("DELETE FROM compute_pool WHERE account=?", (account,))


# ------------------------------------------------------------------ 给主页：静态页面，没有脚本

STATE = {"idle": "空闲", "busy": "运行中", "external": "主人在用", "paused": "已暂停", "offline": "离线", "cooldown": "冷却中", "clock": "时钟不准", "no_caps": "等能力表", "comfy_down": "ComfyUI 没开",
         "queued": "排队", "sent": "已派发", "running": "运行中", "done": "完成", "failed": "失败", "unknown": "结果未知", "cancelled": "已取消", "expired": "已过期"}


def page(store, account, now=None) -> str:
    """本人能看到的全部算力状态。内容来自调度端，一律转义、限长。"""
    now, out, e = time.time() if now is None else now, [], html.escape
    rows = store.db.execute("SELECT r.id FROM region_index r JOIN org_members m ON m.org_id=r.org_id WHERE m.account_id=?", (account,)).fetchall()
    word = lambda s: STATE.get(s) if isinstance(s, str) and s in STATE else "—"
    when = lambda t: time.strftime("%m-%d %H:%M", time.localtime(t)) if type(t) in (int, float) and 0 < t < 4e9 else ""

    def table(head, rs):
        return f"<table><tr>{''.join(f'<th>{h}' for h in head)}</tr>" + "".join("<tr>" + "".join(f"<td>{_short(c, 80)}</td>" for c in r) + "</tr>" for r in rs) + "</table>"
    for r in rows:
        try:
            docs = pools(store, r["id"])["pools"]
        except ValueError:
            continue
        for d in docs:
            m = K.loads(d)
            b, late = m["body"], now - m["t"]
            dicts = lambda k: [x for x in b.get(k, []) if isinstance(x, dict)][:50] if isinstance(b.get(k), list) else []
            out.append(f"<h2>{_short(b.get('label', '算力'), 60)} <small>{e(r['id'])}</small></h2><p class={'del' if late > 300 else 'dim'}>"
                       f"{'调度端可能已离线，' if late > 300 else ''}最后上报 {when(m['t'])} · 排队 {_short(b.get('queue', 0), 8)}</p>")
            out.append(table(("机器", "显卡", "显存", "状态"), [(x.get("label", ""), x.get("gpu", ""), f"{x.get('vram_gb', 0)} GB", word(x.get("state"))) for x in dicts("nodes")]))
            if dicts("runs"):
                out.append(table(("工作流", "状态", "机器", "时间", "用时"), [(x.get("name", ""), word(x.get("state")), x.get("node", ""), when(x.get("t")), f"{x['secs']} 秒" if x.get("secs") else "") for x in dicts("runs")]))
    return ('<!doctype html><html lang="zh-CN"><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>算力状态</title>'
            f'<style>{CSS}</style><main><p><a href="/comfy">← ComfyUI 工作流</a></p><h1>算力状态</h1><p class=dim>由各团队的调度端上报，本站只展示，不调度也不运行。</p>'
            f'{"".join(out) or "<p>还没有接入算力。</p>"}</main></html>')

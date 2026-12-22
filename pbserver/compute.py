# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""算力信箱和状态（CA-3、PBS-53）。只核对签名、存放、转交、展示；不调度、不运行、不改内容。
结果文件短期转交（CA-13、PBS-54）：只有派到的节点能传，只有发起账号能取，到期删除。"""

from __future__ import annotations

import hashlib
import html
import os
import shutil
import time
from urllib.parse import quote

from pbcore import comfy as C, compute as K

from .comfy import CSS, _short
from .thesis import DISK_FREE, _place

MAX_MSGS, MAX_BYTES, MAX_POOLS, BATCH = 500, 20 * 1024 * 1024, 10, 900 * 1024
MAX_TEAM = 1024 ** 3                            # 每个团队的结果文件
SCHEMA = """
CREATE TABLE IF NOT EXISTS compute_box(n INTEGER PRIMARY KEY AUTOINCREMENT, region TEXT, dst TEXT, role TEXT, src TEXT, kind TEXT, id TEXT, account TEXT, exp REAL, size INTEGER, doc TEXT, UNIQUE(region, src, id));
CREATE INDEX IF NOT EXISTS compute_box_dst ON compute_box(region, dst, role, n);
CREATE TABLE IF NOT EXISTS compute_pool(region TEXT, pk TEXT, account TEXT, t REAL, doc TEXT, PRIMARY KEY(region, pk));
CREATE TABLE IF NOT EXISTS compute_run(id TEXT PRIMARY KEY, region TEXT, src TEXT, account TEXT, agent TEXT, name TEXT, nodes TEXT, t REAL);
CREATE TABLE IF NOT EXISTS compute_file(run TEXT, sha TEXT, name TEXT, size INTEGER, t REAL, done INTEGER, PRIMARY KEY(run, sha));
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
            _note(t, region, account, e, now)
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


def _note(t, region, account, e, now):
    """CA-13-3：谁发起、派给了谁，从签名信封里记，不靠对方自报。"""
    b = e["body"]
    if e["kind"] == "run":
        try:
            name = b["doc"]["manifest"]["name"]
        except (KeyError, TypeError):
            name = ""
        t.execute("INSERT OR IGNORE INTO compute_run VALUES (?,?,?,?,?,?,?,?)", (e["id"], region, e["from"], account, e["to"], name if C.good_name(name) else "", "", now))
    elif e["kind"] == "start" and isinstance(q := b.get("request"), dict) and isinstance(q.get("id"), str):
        r = t.execute("SELECT * FROM compute_run WHERE id=? AND region=?", (q["id"], region)).fetchone()
        if r and r["agent"] == e["from"] and r["src"] == q.get("from") and e["to"] not in r["nodes"].split():
            t.execute("UPDATE compute_run SET nodes=? WHERE id=?", ((r["nodes"] + " " + e["to"]).strip(), r["id"]))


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


# ------------------------------------------------------------------ 结果文件

def _file(sb, run, sha, mkdir=False) -> str:
    return sb.path(f"compute/{run}-{sha}", mkdir)


def _rm(t, sb, run, sha):
    try:
        os.unlink(_file(sb, run, sha))
    except FileNotFoundError:
        pass
    except OSError:                               # 正有人下载：留着记录，下次再删
        return
    t.execute("DELETE FROM compute_file WHERE run=? AND sha=?", (run, sha))


def put(store, region, pub: bytes, m, now=None) -> dict:
    """节点传一块。偏移对不上就只回已有的字节数，让它从那里接着传。"""
    now = time.time() if now is None else now
    _, t, sb = _place(store, region)
    run, sha, size, off, data = m.get("run"), m.get("sha"), m.get("size"), m.get("off"), m.get("data")
    if not (isinstance(run, str) and K.ID.fullmatch(run) and isinstance(sha, str) and C.HASH.fullmatch(sha) and type(size) is int and type(off) is int
            and isinstance(data, (bytes, bytearray)) and len(data) <= K.CHUNK and off >= 0):
        raise ValueError("bad_request")
    r = t.execute("SELECT * FROM compute_run WHERE id=? AND region=?", (run, region)).fetchone()
    if r is None or bytes(pub).hex() not in r["nodes"].split():
        raise ValueError("not_allowed")
    if not 0 <= size <= K.MAX_FILE:
        raise ValueError("too_big")
    f = t.execute("SELECT * FROM compute_file WHERE run=? AND sha=?", (run, sha)).fetchone()
    if f and f["done"]:
        return {"ok": True, "done": True}
    path = _file(sb, run, sha, True)
    if f is None:
        n, used = t.execute("SELECT COUNT(*), COALESCE(SUM(size),0) FROM compute_file WHERE run=?", (run,)).fetchone()
        if n >= K.MAX_FILES or used + size > K.MAX_RUN:
            raise ValueError("too_big")
        if t.execute("SELECT COALESCE(SUM(size),0) FROM compute_file").fetchone()[0] + size > MAX_TEAM or shutil.disk_usage(os.path.dirname(path)).free < DISK_FREE + size:
            raise ValueError("full")
        t.execute("INSERT INTO compute_file VALUES (?,?,?,?,?,0)", (run, sha, K.file_name(m.get("name")), size, now))
    elif f["size"] != size:
        raise ValueError("bad_request")
    have = os.path.getsize(path) if os.path.exists(path) else 0
    if off != have:
        return {"ok": True, "have": have}
    if have + len(data) > size:
        raise ValueError("bad_request")
    with open(path, "ab") as h:
        h.write(data)
    have += len(data)
    if have < size:
        return {"ok": True, "have": have}
    d = hashlib.sha256()
    with open(path, "rb") as h:
        while b := h.read(1 << 20):
            d.update(b)
    if d.hexdigest() != sha:
        _rm(t, sb, run, sha)
        raise ValueError("bad_blob")
    t.execute("UPDATE compute_file SET done=1, t=? WHERE run=? AND sha=?", (now, run, sha))
    return {"ok": True, "done": True}


def files(store, region, account, now=None) -> dict:
    """本人发起的运行里能取的文件。"""
    now = time.time() if now is None else now
    _, t, _ = _place(store, region)
    out = {}
    for r in t.execute("SELECT f.*, r.name AS flow, r.t AS started FROM compute_file f JOIN compute_run r ON r.id=f.run WHERE r.account=? AND r.region=? AND f.done=1 AND f.t>? "
                       "ORDER BY r.t DESC, f.name", (account, region, now - K.KEEP)):
        x = out.setdefault(r["run"], {"run": r["run"], "name": r["flow"], "t": r["started"], "files": []})
        x["files"].append({"name": r["name"], "sha256": r["sha"], "bytes": r["size"], "until": r["t"] + K.KEEP})
    return {"ok": True, "runs": list(out.values())}


def locate(store, region, account, run, sha, now=None):
    """(文件名, 路径)；不是本人发起、没传完或已过期都返回 None。"""
    now = time.time() if now is None else now
    if not (isinstance(run, str) and K.ID.fullmatch(run) and isinstance(sha, str) and C.HASH.fullmatch(sha)) or not account or not store.can_access(account, region):
        return None
    try:
        _, t, sb = _place(store, region)
    except ValueError:
        return None
    r = t.execute("SELECT f.name FROM compute_file f JOIN compute_run r ON r.id=f.run WHERE f.run=? AND f.sha=? AND f.done=1 AND f.t>? AND r.account=? AND r.region=?",
                  (run, sha, now - K.KEEP, account, region)).fetchone()
    p = _file(sb, run, sha) if r else ""
    return (r["name"], p) if r and os.path.isfile(p) else None


def fetch(store, region, account, m) -> dict:
    got, off = locate(store, region, account, m.get("run"), m.get("sha")), m.get("off")
    if got is None or type(off) is not int or off < 0:
        raise ValueError("not_found")
    with open(got[1], "rb") as h:
        h.seek(off)
        return {"ok": True, "data": h.read(K.CHUNK)}


def discard(store, region, account, run) -> dict:
    _, t, sb = _place(store, region)
    r = t.execute("SELECT id FROM compute_run WHERE id=? AND region=? AND account=?", (run if isinstance(run, str) else "", region, account)).fetchone()
    if r is None:
        raise ValueError("not_found")
    t.execute("UPDATE compute_run SET nodes='' WHERE id=?", (run,))   # 还没传完的也不再收
    fs = [x["sha"] for x in t.execute("SELECT sha FROM compute_file WHERE run=?", (run,)).fetchall()]
    for sha in fs:
        _rm(t, sb, run, sha)
    return {"ok": True, "deleted": len(fs)}


def purge(store, now=None) -> None:
    """每小时一次：删掉到期的文件和一个月前的运行记录。"""
    now = time.time() if now is None else now
    for (org,) in store.db.execute("SELECT org_id FROM teams").fetchall():
        t, sb = store._team_by_org(org), store.sandbox(org)
        if t is None or sb is None:
            continue
        for r in t.execute("SELECT run, sha FROM compute_file WHERE t<?", (now - K.KEEP,)).fetchall():
            _rm(t, sb, r["run"], r["sha"])
        t.execute("DELETE FROM compute_run WHERE t<? AND id NOT IN (SELECT run FROM compute_file)", (now - 30 * 86400,))


def forget(store, account) -> None:
    for (org,) in store.db.execute("SELECT org_id FROM teams").fetchall():
        t = store._team_by_org(org)
        if t is not None:
            sb = store.sandbox(org)
            for r in t.execute("SELECT run, sha FROM compute_file WHERE run IN (SELECT id FROM compute_run WHERE account=?)", (account,)).fetchall():
                _rm(t, sb, r["run"], r["sha"])
            t.execute("UPDATE compute_file SET t=0 WHERE run IN (SELECT id FROM compute_run WHERE account=?)", (account,))   # 万一没删掉，下次维护再删
            t.execute("DELETE FROM compute_run WHERE account=?", (account,))
            t.execute("DELETE FROM compute_box WHERE account=?", (account,))
            t.execute("DELETE FROM compute_pool WHERE account=?", (account,))


# ------------------------------------------------------------------ 给主页：静态页面，没有脚本

STATE = {"idle": "空闲", "busy": "运行中", "external": "主人在用", "paused": "已暂停", "offline": "离线", "cooldown": "冷却中", "clock": "时钟不准", "no_caps": "等能力表", "comfy_down": "ComfyUI 没开",
         "queued": "排队", "sent": "已派发", "running": "运行中", "done": "完成", "failed": "失败", "unknown": "结果未知", "cancelled": "已取消", "expired": "已过期"}


def _size(n) -> str:
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{max(n, 1) / 1024:.0f} KB" if n >= 1024 else f"{n} B"


def page(store, account, now=None) -> str:
    """本人能看到的全部算力状态。内容来自调度端，一律转义、限长。"""
    now, out, e = time.time() if now is None else now, [], html.escape
    rows = store.db.execute("SELECT r.id FROM region_index r JOIN org_members m ON m.org_id=r.org_id WHERE m.account_id=?", (account,)).fetchall()
    word = lambda s: STATE.get(s) if isinstance(s, str) and s in STATE else "—"
    when = lambda t: time.strftime("%m-%d %H:%M", time.localtime(t)) if type(t) in (int, float) and 0 < t < 4e9 else ""

    def table(head, rs):
        return f"<table><tr>{''.join(f'<th>{h}' for h in head)}</tr>" + "".join("<tr>" + "".join(f"<td>{_short(c, 80)}</td>" for c in r) + "</tr>" for r in rs) + "</table>"
    mine = []
    for r in rows:
        try:
            docs, fs = pools(store, r["id"])["pools"], files(store, r["id"], account, now)["runs"]
        except ValueError:
            continue
        mine += [(x["t"], f"<tr><td>{_short(x['name'], 60)}<br><small>{when(x['t'])}</small><td><a href=\"/compute/file/{e(quote(r['id'], safe=''))}/{x['run']}/{f['sha256']}\">{_short(f['name'], 60)}</a>"
                  f"<td>{_size(f['bytes'])}<td>{when(f['until'])}") for x in fs for f in x["files"]]
        for d in docs:
            m = K.loads(d)
            b, late = m["body"], now - m["t"]
            dicts = lambda k: [x for x in b.get(k, []) if isinstance(x, dict)][:50] if isinstance(b.get(k), list) else []
            out.append(f"<h2>{_short(b.get('label', '算力'), 60)} <small>{e(r['id'])}</small></h2><p class={'del' if late > 300 else 'dim'}>"
                       f"{'调度端可能已离线，' if late > 300 else ''}最后上报 {when(m['t'])} · 排队 {_short(b.get('queue', 0), 8)}</p>")
            out.append(table(("机器", "显卡", "显存", "状态"), [(x.get("label", ""), x.get("gpu", ""), f"{x.get('vram_gb', 0)} GB", word(x.get("state"))) for x in dicts("nodes")]))
            if dicts("runs"):
                out.append(table(("工作流", "状态", "机器", "时间", "用时"), [(x.get("name", ""), word(x.get("state")), x.get("node", ""), when(x.get("t")), f"{x['secs']} 秒" if x.get("secs") else "") for x in dicts("runs")]))
    if mine:
        out.insert(0, "<h2>我的结果</h2><p class=dim>只有你能看到和下载。到期自动删除，请及时取走。</p><table><tr><th>工作流<th>文件<th>大小<th>到期"
                   + "".join(h for _, h in sorted(mine, key=lambda x: -x[0])[:300]) + "</table>")
    return ('<!doctype html><html lang="zh-CN"><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>算力状态</title>'
            f'<style>{CSS}</style><main><p><a href="/comfy">← ComfyUI 工作流</a></p><h1>算力状态</h1><p class=dim>由各团队的调度端上报，本站只展示，不调度也不运行。</p>'
            f'{"".join(out) or "<p>还没有接入算力。</p>"}</main></html>')

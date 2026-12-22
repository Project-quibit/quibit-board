# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""开题板的存放、分享和计量（KT-4、KT-5、PBS-50）。文件只存、只取，不运行也不解析，显示数据只核对是不是合格的 JSON。"""

from __future__ import annotations

import html
import json
import os
import re
import secrets
import shutil
import time

from pbcore import thesis as T

from . import member

DISK_FREE = 10 * 1024 ** 3
MAX_PENDING = 10 ** 9                           # 每个团队传了但没提交的文件最多占这么多
MAX_BOARDS = 200                                # 每个团队
DIR_SCHEMA = """
CREATE TABLE IF NOT EXISTS thesis_use(org TEXT PRIMARY KEY, bytes INTEGER, credit INTEGER, at REAL);
CREATE TABLE IF NOT EXISTS thesis_share(token TEXT PRIMARY KEY, org TEXT, id TEXT, UNIQUE(org, id));
"""
SCHEMA = """
CREATE TABLE IF NOT EXISTS thesis_board(id TEXT PRIMARY KEY, region TEXT, title TEXT, account TEXT, created REAL, updated REAL, version INTEGER);
CREATE TABLE IF NOT EXISTS thesis_ver(id TEXT, v INTEGER, account TEXT, t REAL, files TEXT, PRIMARY KEY(id, v));
CREATE TABLE IF NOT EXISTS thesis_blob(sha TEXT PRIMARY KEY, size INTEGER);
"""
TEMPLATE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skill", "thesis-board", "assets", "board_template.html")
MARK = "</script><script>"


def _place(store, region):
    """(团队, 团队库, 沙箱)；不能由服务器代存时抛 ValueError。"""
    org = store._org_of(region)
    if org is None or store.self_host(region)["effective"]:
        raise ValueError("self_host" if org else "no_access")
    sb = store.sandbox(org)
    if sb is None:
        raise ValueError("off")
    return org, store._team_by_org(org), sb


def _board(t, region, bid):
    r = t.execute("SELECT * FROM thesis_board WHERE id=? AND region=?", (bid if isinstance(bid, str) else "", region)).fetchone()
    if r is None:
        raise ValueError("not_found")
    return r


def _files(t, bid, v) -> dict:
    r = t.execute("SELECT files FROM thesis_ver WHERE id=? AND v=?", (bid, v)).fetchone()
    return {p: (h, n) for p, h, n in json.loads(r["files"])} if r else {}


def used(store, org) -> int:
    return _used(store.db, org)


def _used(db, org) -> int:
    r = db.execute("SELECT bytes FROM thesis_use WHERE org=?", (org,)).fetchone()
    return r[0] if r else 0


def _credit(db, org, now) -> int:
    """买过的存储量还剩多少（字节·秒）：按超出免费额度的大小和经过的时间扣减，用完为 0（KT-5-2）。"""
    r = db.execute("SELECT bytes, credit, at FROM thesis_use WHERE org=?", (org,)).fetchone()
    return max(0, r[1] - max(0, r[0] - T.FREE) * max(0, int(now - r[2]))) if r else 0


def _buy(db, org, after, now) -> int:
    """在 member.transact 里调用：按 after 的占用补够 30 天，从资金池扣。返回扣了多少。"""
    credit = _credit(db, org, now)
    points, _ = T.charge(after, credit)
    if _exempt(db, org) or not points:
        return 0
    fund = member.policy(db, org)["fund"]
    if fund < points:
        raise ValueError("insufficient_funds")
    db.execute("UPDATE policy SET fund=fund-? WHERE org=?", (points, org))
    db.execute("INSERT OR REPLACE INTO thesis_use VALUES (?,?,?,?)", (org, _used(db, org), credit + points // T.RATE * T.UNIT, now))
    member.log(db, "system", org, "thesis", -points, fund - points)
    return points


def _exempt(db, org) -> bool:                      # 同代码托管（PB-78）
    return any(r["role"] == "admin" for r in member.members(db, org))


def _money(store, org, after, grows, paid, now) -> None:
    """会让占用超过免费额度的提交：已买的不够用 30 天时，资金池要付得起，操作员也要答应（KT-5）。"""
    if not grows or after <= T.FREE or _exempt(store.db, org):
        return
    points, days = T.charge(after, _credit(store.db, org, now))
    if not points:
        return
    fund = member.policy(store.db, org)["fund"]
    info = {"org": org, "used": used(store, org), "after": after, "free": T.FREE, "points": points, "days": days, "fund": fund}
    if fund < points:
        raise Refuse(dict(info, ok=False, error="insufficient_funds"))
    if paid is not True:
        raise Refuse(dict(info, ok=False, error="need_paid"))


class Refuse(Exception):
    def __init__(self, res):
        super().__init__(res["error"])
        self.res = res


def _check(store, region, account, m, now):
    org, t, sb = _place(store, region)
    files = T.manifest(m.get("files"))
    bid, base = m.get("board") or "", m.get("base") or 0
    cur = _board(t, region, bid) if bid else None
    if cur is None and t.execute("SELECT COUNT(*) FROM thesis_board").fetchone()[0] >= MAX_BOARDS:
        raise ValueError("too_many")
    if cur is not None and cur["version"] != base:
        raise Refuse({"ok": False, "error": "stale", "version": cur["version"], "message": "服务器上已有更新的版本，先刷新再提交"})
    known = {r["sha"] for r in t.execute("SELECT sha FROM thesis_blob")}
    new = {h: n for h, n in files.values() if h not in known}
    _money(store, org, used(store, org) + sum(new.values()), bool(sum(new.values())), m.get("paid"), now)
    if shutil.disk_usage(os.path.dirname(sb.path("thesis/x", mkdir=True))).free < DISK_FREE + sum(new.values()):
        raise ValueError("disk")
    return org, t, sb, files, cur, new


def begin(store, region, account, m) -> dict:
    """看能不能收，返回还缺哪些文件。"""
    org, t, sb, files, _, new = _check(store, region, account, m, time.time())
    _tidy(store, org, t, sb, time.time())
    need = {h: n for h, n in new.items() if not os.path.isfile(sb.path(f"thesis/{h}"))}
    d = os.path.dirname(sb.path("thesis/x"))
    kept = t.execute("SELECT COALESCE(SUM(size),0) FROM thesis_blob").fetchone()[0]
    if sum(os.path.getsize(os.path.join(d, n)) for n in os.listdir(d)) - kept + sum(need.values()) > MAX_PENDING:
        raise ValueError("pending_full")
    return {"ok": True, "need": need}


def tmp(store, region) -> str:
    _, _, sb = _place(store, region)
    return sb.path(f"thesis/up-{secrets.token_hex(8)}", mkdir=True)


def keep(store, region, path, sha) -> dict:
    _, _, sb = _place(store, region)
    os.replace(path, sb.path(f"thesis/{sha}"))
    return {"ok": True}


def _view_ok(path) -> None:
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        if not all(isinstance(d[k], dict) for k in ("nodes", "compact", "meta", "geo")):
            raise ValueError
    except (ValueError, KeyError, TypeError, RecursionError):
        raise ValueError("bad_view") from None


def commit(store, region, account, m, now=None) -> dict:
    now = time.time() if now is None else now
    org, t, sb, files, cur, new = _check(store, region, account, m, now)
    title = re.sub(r"[\x00-\x1f\x7f]", " ", str(m.get("title") or "")).strip()[:80] or "未命名课题"
    miss = [h for h, n in new.items() if not os.path.isfile(sb.path(f"thesis/{h}")) or os.path.getsize(sb.path(f"thesis/{h}")) != n]
    if miss:
        return {"ok": False, "error": "missing", "need": miss}
    view = files[T.VIEW][0]
    try:
        _view_ok(sb.path("thesis/" + view))
    except ValueError:
        if view in new:
            os.unlink(sb.path("thesis/" + view))
        raise
    if cur is not None and _files(t, cur["id"], cur["version"]) == files:
        return {"ok": True, "board": cur["id"], "version": cur["version"], "unchanged": True}
    bid, v = (cur["id"], cur["version"] + 1) if cur is not None else ("b" + secrets.token_hex(6), 1)
    points = member.transact(store.db, _buy, store.db, org, used(store, org) + sum(new.values()), now) if new else 0
    t.execute("BEGIN IMMEDIATE")
    try:
        if cur is None:
            t.execute("INSERT INTO thesis_board VALUES (?,?,?,?,?,?,?)", (bid, region, title, account, now, now, v))
        else:
            t.execute("UPDATE thesis_board SET title=?, updated=?, version=? WHERE id=?", (title, now, v, bid))
        t.execute("INSERT INTO thesis_ver VALUES (?,?,?,?,?)", (bid, v, account, now, json.dumps([[p, h, n] for p, (h, n) in files.items()], ensure_ascii=False)))
        for h, n in new.items():
            t.execute("INSERT INTO thesis_blob VALUES (?,?)", (h, n))
        t.execute("DELETE FROM thesis_ver WHERE id=? AND v<=?", (bid, v - T.KEEP))
        t.execute("COMMIT")
    except Exception:
        t.execute("ROLLBACK")
        raise
    _tidy(store, org, t, sb, now)
    return {"ok": True, "board": bid, "version": v, "used": used(store, org), "free": T.FREE, "points": points}


def _tidy(store, org, t, sb, now) -> None:
    """删掉没有版本在用的文件，重算本团队的占用。"""
    live = {h for r in t.execute("SELECT files FROM thesis_ver") for _, h, _ in json.loads(r["files"])}
    rows, use = t.execute("SELECT * FROM thesis_blob").fetchall(), 0
    for r in rows:
        if r["sha"] in live:
            use += r["size"]
        else:
            t.execute("DELETE FROM thesis_blob WHERE sha=?", (r["sha"],))
    store.db.execute("INSERT OR REPLACE INTO thesis_use VALUES (?,?,?,?)", (org, use, _credit(store.db, org, now), now))
    d = os.path.dirname(sb.path("thesis/x", mkdir=True))
    for n in os.listdir(d):                       # 没提交完的上传留一天，方便断线后接着传
        p = os.path.join(d, n)
        if n not in live and (any(r["sha"] == n for r in rows) or os.path.getmtime(p) < now - 86400):
            try:
                os.unlink(p)
            except OSError:
                pass


def _row(store, org, r) -> dict:
    s = store.db.execute("SELECT token FROM thesis_share WHERE org=? AND id=?", (org, r["id"])).fetchone()
    return {"board": r["id"], "region": r["region"], "title": r["title"], "version": r["version"], "updated": r["updated"],
            "share": s["token"] if s else None}


def listing(store, region, account) -> dict:
    org, t, _ = _place(store, region)
    n = used(store, org)
    return {"ok": True, "boards": [dict(_row(store, org, r), mine=r["account"] == account) for r in
                                   t.execute("SELECT * FROM thesis_board WHERE region=? ORDER BY updated DESC", (region,))],
            "used": n, "free": T.FREE, "days_left": _credit(store.db, org, time.time()) // (n - T.FREE) // 86400 if n > T.FREE else None, "fund": member.policy(store.db, org)["fund"]}


def get(store, region, bid) -> dict:
    org, t, _ = _place(store, region)
    r = _board(t, region, bid)
    return {"ok": True, **_row(store, org, r), "files": [[p, h, n] for p, (h, n) in _files(t, r["id"], r["version"]).items()]}


def read(store, region, bid, sha, off) -> dict:
    """取一段文件；只给这块板的版本里登记过的。"""
    _, t, sb = _place(store, region)
    r = _board(t, region, bid)
    if type(off) is not int or off < 0 or not any(sha == h for v in t.execute("SELECT files FROM thesis_ver WHERE id=?", (r["id"],))
                                                  for _, h, _ in json.loads(v["files"])):
        raise ValueError("not_found")
    with open(sb.path(f"thesis/{sha}"), "rb") as f:
        f.seek(off)
        return {"ok": True, "data": f.read(T.CHUNK)}


def share(store, region, bid, on) -> dict:
    org, t, _ = _place(store, region)
    r = _board(t, region, bid)
    if on:
        store.db.execute("INSERT OR IGNORE INTO thesis_share VALUES (?,?,?)", (secrets.token_urlsafe(18), org, r["id"]))
    else:
        store.db.execute("DELETE FROM thesis_share WHERE org=? AND id=?", (org, r["id"]))
    return {"ok": True, **_row(store, org, r)}


def delete(store, region, account, bid) -> dict:
    org, t, sb = _place(store, region)
    r = _board(t, region, bid)
    if r["account"] != account:
        raise ValueError("not_owner")
    _drop(store, org, t, sb, [r["id"]])
    return {"ok": True, "deleted": r["id"], "used": used(store, org)}


def _drop(store, org, t, sb, ids) -> None:
    for i in ids:
        store.db.execute("DELETE FROM thesis_share WHERE org=? AND id=?", (org, i))
        t.execute("DELETE FROM thesis_ver WHERE id=?", (i,))
        t.execute("DELETE FROM thesis_board WHERE id=?", (i,))
    _tidy(store, org, t, sb, time.time())


def forget(store, account) -> None:
    """注销账号：删掉这个人建的板；他给别人的板交过的文件留着。"""
    for (org,) in store.db.execute("SELECT org_id FROM teams").fetchall():
        t, sb = store._team_by_org(org), store.sandbox(org)
        if t is None or sb is None:
            continue
        ids = [r["id"] for r in t.execute("SELECT id FROM thesis_board WHERE account=?", (account,))]
        t.execute("UPDATE thesis_ver SET account='' WHERE account=?", (account,))
        if ids:
            _drop(store, org, t, sb, ids)


# ------------------------------------------------------------------ 给主页

SHIM = """(()=>{let d={};try{d=JSON.parse(window.name||'{}')}catch{}
Object.defineProperty(window,'localStorage',{configurable:true,value:{getItem:k=>k in d?d[k]:null,setItem(k,v){d[k]=String(v);window.name=JSON.stringify(d)}}});
const h=document.querySelector('header'),b=document.createElement('button');b.textContent='刷新 · 第 '+__V__+' 版';b.id='pbRefresh';b.title='取最新提交的版本。不会自动更新';b.onclick=()=>location.reload();h.insertBefore(b,h.children[1]);
const f=document.createElement('span');f.id='pbNote';f.textContent='内容由作者提供，本站未核实　·　标记只留在这个标签页，要保存请导出批注';document.querySelector('footer').insertBefore(f,document.querySelector('footer').lastElementChild);
addEventListener('click',e=>{const a=e.target.closest&&e.target.closest('a[href]');if(a&&!a.download&&!/^https?:/.test(a.getAttribute('href')))e.preventDefault()},true)})();
"""


def page(store, nonce, token=None, account=None, region=None, bid=None):
    """套固定模板生成网页；没有权限或不存在返回 None。"""
    if not re.fullmatch(r"[\w-]{16,64}", nonce or ""):
        return None
    if token is not None:
        s = store.db.execute("SELECT org, id FROM thesis_share WHERE token=?", (token,)).fetchone()
        t = store._team_by_org(s["org"]) if s else None
        r = t.execute("SELECT * FROM thesis_board WHERE id=?", (s["id"],)).fetchone() if t is not None else None
        region = r["region"] if r else None
    elif not account or not region or not store.can_access(account, region):
        return None
    try:
        _, t, sb = _place(store, region)
        r = _board(t, region, s["id"] if token is not None else bid)
    except ValueError:
        return None
    with open(sb.path("thesis/" + _files(t, r["id"], r["version"])[T.VIEW][0]), encoding="utf-8") as f:
        data = f.read().replace("<", "\\u003c")
    with open(TEMPLATE, encoding="utf-8") as f:
        a, b = f.read().split("{{DB}}", 1)
    a = a.replace("{{TITLE}}", html.escape(r["title"]))
    if not b.startswith(MARK):
        return None
    return (a + '<script id="db" type="application/json">' + data + f'</script><script nonce="{nonce}">'
            + SHIM.replace("__V__", str(int(r["version"]))) + b[len(MARK):])


def mine(store, account) -> list:
    """这个账号所在团队的全部板，给网站列表用。"""
    out = []
    for r in store.db.execute("SELECT r.id FROM region_index r JOIN org_members m ON m.org_id=r.org_id WHERE m.account_id=?", (account,)).fetchall():
        try:
            out += listing(store, r["id"], account)["boards"]
        except ValueError:
            pass
    return sorted(out, key=lambda x: -x["updated"])


def bill(db, org, settle=False, now=None) -> dict:
    """KT-5-5：买过的存储量用完才续，默认只预览。在 member.transact 里调用。"""
    now = time.time() if now is None else now
    n, credit = _used(db, org), _credit(db, org, now)
    due = n > T.FREE and not credit and not _exempt(db, org)
    points, days = T.charge(n) if due else (0, credit // (n - T.FREE) // 86400 if n > T.FREE else None)
    fund = member.policy(db, org)["fund"]
    out = {"org": org, "bytes": n, "points": points, "days": days, "fund": fund, "settled": False}
    if fund < points:
        return dict(out, error="insufficient_funds")
    if settle and points:
        _buy(db, org, n, now)
        out.update(settled=True, fund=fund - points)
    return out


def bill_all(store, settle=False) -> list:
    orgs = [r[0] for r in store.db.execute("SELECT org FROM thesis_use WHERE bytes>?", (T.FREE,)).fetchall()]
    return [member.transact(store.db, bill, store.db, o, settle) for o in orgs]

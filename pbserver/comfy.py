# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""ComfyUI 工作流的存放和展示（CU-5、CU-6、PBS-52）。只核对签名和格式、存、取、画静态页面；不应用 diff，不运行。"""

from __future__ import annotations

import html
import re
import secrets
import time

from pbcore import comfy as C

from .thesis import _place

MAX_FLOWS, MAX_TOTAL, KEEP = 100, 20 * 1024 * 1024, 20      # 每团队个数、每团队字节数、每个工作流的版本数
SCHEMA = """
CREATE TABLE IF NOT EXISTS comfy_flow(id TEXT PRIMARY KEY, region TEXT, name TEXT, account TEXT, created REAL, updated REAL, version INTEGER, UNIQUE(region, name));
CREATE TABLE IF NOT EXISTS comfy_ver(id TEXT, v INTEGER, account TEXT, t REAL, intent TEXT, size INTEGER, doc TEXT, PRIMARY KEY(id, v));
"""


def _flow(t, region, name):
    r = t.execute("SELECT * FROM comfy_flow WHERE region=? AND name=?", (region, name if isinstance(name, str) else "")).fetchone()
    if r is None:
        raise ValueError("not_found")
    return r


def push(store, region, account, pub: bytes, m, now=None) -> dict:
    now = time.time() if now is None else now
    _, t, _ = _place(store, region)
    text, name, base = m.get("doc"), m.get("name"), m.get("base")
    if not isinstance(text, str) or type(base) is not int or not C.good_name(name):
        raise ValueError("bad_request")
    doc = C.loads(text)
    p = C.unseal(doc)
    if p["name"] != name or p["pk"] != bytes(pub).hex():   # 只收当前这台设备自己签的
        raise ValueError("bad_signature")
    if C.having(p["findings"], "block"):
        raise C.ComfyError("blocked", "含绝对路径或疑似密钥", findings=C.having(p["findings"], "block"))
    text = C.canon(doc)
    size = len(text.encode("utf-8"))
    t.execute("BEGIN IMMEDIATE")
    try:
        r = t.execute("SELECT * FROM comfy_flow WHERE region=? AND name=?", (region, name)).fetchone()
        if r is None and base:
            raise ValueError("not_found")
        if r is not None and r["version"] != base:
            raise C.ComfyError("stale" if base else "exists", version=r["version"])
        if r is not None:
            old = C.loads(t.execute("SELECT doc FROM comfy_ver WHERE id=? AND v=?", (r["id"], base)).fetchone()["doc"])
            if old["files"] == doc["files"]:
                t.execute("ROLLBACK")
                return {"ok": True, "flow": r["id"], "version": base, "unchanged": True}
        elif t.execute("SELECT COUNT(*) FROM comfy_flow").fetchone()[0] >= MAX_FLOWS:
            raise ValueError("too_many")
        fid, v = (r["id"], base + 1) if r is not None else ("c" + secrets.token_hex(6), 1)
        t.execute("DELETE FROM comfy_ver WHERE id=? AND v<=?", (fid, v - KEEP))
        if t.execute("SELECT COALESCE(SUM(size),0) FROM comfy_ver").fetchone()[0] + size > MAX_TOTAL:
            raise ValueError("full")
        if r is None:
            t.execute("INSERT INTO comfy_flow VALUES (?,?,?,?,?,?,?)", (fid, region, name, account, now, now, v))
        else:
            t.execute("UPDATE comfy_flow SET updated=?, version=? WHERE id=?", (now, v, fid))
        t.execute("INSERT INTO comfy_ver VALUES (?,?,?,?,?,?,?)", (fid, v, account, now, p["intent"], size, text))
        t.execute("COMMIT")
    except Exception:
        if t.in_transaction:
            t.execute("ROLLBACK")
        raise
    return {"ok": True, "flow": fid, "version": v}


def listing(store, region) -> dict:
    _, t, _ = _place(store, region)
    return {"ok": True, "flows": [{"flow": r["id"], "region": region, "name": r["name"], "version": r["version"], "updated": r["updated"]}
                                  for r in t.execute("SELECT * FROM comfy_flow WHERE region=? ORDER BY updated DESC", (region,))],
            "used": t.execute("SELECT COALESCE(SUM(size),0) FROM comfy_ver").fetchone()[0], "limit": MAX_TOTAL}


def get(store, region, name) -> dict:
    _, t, _ = _place(store, region)
    r = _flow(t, region, name)
    return {"ok": True, "flow": r["id"], "version": r["version"],
            "doc": t.execute("SELECT doc FROM comfy_ver WHERE id=? AND v=?", (r["id"], r["version"])).fetchone()["doc"]}


def log(store, region, name) -> dict:
    _, t, _ = _place(store, region)
    r = _flow(t, region, name)
    return {"ok": True, "flow": r["id"], "versions": [dict(x) for x in t.execute(
        "SELECT v AS version, t AS at, intent, size FROM comfy_ver WHERE id=? ORDER BY v DESC", (r["id"],))]}


def delete(store, region, account, name) -> dict:
    _, t, _ = _place(store, region)
    r = _flow(t, region, name)
    if r["account"] != account:
        raise ValueError("not_owner")
    _drop(t, r["id"])
    return {"ok": True, "deleted": name}


def _drop(t, fid) -> None:
    t.execute("DELETE FROM comfy_ver WHERE id=?", (fid,))
    t.execute("DELETE FROM comfy_flow WHERE id=?", (fid,))


def forget(store, account) -> None:
    """注销账号：删掉这个人建的工作流；他给别人的工作流交过的版本留着，去掉账号。"""
    for (org,) in store.db.execute("SELECT org_id FROM teams").fetchall():
        t = store._team_by_org(org)
        if t is None:
            continue
        for r in t.execute("SELECT id FROM comfy_flow WHERE account=?", (account,)).fetchall():
            _drop(t, r["id"])
        t.execute("UPDATE comfy_ver SET account='' WHERE account=?", (account,))


# ------------------------------------------------------------------ 给主页：静态页面，没有脚本

def mine(store, account) -> list:
    out = []
    for r in store.db.execute("SELECT r.id FROM region_index r JOIN org_members m ON m.org_id=r.org_id WHERE m.account_id=?", (account,)).fetchall():
        try:
            out += listing(store, r["id"])["flows"]
        except ValueError:
            pass
    return sorted(out, key=lambda x: -x["updated"])


W, GAP_X, GAP_Y, LINE, SHOW, MAX_DRAW = 230, 90, 26, 17, 8, 400
CSS = """body{margin:0;background:#0b121c;color:#e2ecf5;font:15px/1.7 system-ui,sans-serif}main{max-width:1200px;margin:auto;padding:28px 20px 60px}
a{color:#b8ebfa}h1{font-size:24px;margin:.2em 0}h2{font-size:17px;margin:2em 0 .5em}small,.dim{opacity:.7}.graph{overflow:auto;border:1px solid #24364a;border-radius:10px;background:#0e1826;max-height:75vh}
table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:5px 12px 5px 0;border-bottom:1px solid #1d2c3d;vertical-align:top;overflow-wrap:anywhere}
.vers a,.vers b{display:inline-block;margin:0 10px 6px 0}.add{color:#7fe0a3}.chg{color:#f3d27a}.del{color:#f0908a}
svg text{font:12px system-ui,sans-serif;fill:#c9d7e4}svg .t{font-weight:600;fill:#fff}svg .c{fill:#8fa6bb;font-size:11px}"""


def _short(x, n) -> str:
    x = " ".join(str(x).split())
    return html.escape(x if len(x) <= n else x[:n - 1] + "…")


def _columns(w) -> dict:
    """每个节点放在它全部来源的右边一列。提交时已核对过没有环。"""
    col, stack = {}, list(w)
    while stack:
        k = stack[-1]
        ds = {v[0] for v in w[k]["inputs"].values() if C.is_link(v)}
        todo = [d for d in ds if d not in col]
        if k not in col and todo:
            stack += todo
        else:
            stack.pop()
            col.setdefault(k, max((col[d] + 1 for d in ds), default=0))
    return col


def svg(w, ch) -> str:
    col, ys, at = _columns(w), {}, {}
    for k in sorted(w, key=lambda k: (col[k], len(k), k)):
        n = min(len(w[k]["inputs"]), SHOW) + (len(w[k]["inputs"]) > SHOW)
        h, y = 46 + n * LINE, ys.get(col[k], 16)
        at[k] = (16 + col[k] * (W + GAP_X), y, h)
        ys[col[k]] = y + h + GAP_Y
    width, height = 32 + (max(col.values()) + 1) * (W + GAP_X) - GAP_X, max(ys.values())
    lines, boxes = [], []
    for k, (x, y, h) in at.items():
        n = w[k]
        tone = "#4fbf7c" if k in ch["added"] else "#d9b552" if k in ch["changed"] else "#35506b"
        rows = []
        for j, (i, v) in enumerate(n["inputs"].items()):
            yy = y + 54 + min(j, SHOW) * LINE
            if C.is_link(v):
                sx, sy, _ = at[v[0]]
                a, b, c, d = sx + W, sy + 22, x, yy - 4
                lines.append(f'<path d="M{a} {b}C{a + 45} {b} {c - 45} {d} {c} {d}"/>')
            if j < SHOW:
                rows.append(f'<text x="{x + 12}" y="{yy}">{_short(i, 16)}{"" if C.is_link(v) else "：" + _short(v, 17)}</text>')
        if len(n["inputs"]) > SHOW:
            rows.append(f'<text class="c" x="{x + 12}" y="{y + 54 + SHOW * LINE}">还有 {len(n["inputs"]) - SHOW} 项</text>')
        title = (n.get("_meta") or {}).get("title") or n["class_type"]
        boxes.append(f'<rect x="{x}" y="{y}" width="{W}" height="{h}" rx="9" fill="#152437" stroke="{tone}" stroke-width="{1 if tone == "#35506b" else 2}"/>'
                     f'<text class="t" x="{x + 12}" y="{y + 19}">{_short(title, 24)}</text><text class="c" x="{x + 12}" y="{y + 35}">#{_short(k, 10)} · {_short(n["class_type"], 24)}</text>' + "".join(rows))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="节点图">'
            f'<g fill="none" stroke="#5f86a8" stroke-width="1.5">{"".join(lines)}</g>{"".join(boxes)}</svg>')


def page(store, account, region, fid, v=None):
    """没有权限或不存在返回 None。"""
    if not account or not region or not store.can_access(account, region):
        return None
    try:
        _, t, _ = _place(store, region)
    except ValueError:
        return None
    r = t.execute("SELECT * FROM comfy_flow WHERE id=? AND region=?", (fid or "", region)).fetchone()
    if r is None or v is not None and not re.fullmatch(r"[0-9]{1,9}", v):
        return None
    v = r["version"] if v is None else int(v)
    vers = t.execute("SELECT v, t, intent FROM comfy_ver WHERE id=? ORDER BY v DESC", (r["id"],)).fetchall()
    doc = lambda n: (x := t.execute("SELECT doc FROM comfy_ver WHERE id=? AND v=?", (r["id"], n)).fetchone()) and C.unseal(C.loads(x["doc"]))
    p = doc(v)
    if not p:
        return None
    prev = doc(v - 1)
    w, e = p["workflow"], html.escape
    ch = C.changes(prev["workflow"], w) if prev else {"added": [], "removed": [], "changed": []}
    out = [f"<h1>{e(r['name'])}</h1><p class=dim>第 {v} 版 · {len(w)} 个节点{' · ' + e(p['intent']) if p['intent'] else ''}</p>"
           "<p class=dim>内容由团队成员提交，本站未核实，也不运行。调整和打包在轻量客户端里做（pb comfy）。</p>",
           "<p class=vers>" + "".join(f"<b>第 {x['v']} 版</b>" if x["v"] == v else f'<a href="?v={x["v"]}" title="{e(x["intent"])}">第 {x["v"]} 版</a>' for x in vers) + "</p>"]
    if not w:
        out.append("<p>空白工作流。</p>")
    elif len(w) > MAX_DRAW:
        out.append(f"<p>节点超过 {MAX_DRAW} 个，不画图。</p>")
    else:
        out.append(f"<div class=graph>{svg(w, ch)}</div>")
    if prev:
        sep = lambda ks, cls, word: f"<span class={cls}>{word} {len(ks)}</span>" + (f"：{e('、'.join('#' + k for k in ks[:40]))}" if ks else "")
        out.append("<h2>与上一版相比</h2><p>" + "<br>".join((sep(ch["added"], "add", "新增"), sep(ch["changed"], "chg", "修改"), sep(ch["removed"], "del", "删除"))) + "</p>")

    def table(title, head, rows):
        if rows:
            out.append(f"<h2>{title}</h2><table><tr>{''.join(f'<th>{h}' for h in head)}</tr>" + "".join("<tr>" + "".join(f"<td>{_short(c, 300)}</td>" for c in row) + "</tr>" for row in rows) + "</table>")
    table("可调参数", ("名称", "节点 / 输入", "类型", "现值", "范围"),
          [(k, f"#{x['node']} / {x['input']}", x["type"], w[x["node"]]["inputs"][x["input"]], f"{x.get('min', '')} – {x.get('max', '')}" if {"min", "max"} & set(x) else "") for k, x in sorted(p["params"].items())])
    table("模型文件", ("文件",), [(m,) for m in p["requires"]["models"]])
    table("自定义节点来源", ("仓库", "提交", "节点"), [(c["repo"], c["commit"], "、".join(c["classes"])) for c in p["requires"]["custom_nodes"]])
    table("执行前要核对", ("节点", "输入", "说明"), [("#" + f.get("node", ""), f.get("input", ""), f["message"]) for f in p["findings"][:200]])
    return (f'<!doctype html><html lang="zh-CN"><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>{e(r["name"])} · ComfyUI 工作流</title>'
            f'<style>{CSS}</style><main><p><a href="/comfy">← 全部工作流</a></p>{"".join(out)}</main></html>')

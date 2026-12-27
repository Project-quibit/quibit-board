#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
命题循环：用公开数据检验命题 → 通过的登记为基石 → 由基石提出下一命题 → 再检验。
模型负责提命题、写方案、写分析；程序负责记状态、核哈希、比对两套结果、按锁定的规则判定、改判后传播、决定停不停。模型不能自己宣布通过。
  python loop.py init    <课题目录> [--rounds 6] [--alpha 0.05] [--stall 2] [--spend 均分|递减]
  python loop.py propose <课题目录>                列出现有基石可走的方向和驱动给的线索，供模型写候选
  python loop.py add     <课题目录> <候选.json>     候选入队（没选中的也留档）
  python loop.py lock    <课题目录> <方案.md>       锁定本轮方案；方案里的 ```json 块是唯一的分析与判定依据
  python loop.py judge   <课题目录> <命题号>        核哈希，比对两套程序，按锁定规则判定，通过才登记基石
  python loop.py hold    <课题目录> <方案.md>       循环停下后，锁定留出复验方案：每块有效基石在从未用过的数据里各验一次
  python loop.py confirm <课题目录> <方案.md>       判定留出复验；被否定的基石自动改判并向下传播
  python loop.py demote  <课题目录> <命题号> <原因>  基石改判，所有由它推出的命题自动转为待重审
  python loop.py limit   <课题目录> <命题号> <说明>  基石的数字成立、但解释要收窄时，附上限制；白板和稿件必须带着它写
  python loop.py shelve  <课题目录> <候选号> <原因>  候选搁置，例如按现有标准误把握度不到一半
  python loop.py status  <课题目录>                进度、剩余显著性额度、是否该停
状态在 board/loop.json，换会话、压缩上下文后照样能接着跑。规则说明见 references/loop.md。
"""
import datetime, hashlib, io, json, math, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from common import *
OPS = {"复验": "在新数据里重做一次，先确认地基", "后果": "它若成立，会带来什么可测的结局", "剂量": "暴露越重，结局是否越重", "消退": "原因去掉以后，结局是否跟着消失", "阴性对照": "换一个不该有关系的结局或暴露，关系应当消失", "替代解释": "把最可能的另一种解释控制掉，关系是否还在", "调节": "在哪些人身上更强或更弱", "中介": "经过哪一步起作用", "可改变": "哪个能干预的因素会让它变小", "推广": "换人群、年代或国家是否还成立"}
now = lambda: datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
alpha = lambda L, n: L["alpha"] / L["max_rounds"] if L.get("spend") == "均分" else L["alpha"] / (n * (n + 1))  # 第 n 轮的额度。均分：轮数事先定死；递减：轮数不定，跑多少轮总和都不超过 alpha
def spec(md, hold=False):
    m = re.search(r"```json\s*\n(.*?)\n```", io.open(md, encoding="utf-8").read(), re.S); assert m, "方案里没有 ```json 判定块"; s = json.loads(m[1])
    for k in () if hold else ("id", "parent", "op", "claim", "kill", "tests"): assert s.get(k) not in (None, ""), "判定块缺 " + k
    assert hold or s["op"] in OPS, "未知方向 " + s["op"]; P = [t for t in s["tests"] if t["role"] == "主要"]; assert P, "没有主要检验"
    for t in s["tests"]: assert t["role"] in ("主要", "对照", "描述") and t.get("key") and t.get("data"), t
    for t in P: assert t.get("side") in (">", "<") and t.get("min") is not None, "主要检验要写方向 side 和最小有意义差异 min：" + t["key"]
    for t in s["tests"]: assert t["role"] != "对照" or t.get("margin"), "对照要写等效界值 margin：" + t["key"]
    return s
def ancestors(L, i): p = [x for r in L["rounds"] if r["id"] == i for x in r["parent"]]; return set(p) | {z for x in p for z in ancestors(L, x)}
def children(L, i): return [r["id"] for r in L["rounds"] if i in ancestors(L, r["id"])]
def stop(L):
    """返回停止原因；没有就返回空"""
    n = len(L["rounds"]); J = [r for r in L["rounds"] if r.get("verdict")]; t = 0
    for r in reversed(J):
        if r["verdict"] == "支持": break
        t += 1
    if n >= L["max_rounds"] and all(r.get("verdict") for r in L["rounds"]): return f"已到轮数上限 {L['max_rounds']}"
    if t >= L["stall"]: return f"连续 {t} 轮没有新基石"
    if J and not any(b["state"] == "有效" for b in L["bases"].values()): return "没有有效基石"
    return ""
def judge(s, A, B, al):
    """只看锁定的规则和两套结果。返回 (判定, 逐项说明)"""
    N = []; v = {}; bad = []
    for t in s["tests"]:
        k = t["key"]; assert k in A and k in B, "结果缺检验 " + k; a, b = A[k], B[k]; e, se, lo, hi, p = (float(a[c]) for c in ("est", "se", "lo", "hi", "p")); d = abs(e - float(b["est"])) / se; ds = abs(se - float(b["se"])) / se
        if d > .1 or ds > .05: bad.append(f"{k} 两套程序不一致：估计差 {d:.2f} 个标准误，标准误差 {ds:.0%}")
        if t["role"] == "主要":
            g = 1 if t["side"] == ">" else -1; m = t["min"]; v[k] = "通过" if g * e >= m and g * e > 0 and p < al else "否定" if max(g * lo, g * hi) < m or max(g * lo, g * hi) < 0 else "不足"; N.append(f"{k}：{v[k]}，{e:.4g}（{lo:.4g}，{hi:.4g}），P={p:.2g}，门槛 {al:.4g}，最小差异 {m}")
        elif t["role"] == "对照":
            q = "干净" if -t["margin"] < lo and hi < t["margin"] else "失守" if (lo > 0 or hi < 0) and abs(e) >= t["margin"] else "不能排除"; v["*" + k] = q; N.append(f"{k}（对照）：{q}，{e:.4g}（{lo:.4g}，{hi:.4g}），界值 ±{t['margin']}")
    P = [x for k, x in v.items() if k[0] != "*"]; C = [x for k, x in v.items() if k[0] == "*"]
    if bad: return "作废", bad + N
    r = "支持" if all(x == "通过" for x in P) else "不支持" if "否定" in P and "通过" not in P else "未定"
    if r == "支持" and "失守" in C: r = "未定"; N.append("对照失守，不能登记基石")
    return r, N
def main():
    sys.stdout.reconfigure(encoding="utf-8"); a = sys.argv[1:]
    if len(a) < 2: sys.exit(__doc__)
    c, R = a[0], os.path.abspath(a[1]); f = os.path.join(R, "board", "loop.json"); L = load(f); o = lambda k, d: type(d)(a[a.index(k) + 1]) if k in a else d
    if c == "init":
        assert not L, "已有 loop.json，不覆盖"; q = o("--spend", "均分"); assert q in ("均分", "递减"), "--spend 只能是 均分 或 递减"; dump(dict(alpha=o("--alpha", .05), spend=q, max_rounds=o("--rounds", 6), stall=o("--stall", 2), created=now(), bases={}, queue=[], rounds=[], log=[]), f); return print("已建", f)
    assert L, "先运行 init"; say = lambda t: L["log"].append(f"{now()} {t}")
    if c == "propose":
        for i, b in L["bases"].items():
            if b["state"] == "有效": u = {r["op"] for r in L["rounds"] if i in r["parent"]}; print(f"\n基石 {i}：{b['claim']}" + "".join(f"\n  限制：{t}" for t in b.get("limits", []))); [print(f"  {'已走' if k in u else '可走'} {k}：{t}") for k, t in OPS.items()]
        q = [x for x in L["queue"] if x["state"] == "候选"]; print("\n候选：") if q else None; [print(f"  {x['id']} [{x['op']}←{'、'.join(x['parent'])}] {x['total']} 分 {x['claim']}") for x in sorted(q, key=lambda x: -x["total"])]
        m = load(os.path.join(R, "literature", "drivers", "合并线索.json"), []); m = m.get("clues", []) if isinstance(m, dict) else m; [print(f"  线索 {x['kind']}：{x['text'][:70]}（{x['n_tools']} 个工具）") for g in ("薄弱主题", "新近主题") for x in [y for y in m if y.get("kind") == g][:6]]; return
    if c == "add":
        for x in load(a[2]):
            assert x["op"] in OPS and x["claim"] and x["kill"] and set(x["score"]) == {"决断", "数据", "新颖"} and all(0 <= v <= 2 for v in x["score"].values()), x; assert all(p in L["bases"] and L["bases"][p]["state"] == "有效" for p in x["parent"]) or (x["op"] == "复验" and not L["bases"]), "只能从有效基石推出：" + x["id"]; assert x["id"] not in {q["id"] for q in L["queue"]}, "编号重复 " + x["id"]
            x.update(total=sum(x["score"].values()), state="候选" if min(x["score"]["决断"], x["score"]["数据"]) > 0 else "搁置", added=now()); L["queue"].append(x); print(x["state"], x["id"], x["total"], x["claim"])
        say(f"候选入队 {len(load(a[2]))} 条")
    if c == "lock":
        s = spec(a[2]); r = stop(L); assert not r, "循环已停：" + r; assert not [x for x in L["rounds"] if not x.get("verdict")], "上一轮还没判定"; assert all(L["bases"].get(p, {}).get("state") == "有效" for p in s["parent"]) or s["op"] == "复验", "母命题不是有效基石"; q = [x for x in L["queue"] if x["state"] == "候选"]; h = next((x for x in q if x["id"] == s["id"]), None); assert h, "方案的命题不在候选里"
        t = max(x["total"] for x in q); assert h["total"] == t or s.get("why_not_top"), f"不是最高分候选（{h['total']}<{t}），要在判定块写 why_not_top"; assert h["claim"] == s["claim"] and h["op"] == s["op"], "方案的命题与候选不一致"
        for t in s["tests"]: assert not os.path.exists(os.path.join(R, "results", s["id"] + "_甲.tsv")), "结果已存在，不能再锁方案"
        n = len(L["rounds"]) + 1; z = sha(a[2]); io.open(os.path.splitext(a[2])[0] + ".sha256", "x", encoding="utf-8", newline="\n").write(f"{z} *{os.path.basename(a[2])}\n{now()}\n"); used = sorted({x["data"] for x in s["tests"]}); L["rounds"].append(dict(n=n, id=s["id"], op=s["op"], parent=s["parent"], claim=s["claim"], kill=s["kill"], plan=os.path.relpath(a[2], R).replace("\\", "/"), sha=z, locked=now(), alpha=alpha(L, n), data=used, reuse={d: sum(d in x["data"] for x in L["rounds"]) for d in used})); h["state"] = "已检验"; say(f"锁定 {s['id']} {z[:16]}"); print(f"第 {n} 轮已锁定 {z[:16]}，本轮门槛 {alpha(L, n):.4g}")
    if c == "judge":
        r = next(x for x in L["rounds"] if x["id"] == a[2]); p = os.path.join(R, r["plan"]); assert sha(p) == r["sha"], "方案在锁定后被改动"; assert not r.get("verdict"), "已判定过；改判用 demote"; T = [{x["key"]: x for x in tsv(os.path.join(R, "results", f"{r['id']}_{k}.tsv"))} for k in "甲乙"]; v, N = judge(spec(p), *T, r["alpha"]); print(v, *N, sep="\n  ")
        if v == "作废": say(f"{r['id']} 两套程序不一致，未判定"); dump(L, f); sys.exit(1)
        r.update(verdict=v, notes=N, judged=now(), results={k: sha(os.path.join(R, "results", f"{r['id']}_{k}.tsv"))[:16] for k in "甲乙"}); say(f"判定 {r['id']} {v}")
        if v == "支持": L["bases"][r["id"]] = dict(claim=r["claim"], state="有效", round=r["n"], review="两套程序复算", parent=r["parent"])
    if c == "demote":
        i, w = a[2], a[3]; assert i in L["bases"], "不是基石"; L["bases"][i].update(state="改判", why=w); K = children(L, i)
        for k in K:
            if k in L["bases"] and L["bases"][k]["state"] == "有效": L["bases"][k].update(state="待重审", why=f"上游 {i} 改判：{w}")
        for x in L["queue"]:
            if x["state"] == "候选" and any(L["bases"].get(p, {}).get("state") != "有效" for p in x["parent"]): x["state"] = "搁置"
        say(f"改判 {i}：{w}；连带 {K}"); print("待重审", K)
    if c == "hold":
        s = spec(a[2], hold=True); B = [k for k, b in L["bases"].items() if b["state"] == "有效"]; used = {d for r in L["rounds"] for d in r["data"]}; P = [t for t in s["tests"] if t["role"] == "主要"]; assert not L.get("hold"), "已锁过留出复验；同一份留出数据只能用一次"; assert sorted(t["base"] for t in P) == sorted(B), "主要检验要与有效基石一一对应"; assert not used & {t["data"] for t in s["tests"]}, "留出数据在循环里用过"
        z = sha(a[2]); io.open(os.path.splitext(a[2])[0] + ".sha256", "x", encoding="utf-8", newline="\n").write(f"{z} *{os.path.basename(a[2])}\n{now()}\n"); L["hold"] = dict(plan=os.path.relpath(a[2], R).replace("\\", "/"), sha=z, locked=now(), alpha=L["alpha"] / len(P)); say("锁定留出复验 " + z[:16]); print("已锁定", z[:16], f"每项门槛 {L['alpha'] / len(P):.4g}")
    if c == "confirm":
        h = L["hold"]; p = os.path.join(R, h["plan"]); assert sha(p) == h["sha"], "方案在锁定后被改动"; assert not h.get("judged"), "已判定过"; s = spec(p, hold=True); T = [{x["key"]: x for x in tsv(os.path.join(R, "results", f"留出_{k}.tsv"))} for k in "甲乙"]; h["notes"] = []
        for t in s["tests"]:
            if t["role"] != "主要": continue
            v, N = judge(dict(tests=[t]), *T, h["alpha"]); assert v != "作废", N; b = L["bases"][t["base"]]; w = {"支持": "通过", "不支持": "被否定", "未定": "不足"}[v]; h["notes"].append(f"{t['base']} {w}：{N[0]}"); print(h["notes"][-1]); b["review"] += "；留出复验" + w
            if v == "不支持": b.update(state="改判", why="留出复验被否定"); [L["bases"][k].update(state="待重审", why="上游 " + t["base"] + " 改判") for k in children(L, t["base"]) if k in L["bases"]]
        h["judged"] = now(); say("留出复验 " + "；".join(x.split("：")[0] for x in h["notes"]))
    if c == "limit": assert a[2] in L["bases"], "不是基石"; L["bases"][a[2]].setdefault("limits", []).append(a[3]); say(f"限制 {a[2]}：{a[3]}")
    if c == "shelve": x = next(x for x in L["queue"] if x["id"] == a[2]); assert x["state"] == "候选", "不在候选里"; x.update(state="搁置", why=a[3]); say(f"搁置 {a[2]}：{a[3]}")
    if c == "status":
        for r in L["rounds"]: print(f"{r['n']} {r['id']} [{r['op']}←{'、'.join(r['parent']) or '文献'}] {r.get('verdict', '待判定')} {r['claim']}")
        n = len(L["rounds"]); [print(f"  限制 {k}：{t}") for k, b in L["bases"].items() for t in b.get("limits", [])]; print("基石", {k: b["state"] for k, b in L["bases"].items()}); print(f"已用显著性额度 {sum(r['alpha'] for r in L['rounds']):.4f} / {L['alpha']}，下一轮门槛 {alpha(L, n + 1):.4g}"); [print("  留出复验", t) for t in L.get("hold", {}).get("notes", [])]; print("数据复用", {d: sum(d in r["data"] for r in L["rounds"]) for d in sorted({d for r in L["rounds"] for d in r["data"]})}); print("该停：" + stop(L) if stop(L) else "可以继续"); return
    dump(L, f)
if __name__ == "__main__":
    try: main()
    except AssertionError as e: sys.exit("拒绝：" + str(e))

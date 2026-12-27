#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
自我纠偏：差错账本＋范围台账。一条差错要走完 登记 → 全查同类 → 变成检查 三步才算关闭。
  python correct.py log   <课题目录> <差错.json>              登记 [{id, what, where, type, by, how:[机制], cause, flips:[]}]
  python correct.py sweep <课题目录> <编号> <查了哪些> <又发现几处>   放宽到全部同类
  python correct.py close <课题目录> <编号> <新增的检查>         写明以后由哪个脚本或哪条规则挡住它；挡不住就写“只能人工：原因”
  python correct.py scope <课题目录> <台账.json>              核对范围划分 {partitions:[{name,total,included,excluded:[{why,n,reopen}]}], exhausted:[{what,query,date,reopen}]}
  python correct.py stats <课题目录>                          哪种机制发现了多少，下一条检查该写什么
  python correct.py gate  <课题目录>                          有没关闭的差错、对不上的台账或过期的“已没有”就返回 1
机制：执行反馈、换路重算、对照成文规则、核对范围划分、放宽范围、已知答案。理论与依据见 references/自我纠偏.md
"""
import collections, datetime, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from common import *
HOW = ("执行反馈", "换路重算", "对照成文规则", "核对范围划分", "放宽范围", "已知答案"); BY = ("原会话自查", "同模型新会话", "跨模型", "遍历检索", "人"); DAYS = 60
today = datetime.date.today; stamp = lambda: datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
def scope_issues(S):
    I = []
    for p in S.get("partitions", []):
        s = p["included"] + sum(e["n"] for e in p["excluded"])
        if s != p["total"]: I.append(f"{p['name']}：总数 {p['total']}，纳入加排除 {s}，差 {p['total'] - s}（{'有重叠' if s > p['total'] else '有遗漏'}）")
        w = [e["why"] for e in p["excluded"]]; I += [f"{p['name']}：排除理由重复 {x}" for x, n in collections.Counter(w).items() if n > 1]; I += [f"{p['name']}：“{e['why']}”没有写重开条件" for e in p["excluded"] if not e.get("reopen")]
    for x in S.get("exhausted", []):
        if not all(x.get(k) for k in ("query", "date", "reopen")): I.append(f"“{x['what']}”没有写检索式、日期或重开条件，不能说没有"); continue
        d = (today() - datetime.date.fromisoformat(x["date"])).days
        if d > DAYS: I.append(f"“{x['what']}”是 {d} 天前查的，要重查")
    return I
def main():
    sys.stdout.reconfigure(encoding="utf-8"); a = sys.argv[1:]
    if len(a) < 2: sys.exit(__doc__)
    c, R = a[0], os.path.abspath(a[1]); f, g = (os.path.join(R, "center", x) for x in ("errors.json", "scope.json")); L = load(f, []); by = {str(x["id"]): x for x in L}
    if c == "log":
        for x in load(a[2]):
            assert x.get("what") and x.get("where") and x.get("type"), x; assert x.get("by") in BY, f"by 只能是 {BY}"; assert x.get("how") and set(x["how"]) <= set(HOW), f"how 只能取 {HOW}"; assert str(x["id"]) not in by, f"编号重复 {x['id']}"; x.setdefault("state", "待全查"); x["logged"] = stamp(); L.append(x); by[str(x["id"])] = x
        dump(L, f); print("账本", len(L), "条")
    if c == "sweep": x = by[a[2]]; assert len(a[3]) >= 6, "写清查了哪些范围"; x.update(sweep=dict(range=a[3], found=int(a[4]), at=stamp()), state="待建检查"); dump(L, f); print(a[2], "已全查，又发现", a[4], "处")
    if c == "close": x = by[a[2]]; assert x.get("sweep"), "还没全查同类，不能关闭"; assert os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), a[3].split()[0])) or a[3].startswith(("只能人工：", "规则：")), "写脚本名、“规则：…”或“只能人工：…”"; x.update(check=a[3], state="已关闭", closed=stamp()); dump(L, f); print("已关闭", a[2])
    if c == "scope": dump(load(a[2]), g); I = scope_issues(load(g)); print(*(I or ["台账对得上"]), sep="\n")
    if c == "stats":
        H = {h: dict(only=0, any=0, share=0.) for h in HOW}; T = collections.Counter(x["type"] for x in L)
        for x in L:
            for h in x["how"]: H[h]["any"] += 1; H[h]["share"] += 1 / len(x["how"]); H[h]["only"] += len(x["how"]) == 1
        print("机制\t只靠它\t涉及它\t平分份额"); [print(f"{h}\t{v['only']}\t{v['any']}\t{v['share']:.1f}") for h, v in H.items()]; print("谁发现", dict(collections.Counter(x["by"] for x in L))); print("改判", sum(len(x.get("flips", [])) for x in L), "条"); print("全查又带出", sum(x.get("sweep", {}).get("found", 0) for x in L), "处")
        N = [t for t, n in T.most_common() if n >= 2 and any(x["type"] == t and (not x.get("check") or x["check"].startswith("只能人工")) for x in L)]; print("同类出过两次以上、还没有自动检查：", "、".join(N) or "无")
    if c == "gate":
        I = [f"差错 {x['id']} {x['state']}：{x['what'][:40]}" for x in L if x["state"] != "已关闭"] + scope_issues(load(g, {})); print(*(I or ["没有未了的差错，台账对得上"]), sep="\n"); sys.exit(bool(I))
if __name__ == "__main__":
    try: main()
    except AssertionError as e: sys.exit("拒绝：" + str(e))

#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
独立参照与停止判定：参照要不随执行者一起出错；停下要分清是额度用完、来源见底，还是真的没有新方向。
  python refs.py find  <检索式> [--not PMID,…]    检索式用 Europe PMC 写法，如 TITLE:(diabetes) AND TITLE:(myopia OR "myopia")。找同题系统综述作已知答案：标撤稿，列两两共用的参考文献，共用多的不算两份
  python refs.py check <课题目录>                 查 center/references.json：每个要核对的对象有没有真正独立的参照
  python refs.py cover <课题目录>                 命题循环走过哪些方向、还有哪些空着；有 center/outside.json 时估计没想到的有多少
references.json：{executor:{maker, upstream:[…]}, items:[{target, kind, source, maker, upstream:[…]}]}，kind 取 原始文件、另一路径、规则、已知答案
outside.json：[{claim, by, match}]，由没看过候选清单的人或另一种模型提出；match 写对上的候选号，没有就留空。说明见 references/独立参照与停止.md
"""
import collections, itertools, math, os, sys, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from common import *; import loop
KIND = ("原始文件", "另一路径", "规则", "已知答案")
def judge(ex, it):
    """返回 (是否独立, 理由)。另一路径要求换人且上游不重合；规则须在看结果前写定；原始文件和已知答案只要求出处不是执行者自己。"""
    if it["kind"] not in KIND: return False, "没有这种参照：" + it["kind"]
    if not it.get("source"): return False, "没写出处"
    same = set(it.get("upstream", [])) & set(ex.get("upstream", [])); own = it.get("maker") == ex.get("maker")
    if it["kind"] == "规则": return (bool(it.get("locked")), "看结果前已锁定" if it.get("locked") else "规则没有事先锁定，会跟着结果改")
    if it["kind"] == "原始文件": return True, "直接回到原件"
    if own: return False, "出自执行者自己"
    if same: return False, "与执行者共用上游：" + "、".join(sorted(same))
    return True, "出处与执行者不同"
def cover(L, outside=()):
    """每块有效基石乘十个方向。格子：已检验、搁置（有理由）、候选、空白。"""
    G = {}
    for b, x in L.get("bases", {}).items():
        if x["state"] != "有效": continue
        for o in loop.OPS: G[b, o] = "空白"
        for q in L.get("queue", []):
            if b in q["parent"]: k = (b, q["op"]); s = "已检验" if q["state"] == "已检验" else "搁置" if q["state"] == "搁置" and q.get("why") else "候选"; r = ("空白", "候选", "搁置", "已检验"); G[k] = max(G[k], s, key=r.index)
    n = collections.Counter(G.values()); why = loop.stop(L); a = len(L.get("queue", [])); b = len(outside); m = sum(bool(x.get("match")) for x in outside); est = (a + 1) * (b + 1) / (m + 1) - 1 if b else None
    if n["空白"] or n["候选"]: v = ("额度或轮数用完，不是穷尽" if why else "还可以继续") + f"：{len(G)} 格里 {n['空白']} 格没登记、{n['候选']} 格待检验"
    elif not b: v = "格子都有交代，但格子是自己画的；请没看过清单的人或另一种模型另提一份再比"
    elif m < b: v = f"格子都有交代，外来的 {b} 条里仍有 {b - m} 条没想到，属于没发现，不是没有"
    else: v = "格子都有交代，外来的也都在清单里：在这套数据和方向内见底。写明边界，数据更新后重开"
    return dict(cells=len(G), count=dict(n), stop=why or "", verdict=v, outside=b, outside_new=b - m, est=est, blank=["%s %s" % k for k, s in G.items() if s == "空白"])
def find(q, ban=()):
    import review as R
    d = R.get("https://www.ebi.ac.uk/europepmc/webservices/rest/search?format=json&resultType=core&pageSize=25&query=" + urllib.parse.quote(f'({q}) AND (PUB_TYPE:"systematic review" OR PUB_TYPE:"meta-analysis" OR TITLE:"meta-analysis" OR TITLE:"systematic review")'))["resultList"]["result"]; X = [x for x in d if x.get("pmid") and x["pmid"] not in ban]
    if not X: return [], []
    C = {str(x["pmid"]): {str(v["pmid"] if isinstance(v, dict) else v) for f in ("references", "citedPmids") for v in (x.get(f) if isinstance(x.get(f), list) else [])} for x in R.get("https://icite.od.nih.gov/api/pubs?pmids=" + ",".join(x["pmid"] for x in X)).get("data", [])}
    O = [dict(pmid=x["pmid"], year=x.get("pubYear", ""), title=x["title"], open=x.get("isOpenAccess") == "Y" or x.get("inEPMC") == "Y", refs=len(C.get(x["pmid"], ())), retracted="retract" in (" ".join(x.get("pubTypeList", {}).get("pubType", [])) + x["title"]).lower()) for x in X]; P = [(len(C[a] & C[b]) / min(len(C[a]), len(C[b])), a, b) for a, b in itertools.combinations([o["pmid"] for o in O if len(C.get(o["pmid"], ())) >= 10], 2)]; return O, sorted(P, reverse=True)
def main():
    sys.stdout.reconfigure(encoding="utf-8"); a = sys.argv[1:]
    if len(a) < 2: sys.exit(__doc__)
    if a[0] == "find":
        O, P = find(a[1], a[a.index("--not") + 1].split(",") if "--not" in a else ()); [print(o["pmid"], o["year"], "已撤稿，不能用" if o["retracted"] else "有全文" if o["open"] else "无开放全文", f"参考文献 {o['refs']}", o["title"][:100]) for o in O]; P and print("共用参考文献最多：" + "；".join(f"{x} 与 {y} {s:.0%}" for s, x, y in P[:3]) + "\n共用最少：" + "；".join(f"{x} 与 {y} {s:.0%}" for s, x, y in P[-3:])); print("取纳入研究表作应收清单；被选作答案的综述不得再当检索种子"); return
    R = os.path.abspath(a[1]); J = lambda *n: os.path.join(R, *n)
    if a[0] == "check":
        X = load(J("center", "references.json"), None); assert X, "缺 center/references.json"; O = [dict(it, ok=ok, why=w) for it in X["items"] for ok, w in [judge(X["executor"], it)]]; T = collections.defaultdict(list); [T[o["target"]].append(o) for o in O]; bad = [t for t, v in T.items() if not any(o["ok"] for o in v)]; dump(dict(items=O, bad=bad), J("center", "references_check.json")); [print("独立" if o["ok"] else "不算", o["target"], "｜", o["kind"], o["source"], "｜", o["why"]) for o in O]; print("还没有独立参照：" + "、".join(bad) if bad else "每个对象至少有一份独立参照"); sys.exit(bool(bad))
    if a[0] == "cover":
        L = load(J("board", "loop.json"), None); assert L, "还没有命题循环"; c = cover(L, load(J("center", "outside.json"), []) or []); dump(c, J("center", "cover.json")); print(c["verdict"]); print("格子：" + "，".join(f"{k} {v}" for k, v in c["count"].items()) + (f"；停止原因：{c['stop']}" if c["stop"] else "")); c["est"] and print(f"按两份清单的重合，可提的方向约 {c['est']:.0f} 条（两份清单须互不知情，否则作废）"); return
    sys.exit(__doc__)
if __name__ == "__main__":
    try: main()
    except AssertionError as e: sys.exit("拒绝：" + str(e))

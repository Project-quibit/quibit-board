#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
矛盾打假：两条命题或两份结果对不上时，双方用同一张清单受审，再判断矛盾是真的，还是一方异常、口径不同或根本没有差别。
  python conflict.py find   <课题目录>             自动找：循环里同一命题的两个数据源、center/estimates.tsv 里同一问题的多个估计
  python conflict.py add    <课题目录> <矛盾.json>  手工立案 {id, question, sides:[甲,乙], others:[…]}
  python conflict.py check  <课题目录> <查证.json>  填受审结果 {id, 甲:{…}, 乙:{…}, same:{…}, harmonized:{…}}
  python conflict.py judge  <课题目录>             按规则判决，写 center/矛盾判决.tsv
每一方：name, est, se（或 lo、hi）, scale（log 或 linear）, source, years, pop, exposure, outcome, adjust
规则：先同等受审，后算差值，再看口径；哪一方的清单没填完都不判“对方异常”。说明见 references/引文审判与矛盾打假.md
"""
import datetime, json, math, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from common import *
CK = {"来源": "文献须在引文审判里清白；自己的结果须有锁定方案", "自洽": "估计、区间、P 值、人数相互对得上", "重算": "另一条路算过，或同题独立研究同向", "原始数据": "公开原表查过重复、错位和异常；没有公开就写不可得"}
DIM = ("人群", "年代", "暴露", "结局", "校正", "估计量"); OKS = ("通过", "不通过", "不可得"); P2 = lambda z: math.erfc(abs(z) / math.sqrt(2))
def se(s): return float(s["se"]) if s.get("se") else (float(s["hi"]) - float(s["lo"])) / 3.92
def rule(x):
    """返回 (判决, 理由, 下一步)。甲乙对称：交换两边，判决不变。"""
    A, B = x["sides"]; assert A.get("scale") == B.get("scale"), "两边尺度不同，先换算到同一尺度"; d = A["est"] - B["est"]; s = math.hypot(se(A), se(B)); z = d / s; p = P2(z); m = x.get("min", .1823 if A["scale"] == "log" else None); diff = f"差 {d:.3g}（{d - 1.96 * s:.3g}，{d + 1.96 * s:.3g}），P={p:.2g}"; ck = x.get("checks", {})
    if x.get("overlap"): diff += "；两边样本有重叠，按独立算的 P 不准"
    miss = [f"{A['name'] if k == '甲' else B['name']}·{c}" for k in "甲乙" for c in CK if ck.get(k, {}).get(c, {}).get("r") not in OKS or not ck[k][c].get("why")]
    if miss: return "未审完", "还没查：" + "、".join(miss), "按清单把两边都查完"
    bad = {k: [c for c in CK if ck[k][c]["r"] == "不通过"] for k in "甲乙"}; un = [k for k in "甲乙" if ck[k]["重算"]["r"] == "不可得"]
    if bad["甲"] and bad["乙"]: return "双方都不可用", f"甲 {bad['甲']}，乙 {bad['乙']}；{diff}", "两边都不作依据，另找资料"
    if bad["甲"] or bad["乙"]: k = "甲" if bad["甲"] else "乙"; return "异常结果", f"{(A if k == '甲' else B)['name']} 在{'、'.join(bad[k])}上不通过：" + "；".join(ck[k][c]["why"] for c in bad[k]), "停用这一方，另一方单独定级，不因对方出局而加分"
    if p >= .05:
        if m is not None and max(abs(d - 1.96 * s), abs(d + 1.96 * s)) < m: return "没有矛盾", diff + f"，差值小于有意义界值 {m:.3g}", "合并或并列报告"
        return "看似矛盾", diff + "，差别没有检出，也不能说相同", "不写“相反”“不一致”，补精度后再比"
    q = x.get("same", {}); nq = [k for k in DIM if k not in q]
    if nq: return "未审完", "口径没对完：" + "、".join(nq), "逐项写明两边是否一致"
    dif = [k for k in DIM if q[k] is not True]
    O = x.get("others") or []
    if len(O) >= 2:
        w = [1 / se(o) ** 2 for o in O]; mu = sum(a * o["est"] for a, o in zip(w, O)) / sum(w); Q = sum(a * (o["est"] - mu) ** 2 for a, o in zip(w, O)); t2 = max(0, (Q - len(O) + 1) / (sum(w) - sum(a * a for a in w) / sum(w))); w = [1 / (se(o) ** 2 + t2) for o in O]; mu = sum(a * o["est"] for a, o in zip(w, O)) / sum(w); out = [k for k, v in zip("甲乙", (A, B)) if P2((v["est"] - mu) / math.sqrt(se(v) ** 2 + t2 + 1 / sum(w))) < .05]
        diff += f"；同题其他 {len(O)} 项合并 {mu:.3g}"
        if len(out) == 1 and not dif: return "疑似异常", f"{(A if out == ['甲'] else B)['name']} 偏离同题其他研究；{diff}", "回到这一方的原件查原因；查不出就保留并注明，不删"
    if dif:
        h = x.get("harmonized")
        if not h: return "口径待统一", f"{diff}；不同之处：" + "、".join(f"{k}（{q[k]}）" for k in dif), "两边改成同一口径重算，再比一次"
        a, b = h["sides"]; e = a["est"] - b["est"]; t = math.hypot(se(a), se(b)); ph = P2(e / t); g = f"统一口径后差 {e:.3g}（{e - 1.96 * t:.3g}，{e + 1.96 * t:.3g}），P={ph:.2g}"
        if ph >= .05 and abs(e) < abs(d) / 2: return "口径造成", f"{diff}；{g}", "写明口径，两边可以并存"
        if ph >= .05: return "看似矛盾", f"{diff}；{g}，但缩小不到一半", "多半是精度下降，不能归因于口径"
        return "真实矛盾", f"{diff}；{g}", "把差别本身立成新命题，查是谁、在什么条件下不同"
    return "真实矛盾" if not un else "暂列真实矛盾", diff + ("；其中一方没有第二条路可核" if un else ""), "把差别本身立成新命题，查是谁、在什么条件下不同"
def find(R):
    O = []; B = load(os.path.join(R, "board", "loop.json"), {}) or {}
    for r in B.get("rounds", []):
        import re, io
        s = json.loads(re.search(r"```json\s*\n(.*?)\n```", io.open(os.path.join(R, r["plan"]), encoding="utf-8").read(), re.S)[1]); f = os.path.join(R, "results", r["id"] + "_甲.tsv")
        if not os.path.exists(f): continue
        T = {x["key"]: x for x in tsv(f)}; M = [t for t in s["tests"] if t["role"] == "主要"]
        for i, t in enumerate(M):
            for u in M[i + 1:]:
                if t["data"] != u["data"] and t.get("model") == u.get("model"): O.append(dict(id=f"{r['id']}:{t['data']}-{u['data']}", question=r["claim"], sides=[dict(name=q["data"], est=float(T[q["key"]]["est"]), se=float(T[q["key"]]["se"]), scale="log" if q.get("model") == "logit" else "linear", source=f"results/{r['id']}_甲.tsv", plan=r["plan"]) for q in (t, u)]))
    f = os.path.join(R, "center", "estimates.tsv"); G = {}
    if os.path.exists(f): [G.setdefault((x["question"], x["scale"]), []).append(dict(x, est=float(x["est"]), se=float(x["se"]))) for x in tsv(f)]
    for (q, _), V in G.items():
        for i, a in enumerate(V):
            for b in V[i + 1:]: O.append(dict(id=f"{q}:{a['name']}-{b['name']}", question=q, sides=[a, b], others=[v for v in V if v not in (a, b)]))
    return [x for x in O if P2((x["sides"][0]["est"] - x["sides"][1]["est"]) / math.hypot(*map(se, x["sides"]))) < .05 or x["sides"][0]["est"] * x["sides"][1]["est"] < 0], len(O)
def main():
    sys.stdout.reconfigure(encoding="utf-8"); a = sys.argv[1:]
    if len(a) < 2: sys.exit(__doc__)
    c, R = a[0], os.path.abspath(a[1]); f = os.path.join(R, "center", "conflicts.json"); L = load(f, {}); now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    if c == "find": X, n = find(R); print(f"比较 {n} 对，对不上的 {len(X)} 对"); [(L.setdefault(x["id"], dict(x, filed=now)), print(" ", x["id"], x["question"])) for x in X]
    if c == "add": [L.setdefault(x["id"], dict(x, filed=now)) for x in load(a[2])]
    if c == "check":
        for x in load(a[2]):
            o = L[x["id"]]; [o.setdefault("checks", {}).setdefault(k, {}).update(x[k]) for k in "甲乙" if k in x]; [o.update({k: x[k]}) for k in ("same", "harmonized", "overlap", "min", "others") if k in x]
            for k in "甲乙":
                for q, v in o.get("checks", {}).get(k, {}).items(): assert q in CK and v.get("r") in OKS and v.get("why"), f"{x['id']} {k} {q}：要写 r（{'、'.join(OKS)}）和 why"
    if c == "judge":
        T = []
        for i, x in L.items(): v, w, n = rule(x); x.update(verdict=v, why=w, next=n, judged=now); T.append([i, x["question"], v, w, n]); print(v, i, "|", w)
        write_tsv(os.path.join(R, "center", "矛盾判决.tsv"), ["编号", "问题", "判决", "理由", "下一步"], T)
    dump(L, f)
if __name__ == "__main__":
    try: main()
    except AssertionError as e: sys.exit("拒绝：" + str(e))

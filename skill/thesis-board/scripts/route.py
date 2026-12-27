#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
研究前后两端的决策：选题、方向理论、关键证据实验、论文选点。数据库就能论证的命题不进“关键证据实验”，一律交给命题循环。
  python route.py topics <课题目录>   给 center/topics.json 的候选题排序，缺项的不排
  python route.py theory <课题目录>   用已判定的命题核对 center/theory.json 里各理论，找最能分出高下的下一条命题
  python route.py experiment <课题目录>   核对 center/experiments.json，算样本量；数据库能答的退回
  python route.py papers <课题目录>   核对 center/papers.json 里每篇拟写论文的放行条件
  python route.py all    <课题目录>   全部跑一遍
结果写 center/route.json，供指挥中心显示。字段见 references/指挥中心.md
"""
import datetime, itertools, math, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from common import *
FRESH = 60; age = lambda d: (datetime.date.today() - datetime.date.fromisoformat(d)).days if d else 10**6
def Z(p):
    """标准正态分位数（二分法，免依赖）"""
    lo, hi = -8., 8.
    for _ in range(80): m = (lo + hi) / 2; lo, hi = (m, hi) if .5 * math.erfc(-m / math.sqrt(2)) < p else (lo, m)
    return lo
def size(d):
    """每组人数。两率 {type:两率,p1,p2} 或两均数 {type:两均数,diff,sd}，可带 icc 与 cluster、loss"""
    k = (Z(1 - d.get("alpha", .05) / 2) + Z(d.get("power", .8))) ** 2; n = k * (d["p1"] * (1 - d["p1"]) + d["p2"] * (1 - d["p2"])) / (d["p1"] - d["p2"]) ** 2 if d["type"] == "两率" else 2 * k * d["sd"] ** 2 / d["diff"] ** 2
    return math.ceil(math.ceil(n * (1 + (d.get("cluster", 1) - 1) * d.get("icc", 0))) / (1 - d.get("loss", 0)))
def props(R):
    P = load(os.path.join(R, "board", "propositions.json"), dict(chains=[])); L = load(os.path.join(R, "board", "loop.json"), {}) or {}; O = {c["id"]: c["H"] for c in chains(P)}
    for r in L.get("rounds", []): O[r["id"]] = dict(text=r["claim"], verdict=r.get("verdict"), loop=1, base=L["bases"].get(r["id"], {}).get("state"), limits=L["bases"].get(r["id"], {}).get("limits", []))
    for q in L.get("queue", []): O.setdefault(q["id"], dict(text=q["claim"], todo=q["state"], score=q["total"], loop=1))
    return O
def topics(R):
    O = []
    for t in load(os.path.join(R, "center", "topics.json"), []):
        lack = [n for k, n in (("question", "问题"), ("kill", "什么结果会推翻它"), ("data", "用什么数据"), ("query", "查新检索式"), ("searched", "查新日期")) if not t.get(k)]; lack += ["查新已过期"] if t.get("searched") and age(t["searched"]) > FRESH else []; s = t.get("score", {}); lack += ["三项评分"] if set(s) != {"决断", "数据", "新颖"} else []; total = s.get("决断", 0) * s.get("数据", 0) * s.get("新颖", 0) if not lack else 0   # 相乘：任何一项为零就不做
        O.append(dict(id=t["id"], question=t.get("question", ""), total=total, state="缺项" if lack else "放弃" if not total else "可选", lack=lack, score=s, near=t.get("near", ""), data=t.get("data", "")))
    return sorted(O, key=lambda x: -x["total"])
def theory(R):
    T = load(os.path.join(R, "center", "theory.json"), {}); P = props(R); th = {t["id"]: t for t in T.get("theories", [])}; pr = T.get("predictions", {}); O = {i: dict(id=i, name=t["name"], says=t["says"], hit=[], miss=[], silent=[]) for i, t in th.items()}; nxt = []
    for p, m in pr.items():
        v = (P.get(p) or {}).get("verdict"); got = {"支持": "是", "不支持": "否"}.get(v)
        for i in th: O[i]["hit" if got and m.get(i) == got else "miss" if got and m.get(i) in ("是", "否") else "silent"].append(p)
    live = [i for i in th if not O[i]["miss"]] or list(th)
    for p, m in pr.items():
        if (P.get(p) or {}).get("verdict") in ("支持", "不支持"): continue
        n = sum({m.get(a), m.get(b)} == {"是", "否"} for a, b in itertools.combinations(live, 2))
        if n: nxt.append(dict(id=p, text=(P.get(p) or {}).get("text", T.get("texts", {}).get(p, "")), split=n, says={i: m.get(i, "不表态") for i in live}, state=(P.get(p) or {}).get("verdict") or "未检验"))
    return dict(theories=[dict(o, state="有反证" if o["miss"] else "相容" if o["hit"] else "还没受检验") for o in O.values()], next=sorted(nxt, key=lambda x: (-x["split"], x["state"] != "未检验")))
def experiment(R):
    P = props(R); O = []
    for e in load(os.path.join(R, "center", "experiments.json"), []):
        h = P.get(e["prop"], {}); lack = [n for k, n in (("why_not_db", "为什么数据库答不了"), ("rivals", "至少两种相争的解释"), ("decisive", "什么结果分出高下"), ("design", "设计"), ("n", "样本量参数"), ("stop", "停止规则")) if not e.get(k)]; r = e.get("rivals") or []; lack += ["相争的解释须给出不同的预测"] if len(r) >= 2 and len({x["predicts"] for x in r}) < 2 or len(r) == 1 else []
        db = "已判定" if h.get("verdict") in ("支持", "不支持") else "数据已在手" if h.get("todo") and not h.get("loop") else  "命题循环能检验它" + ("，已判未定，补样本再验" if h.get("verdict") else "") if h.get("loop") else f"{h['gap']['level']} 级缺口，公开或简短申请即可取得" if h.get("gap", {}).get("level", 9) <= 3 else ""
        if db and not e.get("override"): st, w = "退回命题循环", [db]
        else: st, w = ("缺项", lack) if lack else ("可报批", [])
        O.append(dict(id=e["id"], prop=e["prop"], title=e.get("title", ""), state=st, lack=w, n=size(e["n"]) if e.get("n") else None, decisive=e.get("decisive", ""), design=e.get("design", ""), rivals=r, why=e.get("why_not_db", "")))
    return O
def papers(R):
    P = props(R); T = load(os.path.join(R, "center", "trial.json"), {}); C = load(os.path.join(R, "center", "conflicts.json"), {}); O = []
    for p in load(os.path.join(R, "center", "papers.json"), []):
        B = []; mainp = p.get("main", []); B += ["没有写主命题"] if not mainp else []
        for i in mainp + p.get("support", []):
            h = P.get(i); B += [f"没有命题 {i}"] if not h else [f"{i} 还没有判定"] if not h.get("verdict") else [f"主命题 {i} 判为未定"] if i in mainp and h["verdict"] == "未定" else []; B += [f"基石 {i} {h['base']}"] if h and h.get("base") in ("改判", "待重审") else []
            for l in (h or {}).get("limits", []): B += [f"{i} 的限制没有写进稿件：{l[:30]}"] if l not in p.get("limits_written", []) else []
        for c in p.get("cites", []): v = set((T.get(c) or {}).get("verdicts", {}).values()); B += [f"引文 {c} 没有洗清"] if v != {"清白"} else []
        B += [f"矛盾 {k} {x.get('verdict', '未审')}" for k, x in C.items() if set(p.get("conflicts", [])) & {k} and x.get("verdict") in (None, "未审完", "口径待统一", "疑似异常")]; B += ["没有查新检索式和日期"] if not p.get("query") or not p.get("searched") else ["查新已过期"] if age(p["searched"]) > FRESH else []; B += ["没有写与最近文献的差别"] if not p.get("differs") else []
        O.append(dict(id=p["id"], title=p["title"], angle=p.get("angle", ""), state="可动笔" if not B else "未放行", block=B, main=mainp, differs=p.get("differs", "")))
    return O
F = dict(topics=topics, theory=theory, experiment=experiment, papers=papers)
def main():
    sys.stdout.reconfigure(encoding="utf-8"); a = sys.argv[1:]
    if len(a) < 2 or a[0] not in (*F, "all"): sys.exit(__doc__)
    R = os.path.abspath(a[1]); f = os.path.join(R, "center", "route.json"); S = load(f, {})
    for k in F if a[0] == "all" else [a[0]]:
        S[k] = F[k](R); print("==", k); X = S[k]
        if k == "theory": [print(" ", t["id"], t["name"], t["state"], "符合", t["hit"], "不符", t["miss"]) for t in X["theories"]]; [print("  下一条", n["id"], f"能分开 {n['split']} 对理论", n["text"]) for n in X["next"][:3]]
        else: [print(" ", x["id"], x["state"], x.get("total", x.get("n", "")) or "", "；".join(x.get("lack", x.get("block", [])))) for x in X]
    dump(S, f)
if __name__ == "__main__":
    try: main()
    except AssertionError as e: sys.exit("拒绝：" + str(e))

#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
按追溯到的相关文献，数每条命题的主题、同类方法、同一具体问题各有几篇，供距离计算使用。
每条命题写 search: {"topic": 正则, "method": config 里 literature.methods 的键, "aspect": 正则}。aspect 只写最能区分该命题的词。
用法：python count_literature.py <课题目录>    输出 board/counts.json，并列出命中的题名供抽查
"""
import json, os, re, sys
from common import project, tsv, dump, chains
R, C, P = project(); p = os.path.join(R, "literature", "papers.tsv")
if not os.path.exists(p): sys.exit("先跑 trace_citations.py")
ids = {r["id"] for r in tsv(p)}; T = {}; M = {k: re.compile(v, re.I) for k, v in C["literature"]["methods"].items()}; out, miss = {}, []
for l in open(os.path.join(R, "literature", "works.jsonl"), encoding="utf-8"):
    try: x = json.loads(l)
    except ValueError: continue
    if x["id"] in ids: T[x["id"]] = (x["title"], x["title"] + " . " + x["abstract"])
for c in chains(P):
    s = c.get("search")
    if not s: miss.append(c["id"]); continue
    t, a = re.compile(s["topic"], re.I), re.compile(s["aspect"], re.I); h = [v for v in T.values() if t.search(v[1])]; m = [v for v in h if M[s["method"]].search(v[1])]; q = [v for v in m if a.search(v[1])]
    out[c["id"]] = dict(topic=len(h), method=len(m), aspect=len(q)); print(c["id"], out[c["id"]], "｜", "；".join(v[0][:60] for v in q[:3]))
if miss: sys.exit("缺 search：" + "、".join(miss))
dump(out, os.path.join(R, "board", "counts.json")); print("相关文献共", len(T), "篇；把 config 的 distance.base 写成「已追溯的", len(T), "篇相关文献」")

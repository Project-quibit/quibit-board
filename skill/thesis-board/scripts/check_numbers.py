#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
核对卡片技术原文里的每个数字能否在它引用的结果表中找到（容许四舍五入，也试指数变换）。
找不到不等于错：可能是两数相除、文献数字或方案里的阈值，逐条看过并能说清来历才算通过。
用法：python check_numbers.py <课题目录>
"""
import math, os, re
from common import project, tsv, cards, sources
R, C, P = project(); n = bad = 0; NUM = r"-?\d+\.?\d*(?:[eE][-+]?\d+)?"
items = [(k, x) for k, s, x in cards(P) if s in "MSH"] + [(c["id"] + " 分项 " + str(i + 1), l) for c in P["chains"] for i, l in enumerate(c.get("leaves", []))]
for k, x in items:
    fs = [f for f in sources(x) + x.get("extra", []) if f.endswith((".tsv", ".csv")) and os.path.exists(os.path.join(R, f))]
    if not fs: continue
    n += 1; X = [float(t) for f in fs for r in tsv(os.path.join(R, f)) for b in r.values() for t in re.findall(NUM, str(b or ""))]; Y = X + [math.exp(v) for v in X if abs(v) < 8]; miss = []
    t = re.sub(r"(?:19|20)\d\d(?:[–、+](?:19|20)\d\d)*|(?:rs|GCST|chr)\d+", " ", x["original"]).replace("−", "-").replace(",", ""); t = re.sub(r"×\s*10\^?(-?\d+)", r"e\1", t)
    for q in re.findall(r"(?<![\d.A-Za-z_])" + NUM + "%?", t):
        p = q.endswith("%"); m = q.rstrip("%"); v = float(m); dp = len(re.split("[eE]", m)[0].split(".")[1]) if "." in m else 0; tol = .5 * 10**-dp * 1.02
        ok = any(y > 0 < v and abs(math.log10(y / v)) < .03 for y in X) if "e" in m.lower() else any(min(abs(abs(y) - abs(v)), abs(abs(y) * 100 - abs(v))) <= tol for y in X) if p else any(abs(abs(y) - abs(v)) <= tol for y in Y)
        if not ok: miss.append(q)
    if miss: bad += 1; print(k, fs, "表中找不到：", miss)
print("核对", n, "张有结果表的卡，需人工看", bad)

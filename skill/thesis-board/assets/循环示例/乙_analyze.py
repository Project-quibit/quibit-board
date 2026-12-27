# -*- coding: utf-8 -*-
"""乙程序：自己读数据，直接求加权对数似然的最大值；方差用逐群删除的刀切法，不用甲的任何代码和中间结果。用法：python 乙_analyze.py 方案.md 数据目录 输出.tsv"""
import collections, io, json, os, re, sys
import numpy as np
from scipy import optimize, stats
plan, folder, target = sys.argv[1:4]; spec = json.loads(io.open(plan, encoding="utf-8").read().split("```json")[1].split("```")[0]); rows = []
for test in spec["tests"]:
    lines = io.open(os.path.join(folder, test["data"] + ".tsv"), encoding="utf-8").read().splitlines(); head = lines[0].split("\t"); col = dict(zip(head, zip(*(l.split("\t") for l in lines[1:])))); num = lambda k: np.asarray(col[k], float)
    x = np.vstack([num(test["x"])] + [num(k) for k in test["adjust"]] + [np.ones(len(lines) - 1)]).T; mu, sd = x.mean(0), x.std(0); mu[-1], sd[-1] = 0, 1; z = (x - mu) / sd; s = 2 * num(test["y"]) - 1; w0 = num("weight"); clus = np.asarray(col["cluster"]); strat = dict(zip(col["cluster"], col["stratum"]))
    def solve(w, start):
        def f(b): m = s * (z @ b); p = 1 / (1 + np.exp(m)); return (w * np.logaddexp(0, -m)).sum(), -z.T @ (w * s * p)
        def h(b): p = 1 / (1 + np.exp(-z @ b)); return z.T @ (z * (w * p * (1 - p))[:, None])
        return optimize.minimize(f, start, jac=True, hess=h, method="trust-exact", options=dict(gtol=1e-7 * w.sum())).x
    full = solve(w0, np.zeros(x.shape[1])); est = full[0] / sd[0]; size = collections.Counter(strat.values()); var = 0
    for c, h in strat.items(): w = np.where(clus == c, 0, w0 * np.where(np.asarray(col["stratum"]) == h, size[h] / (size[h] - 1), 1)); var += (size[h] - 1) / size[h] * (solve(w, full)[0] / sd[0] - est)**2
    df = len(strat) - len(size); se = var**.5; q = stats.t.isf(.025, df); rows.append([test["key"], test["data"], len(s), int((s > 0).sum()), est, se, est - q * se, est + q * se, 2 * stats.t.sf(abs(est / se), df), df])
io.open(target, "w", encoding="utf-8", newline="\n").write("\n".join("\t".join(map(str, r)) for r in [["key", "data", "n", "events", "est", "se", "lo", "hi", "p", "df"], *rows]) + "\n")

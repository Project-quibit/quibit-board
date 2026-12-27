# -*- coding: utf-8 -*-
"""甲程序：加权 logistic 回归，迭代加权最小二乘；方差用分层整群的线性化估计。用法：python 甲_analyze.py 方案.md 数据目录 输出.tsv"""
import csv, io, json, os, re, sys
import numpy as np
from scipy import stats
md, data, out = sys.argv[1:4]; J = json.loads(re.search(r"```json\s*\n(.*?)\n```", io.open(md, encoding="utf-8").read(), re.S)[1]); R = ["key\tdata\tn\tevents\test\tse\tlo\thi\tp\tdf"]
for t in J["tests"]:
    d = list(csv.DictReader(io.open(os.path.join(data, t["data"] + ".tsv"), encoding="utf-8"), delimiter="\t")); c = lambda k: np.array([float(x[k]) for x in d])
    X = np.column_stack([np.ones(len(d)), *[c(k) for k in [t["x"], *t["adjust"]]]]); y, w = c(t["y"]), c("weight"); b = np.zeros(X.shape[1])
    for _ in range(50):
        m = 1 / (1 + np.exp(-X @ b)); A = X.T @ (X * (w * m * (1 - m))[:, None]); g = np.linalg.solve(A, X.T @ (w * (y - m))); b += g
        if abs(g).max() < 1e-11: break
    f = (X * (w * (y - m))[:, None]) @ np.linalg.inv(A)[:, 1]; T = {}
    for v, x in zip(f, d): T.setdefault(x["stratum"], {}).setdefault(x["cluster"], []).append(v)
    V = 0; df = 0
    for s in T.values(): z = np.array([sum(q) for q in s.values()]); V += len(z) / (len(z) - 1) * ((z - z.mean())**2).sum(); df += len(z) - 1
    e, se, q = b[1], V**.5, stats.t.ppf(.975, df); R.append("\t".join(map(str, [t["key"], t["data"], len(d), int(y.sum()), e, se, e - q * se, e + q * se, 2 * stats.t.sf(abs(e / se), df), df])))
io.open(out, "w", encoding="utf-8", newline="\n").write("\n".join(R) + "\n")

#!/usr/bin/env python
# -*- coding: utf-8 -*-
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import refs as R, loop
N = [0, 0]
def ok(n, c): N[0] += 1; N[1] += bool(c); print("过" if c else "错", n)
E = dict(maker="会话甲", upstream=["变量推导表"]); j = lambda **k: R.judge(E, dict(dict(target="t", source="s", maker="会话乙", upstream=[]), **k))[0]
ok("另写程序但共用推导表，不算独立", not j(kind="另一路径", upstream=["变量推导表"])); ok("另写程序且上游不同，算", j(kind="另一路径")); ok("自己给自己的已知答案，不算", not j(kind="已知答案", maker="会话甲")); ok("看过结果才写的规则，不算", not j(kind="规则")); ok("锁定的规则，算", j(kind="规则", locked=True)); ok("回原件，算", j(kind="原始文件", maker="会话甲")); ok("没写出处，不算", not j(kind="原始文件", source="")); ok("重跑不是参照", not j(kind="重跑"))
q = lambda i, op, s, **k: dict(id=i, parent=["A"], op=op, state=s, **k); r = [dict(n=i + 1, id=str(i), parent=["A"], op="后果", alpha=.001, verdict="未定", claim="") for i in range(6)]
L = dict(alpha=.05, max_rounds=6, stall=9, bases={"A": dict(state="有效", claim="c")}, queue=[q("1", "后果", "已检验")], rounds=r, hold={}, spend="递减", log=[]); c = R.cover(L); ok("轮数用完但格子空着：不是穷尽", "不是穷尽" in c["verdict"] and c["count"]["空白"] == 9)
L["queue"] = [q(str(i), o, "搁置", why="没有数据") for i, o in enumerate(loop.OPS)]; ok("格子填满但没有外来清单：不许说穷尽", "另一种模型" in R.cover(L)["verdict"]); ok("外来清单有新想法：没发现", "没发现" in R.cover(L, [dict(claim="x", match="1"), dict(claim="y", match="")])["verdict"]); c = R.cover(L, [dict(claim="x", match="1")]); ok("外来的都想到过：在边界内见底", "见底" in c["verdict"] and "边界" in c["verdict"]); L["queue"][0].pop("why"); ok("搁置没理由，不算交代", R.cover(L)["count"].get("候选") == 1)
print(f"独立参照与停止 通过 {N[1]}/{N[0]}"); sys.exit(N[0] != N[1])

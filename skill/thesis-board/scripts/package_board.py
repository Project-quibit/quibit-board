#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
打包可分享的白板：网页、矢量图、说明、方案、卡片引用的结果表和引文文件。原始数据、密钥和缓存一律不进包。
只收白名单里的文件；卡片引用了白名单之外的本地文件会报出来，由人决定。
用法：python package_board.py <课题目录>    输出 研究白板.zip
"""
import os, re, zipfile
from common import project, cards, sources
R, C, P = project(); F = {f for f in ("研究白板.html", "全景命题图.svg", "命题证明过程.md", "数据缺口与获取途径.md", "问号命题与检索记录.md") if os.path.exists(os.path.join(R, f))}; DENY = re.compile(r"(^|/)(data|raw|原始数据|literature|\.[^/]*)(/|$)|token|secret|\.(gz|bz2|zip|vcf|bgen|rds|parquet)$", re.I); skip = set()
for x in [x for _, _, x in cards(P)] + [l for c in P["chains"] for l in c.get("leaves", [])]:
    for f in sources(x) + x.get("extra", []) + ([x["plan"], os.path.splitext(x["plan"])[0] + ".sha256"] if x.get("plan") else []):
        if f.startswith("http"): continue
        f = os.path.normpath(f).replace("\\", "/"); p = os.path.join(R, f); (F if not f.startswith("..") and not os.path.isabs(f) and not DENY.search(f) and os.path.exists(p) and os.path.getsize(p) < 20e6 else skip).add(f)
F |= {"board/" + f for f in ("config.json", "propositions.json", "counts.json")}
for a, _, fs in os.walk(os.path.join(R, "引文文件")): F |= {os.path.relpath(os.path.join(a, f), R).replace("\\", "/") for f in fs}
o = os.path.join(R, "研究白板.zip")
with zipfile.ZipFile(o, "w", zipfile.ZIP_DEFLATED) as z: [z.write(os.path.join(R, f), f) for f in sorted(F)]
z = zipfile.ZipFile(o); assert z.testzip() is None and all(z.read(f) == open(os.path.join(R, f), "rb").read() for f in F); print("已打包", len(F), "个文件", round(os.path.getsize(o) / 1e6, 1), "MB，逐个核对一致")
if skip: print("未收入（疑似原始数据、过大或不存在）：", sorted(skip))

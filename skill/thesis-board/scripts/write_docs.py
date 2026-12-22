#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
由命题数据生成三份说明，内容与白板同源，避免两处写法不一致。
用法：python write_docs.py <课题目录>    输出 命题证明过程.md、数据缺口与获取途径.md、问号命题与检索记录.md
"""
import collections, io, os
from common import project, chains, sources
R, C, P = project(); GL = {1: "公开免费，尚未下载", 2: "注册或同意条款即可", 3: "简短申请，数日内通过", 4: "需申请并等待审批", 5: "需导师、更高身份或付费"}; UL = {1: "没有找到已知数据集", 2: "个别机构可能有未公开数据"}
def out(f, L): io.open(os.path.join(R, f), "w", encoding="utf-8", newline="\n").write("\n".join(L) + "\n"); print("已写", f)
def lock(p):
    q = os.path.join(R, os.path.splitext(p)[0] + ".sha256"); L = io.open(q, encoding="utf-8").read().splitlines() if os.path.exists(q) else ["未锁定"]; return L[0].split()[0], (L[1:] or ["未记录"])[0]
H = [(c, c["H"]) for c in chains(P)]; v = collections.Counter(h.get("verdict") or "待检验" for _, h in H); L = ["# 命题证明过程", "", "由 `write_docs.py` 从 `board/propositions.json` 生成，请改数据后重跑，不要直接改本文件。", "", "合计 " + str(len(H)) + " 条：" + "、".join(f"{a} {b}" for a, b in v.items()) + "。", ""]
for c, h in H:
    L += [f"## {c['id']}　{h['text']}", ""]
    if c.get("L"): L += [f"- 参考论文：{c['refname']}，<{c['cite']}>。{c['L']['original']}", f"- 推论：{c['I']['original']}", f"- 本项目{'计划' if c['M'].get('state') == 'planned' else '结果'}：{c['M']['original']}"]
    else: L += [f"- 来自：{c['from'][0]} 与 {c['from'][1]}"]
    L += [f"- {'预定' if c['S'].get('state') == 'planned' else '综合'}判断：{c['S']['original']}", ""]
    if h.get("verdict"):
        s, t = lock(h["plan"])
        L += [f"- 检验前的命题：{h['claim']}", f"- 方案：`{h['plan']}`（哈希 {s[:16]}，锁定时间 {t}）", f"- 结果：{h['original']}", f"- 判定：**{h['verdict']}**", f"- 结果表：" + "、".join(f"`{f}`" for f in sources(h)), f"- 局限：{h.get('limit', '未写')}", ""]
    else: L += [f"- 尚未检验。技术表述：{h['original']}"] + ([f"- 需要做的事：{h['todo']}"] if h.get("todo") else []) + [""]
out("命题证明过程.md", L)
G = sorted([(x["gap"], c["id"], x) for c in chains(P) for s in "MSH" for x in [c.get(s) or {}] if x.get("gap")], key=lambda q: q[0]["level"]); L = ["# 数据缺口与获取途径", "", "等级取能检验该命题的最低门槛途径。", ""]
for g, k, x in G: L += [f"## {k}　{g['level']} 级：{GL[g['level']]}", "", x["text"], "", f"- 缺什么：{g['lack']}", f"- 首选数据：{g['data']}，<{g['url']}>", f"- 怎么拿：{g['how']}", f"- 局限：{g['limit']}"] + [f"- 其他途径（{a} 级）：{b}" for a, b in g.get("others", [])] + [""]
out("数据缺口与获取途径.md", L if G else L + ["目前没有登记的缺口。"])
U = [(c["id"], q) for c in chains(P) for q in ([c["U"]] if c.get("U") else []) + ([dict(c["H"]["unknown"], text=c["H"]["text"])] if c["H"].get("unknown") else [])]; L = ["# 问号命题与检索记录", "", "没有找到不等于不存在；这里记下检索式和日期，方便日后重查。", ""]
for k, u in U: L += [f"## {k}　{UL[u['class']]}", "", u["text"], "", f"- 需要的设计：{u['need']}", f"- 最接近的研究：{u.get('near') or '无'}" + (f"，<{u['url']}>" if u.get("url") else ""), f"- 差在哪里：{u['lack']}", f"- 检索式：{u['query']}（{u.get('date') or '日期未记录'}）", ""]
out("问号命题与检索记录.md", L if U else L + ["目前没有问号命题。"])

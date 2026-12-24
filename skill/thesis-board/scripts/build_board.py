#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
由课题目录下的数据生成一个可离线打开的研究命题白板。
用法：python build_board.py <课题目录>
读入  board/config.json、board/propositions.json、board/counts.json，可选 board/citations.json（文献树）
写出  研究白板.html（未通过检查时不写）
数据格式见 references/数据格式.md。
"""
import hashlib, io, json, math, os, pickle, re, sys
from concurrent.futures import ProcessPoolExecutor
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); import layout as LY, view3d
CAT = dict(L="文献", I="本项目", M="本项目", S="本项目", H="未开展", U="未开展"); CAP = dict(I="直接推论", M="本项目结果", S="综合判断", H="待研究", U="数据未知"); PLANNED = dict(M="计划检验", S="预定判读")
VD = {"支持": 4, "不支持": 4, "未定": 6}; STEP = dict(L=0, I=1, M=3, S=5, H=8)
COUNTRY = ["#86b3e6", "#e79aa5", "#f2c661", "#ee9256", "#5fc4c9", "#b39bdc", "#86c79c", "#c39a72", "#a9b665"]
load = lambda p, d=None: json.load(io.open(p, encoding="utf-8")) if os.path.exists(p) else d


def sha_ok(root, plan):
    """方案文件须有同名 .sha256，且内容自写定后未改。"""
    p = os.path.join(root, plan); q = os.path.splitext(p)[0] + ".sha256"
    return os.path.exists(p) and os.path.exists(q) and io.open(q, encoding="utf-8").read().split()[0] == hashlib.sha256(open(p, "rb").read()).hexdigest()


def tsv(path):
    import csv
    return list(csv.DictReader((l for l in io.open(path, encoding="utf-8-sig") if not l.startswith("#")), delimiter="," if path.endswith(".csv") else "\t"))


def assemble(root, C, P):
    """把简洁的命题数据展开成页面所需的节点、连线与标注。"""
    N, CN, E, CE, rows, refs = {}, {}, [], [], [], {}; sup, base, ctry, gaps, unk, far_ids, steps, par, alias, tabs, ctabs = {}, {}, {}, {}, {}, {}, {}, {}, {}, {}, {}; bad = []
    def mark(k, s, x):
        done = bool(x.get("source")) and x.get("state") != "planned"
        if s == "L": sup[k], base[k] = 1, "参考论文，本项目未重做"
        elif s == "I": sup[k], base[k] = 1, "由论文推出，不是数据结果"
        elif s in "MS" and done or s == "H" and x.get("verdict"):
            sup[k], base[k] = x.get("support", -1), x.get("base", "")
            if sup[k] not in (1, 2, 3, 4) or not base[k]: bad.append(("缺数据库支持等级或来源说明", k))
        else: sup[k], base[k] = 0, x.get("base") or ("下一步：" + x["todo"] if x.get("todo") else "尚无数据")
        ctry[k] = x.get("ctry", []) if sup[k] >= 2 else []
        if sup[k] >= 2 and C["countries"] and not ctry[k]: bad.append(("缺数据来源国家", k))
        if x.get("gap"): g = x["gap"]; gaps[k] = [g["level"], g["lack"], g["data"], g["url"], g["how"], g["limit"], g.get("others", [])]
        if x.get("unknown"): u = x["unknown"]; unk[k] = [u["class"], u["need"], u.get("near", ""), u.get("url", ""), u["lack"], u["query"], u.get("date", "")]
    def node(k, s, x, **q):
        done = s in "LI" or bool(x.get("source")) and x.get("state") != "planned"; cap = q.pop("caption", None) or (CAP[s] if done or s not in PLANNED else PLANNED[s])
        n = dict(id=k, text=x["text"], cat=CAT[s] if done or s in "HU" else "未开展", source=q.pop("source", None) or x.get("source") or "board/propositions.json", caption=cap, sub=q.pop("sub", ""), raw=x.get("raw", ""), dist=q.pop("dist", 8), original=x["original"], **q)
        if s == "H" and x.get("verdict"):
            v = x["verdict"]; raw = []
            for f in ([x["source"]] if isinstance(x["source"], str) else x["source"]):
                p = os.path.join(root, f)
                if not os.path.exists(p): bad.append(("缺结果文件", k, f)); continue
                if f.endswith((".tsv", ".csv")): raw += ["；".join(f"{a} {b}" for a, b in r.items() if b not in ("", None)) for r in tsv(p) if all(str(r.get(a)) == str(b) for a, b in x.get("where", {}).items())]
            n.update(cat="本项目", caption="验证" + v, dist=VD[v], source=x["source"] if isinstance(x["source"], str) else x["source"][0], raw="原命题　" + x.get("claim", "未记录") + "\n" + "\n".join(raw[:24]))
            if not x.get("claim"): bad.append(("已判定的命题要保留检验前的措辞 claim", k))
            if not x.get("plan") or not sha_ok(root, x["plan"]): bad.append(("方案缺失、没有哈希或写定后被改动", k, x.get("plan")))
        elif s == "H" and not (x.get("gap") or x.get("unknown") or x.get("todo")): bad.append(("未判定的命题要写 gap、unknown 或 todo", k))
        if s == "H" and x.get("verdict") == "未定" and not (x.get("gap") or x.get("unknown")): bad.append(("未定的命题要写缺什么", k))
        N[k] = CN[k] = n; mark(k, s, x)
    def edge(a, b, label, cost, why, only=None):
        e = dict(a=a, b=b, label=label, cost=cost, why=why)
        if only != "c": E.append(e)
        if only != "d": CE.append(e)
    def last(ch, x, sd):          # 综合判断 → 待验证
        h = x["H"]; edge(ch + "S", ch + "H", *(("已检验", 2, "已用现有数据检验，判读规则见验证方案。") if h.get("verdict") else ("新数据", 3, "尚需新样本或新数据。") if x.get("hdist", 8) == 8 else ("再检验", 2, "尚需补做分析或改变设计。")))
    num = 0
    for ch in P["chains"]:
        c = ch["id"]; st = dict(STEP, S=ch.get("sdist", 5), H=ch.get("hdist", 8)); far_ids[c] = "LIMSH"; steps.update({c + s: st[s] for s in "LIMSH"}); sub = ch.get("sub", "")
        for s in "LIMSH": node(c + s, s, ch[s], sub=sub, dist=st[s], **(dict(caption=ch["refname"], source=ch["cite"], originalRef=ch.get("originalRef", "")) if s == "L" else dict(source=ch["cite"]) if s == "I" else {}))
        edge(c + "L", c + "I", "解读", 1, "文献直接支持的研究边界或比较思路。"); edge(c + "I", c + "M", "检验", 2, "本项目另取数据做检验，数值不能由文献直接推出。")
        edge(c + "M", c + "S", *(("判读", 1, "依据左侧结果及其不确定性作出判断。") if st["S"] == 4 else ("对照", 2, "需要结合另一结果或限制。"))); last(c, ch, st["S"])
        rows.append(dict(id=c, ids=[c + s for s in "LIMSH"], cite=ch["ref"])); refs.setdefault(ch["ref"], ch["refname"])
        fold = {}
        for lf in ch.get("leaves", []):
            num += 1; k = f"R{num}"; par[k] = c + lf.get("under", "I"); r = lf.get("raw", ""); r = "\n".join(f"{a}   {b}" for a, b in r.items()) if isinstance(r, dict) else r
            N[k] = dict(id=k, text=lf["text"], cat="本项目", source=lf["source"], caption=lf["caption"], sub=lf.get("sub", ""), raw=r, dist=3, original=lf["original"]); mark(k, "M", lf)
            edge(par[k], k, "分项", 2, "同一研究问题下的逐项估计，采用原表的效应尺度。", "d"); tabs.setdefault(lf["caption"], []).append(k); fold.setdefault(lf.get("fold") or k, []).append(k)
        for f, ks in fold.items():
            n0 = N[ks[0]]; k = ks[0] if len(ks) == 1 else "RG" + ks[0][1:]
            if len(ks) > 1:
                t = ch["folds"][f]; CN[k] = dict(id=k, text=t["text"], cat="本项目", source=n0["source"], caption=n0["caption"], sub="逐项数值及来源见明细", raw="", dist=3, members=ks, original=t["original"]); alias.update({x: k for x in ks}); par[k] = par[ks[0]]
                sup[k] = min(sup[x] for x in ks); base[k] = "、".join(dict.fromkeys(base[x] for x in ks)); ctry[k] = list(dict.fromkeys(y for x in ks for y in ctry[x]))
            else: CN[k] = n0
            edge(par[k], k, "分项", 2, "同一研究问题下的逐项估计，采用原表的效应尺度。", "c"); ctabs.setdefault(n0["caption"], []).append(k)
    PJ = []
    for x in P.get("cross", []):
        c = x["id"]; a, b = x["from"]; far_ids[c] = "SH"; steps.update({c + "S": 5, c + "H": 8}); PJ.append([c, a, b, x["name"], x.get("status", "候选"), x["S"]["text"], x["H"].get("claim") or x["H"]["text"].rstrip("。"), x["design"], x["criteria"]])
        node(c + "S", "S", x["S"], sub=f"{a} + {b}", dist=5, caption="跨题综合"); node(c + "H", "H", x["H"], sub=f"{a} + {b}", dist=8)
        for q in (a, b): edge(q + "M", c + "S", "合看", 2, "两个方向的结果共同限定推断。")
        last(c, x, 5)
    for c in P["chains"] + P.get("cross", []):
        if c.get("U"):
            u = c["U"]; k = c["id"] + "U"; node(k, "U", dict(u, unknown=u), source="board/propositions.json"); base[k] = "没有找到已知数据集" if u["class"] == 1 else "个别机构可能有未公开数据"; edge(c["id"] + "H", k, "新数据", 3, "需要一种目前没有找到的数据。")
    for l in P.get("links", []): edge(l["a"], l["b"], l["label"], 0, l["why"])
    groups = {g: {q: v.get(q, "") for q in ("name", "question", "scope", "status", "plan")} for g, v in C["groups"].items()}
    d = dict(projects=PJ, groups=groups, nodes=N, edges=E, rows=rows, tables=tabs, refs=refs, layout={}, angles={}, size=1.88, compact=dict(nodes=CN, edges=CE, aliases=alias, tables=ctabs, layout={}, size=3.05), support=sup, bases=base, gaps=gaps, unknown=unk, countries=C["countries"], ctry=ctry)
    return d, far_ids, steps, par, bad


def papers(root, C, chains, cit):
    """稿件：核对登记，并把引用的文献对到文献树里。返回 (稿件列表, 问题)。"""
    out, bad, at, seen = [], [], {}, set(); f = os.path.join(root, "literature", "papers.tsv"); up = os.pardir
    norm = lambda x: re.sub(r"^(pmid:|doi:|https?://(dx\.)?doi\.org/)", "", str(x).strip().lower())
    for r in tsv(f) if os.path.exists(f) else []: at.update({norm(r[q]): r["id"] for q in ("pmid", "doi") if r.get(q)})
    at.update({norm(n[4]): i for i, n in cit["nodes"].items() if n[4]})
    for p in C.get("papers", []):
        i = p.get("id", "")
        if not re.fullmatch(r"[A-Za-z0-9]{1,3}", i) or i in seen: bad.append(("稿件代号须为 1–3 个字母或数字，且不重复", i))
        if not p.get("label") or not p.get("title"): bad.append(("稿件缺简称或题名", i))
        if p.get("chain") not in chains: bad.append(("稿件对应的命题不存在", i, p.get("chain")))
        for _, q in p.get("files", []):
            if os.path.isabs(q) or os.path.normpath(q).split(os.sep)[0] == up or not os.path.isfile(os.path.join(root, q)): bad.append(("稿件文件须在课题目录内且存在", i, q))
        refs = {norm(x) for x in p.get("refs", []) if re.match(r"(pmid:\d+$|doi:10\.)", str(x).strip(), re.I)}
        if len(refs) != len({str(x).strip().lower() for x in p.get("refs", [])}): bad.append(("稿件的 refs 要写成 pmid: 或 doi: 开头", i))
        seen.add(i); out.append(dict(id=i, label=p.get("label"), title=p.get("title"), chain=p.get("chain"), note=p.get("note", ""), files=p.get("files", []), n=len(refs), ids=sorted({at[x] for x in refs if at.get(x) in cit["nodes"]})))
    return out, bad


def three(root, d, arms):
    """立体视图的方向；命题链和关系没变时用缓存。"""
    ch = sorted(arms); host = lambda k: k[:-1]; ed = sorted({tuple(sorted((host(e["a"]), host(e["b"])))) for e in d["edges"] if "R" not in (e["a"][0], e["b"][0]) and host(e["a"]) != host(e["b"])}); ang = {c: arms[c][0] for c in ch}
    f = os.path.join(root, "board", "_view3d_cache.json"); hk = hashlib.sha256((repr((ch, ed, ang)) + io.open(view3d.__file__, encoding="utf-8").read()).encode()).hexdigest(); q = load(f, {})
    if q.get("key") != hk: q = dict(key=hk, dirs=view3d.directions(ch, ed, ang)); json.dump(q, io.open(f, "w", encoding="utf-8"))
    return q["dirs"]


def _solve(a): job, s, r0, order = a; return LY.solve(*job, s, r0, order)


def place(root, d, far, par, chains, proj, order):
    """求解两种视图的坐标，再放标签、距离圈数字。节点与距离没变时直接用缓存。"""
    c = d["compact"]; KX = LY.KX; F, D_, XF, XD = (921, 467), (568, 288), (976, 491), (602, 303)
    views = [(sorted(c["nodes"]), *F, *XF, 70), (sorted(d["nodes"]), *D_, *XD, 44)]; job = (views, far, chains, proj, par); Ls = [x + "L" for x in chains]
    cw, chh = (F[0] + 60) / KX, F[1] + 60; seats = lambda r: sum(math.hypot((i + (j % 2) * .5) * cw, j * chh) <= r and math.hypot(max(0, abs((i + (j % 2) * .5) * cw) - cw / 2), max(0, abs(j * chh) - chh / 2)) >= 800 for i in range(-14, 15) for j in range(-14, 15))
    R0 = next(r for r in (2000, 2300, 2600, 3000, 3400, 3900, 4500) if seats(r - 260) >= len(Ls) + 2)
    TRY = [float(x) for x in os.environ.get("WB_S", "520,620,720,820,870,920,980,1080,1200").split(",")]; kf = os.path.join(root, "board", "_layout_cache.pkl")
    hk = hashlib.sha256((repr((job, R0, TRY, order)) + io.open(LY.__file__, encoding="utf-8").read()).encode()).hexdigest(); sol = None
    if os.path.exists(kf):
        q = pickle.load(open(kf, "rb")); sol = q[1] if q[0] == hk else None
    if sol is None:
        with ProcessPoolExecutor(min(4, os.cpu_count() or 2)) as ex:
            for a in range(0, len(TRY), 4):
                r = [(s, x) for s, x in zip(TRY[a:a + 4], ex.map(_solve, [(job, s, R0, order) for s in TRY[a:a + 4]])) if x]
                if r: sol = r[0]; break
        assert sol, "各档都放不下：减少分项卡，或用环境变量 WB_S 指定更大的档位"
        pickle.dump((hk, sol), open(kf, "wb"))
    SC, sol = sol; taken = [(x, y, (xw if k[0] == "X" else w) / KX, xh if k[0] == "X" else h) for Q, (_, w, h, xw, xh, _g) in zip(sol["P"], views) for k, (x, y) in Q.items() if math.hypot(x, y) < R0 + 700]
    seat = LY.ring(Ls, sol["cen"], cw, chh, 800, R0 - 260, taken)
    for v, P_, (_, w, h, xw, xh, _g) in ((c, sol["P"][0], views[0]), (d, sol["P"][1], views[1])):
        P_.update(seat); v["layout"] = {k: dict(x=round(x * KX), y=round(y), w=xw if k[0] == "X" else w, h=xh if k[0] == "X" else h, deg=round(math.degrees(math.atan2(y, x)), 2), r=round(math.hypot(x, y))) for k, (x, y) in P_.items()}
    arms = {k: [round(a, 2), round(hw, 2), round(R0 + SC * far.get(k + "I", far[k + "S"] - .8)), round(R0 + SC * far[k + "S"]), round(R0 + SC * far.get(k + "U", far[k + "H"]))] for k, (a, hw) in sol["cen"].items()}
    BX = [(v["x"], v["y"], v["w"] + 90, v["h"] + 90) for v_ in (c, d) for v in v_["layout"].values()]; top = R0 + SC * max(far.values())
    GX, GY = (q.ravel() for q in np.meshgrid(np.arange(-KX * top - 5000, KX * top + 5001, 220), np.arange(-top - 3000, top + 3001, 180)))
    LIM = (max(abs(q[0]) + q[2] / 2 for q in BX), max(abs(q[1]) + q[3] / 2 for q in BX))
    def free(w, h, tips, near=1):          # 在最外侧卡片附近找空位，不压卡片，也不把画布撑大太多
        b = np.array(BX); ok = ~((abs(GX[:, None] - b[:, 0]) < (w + b[:, 2]) / 2) & (abs(GY[:, None] - b[:, 1]) < (h + b[:, 3]) / 2)).any(1); t = np.array(tips)
        q = np.sort(np.hypot((GX[:, None] - t[:, 0]) / 1.3, GY[:, None] - t[:, 1]), 1)[:, :near].mean(1) + 3 * np.maximum(0, abs(GY) + h / 2 - LIM[1]) + 1.5 * np.maximum(0, abs(GX) + w / 2 - LIM[0]) - .12 * np.hypot(GX / KX, GY)
        i = int(np.argmin(np.where(ok, q, 1e9))); BX.append((GX[i], GY[i], w + 160, h + 160)); return [int(GX[i]), int(GY[i])]
    at = lambda k: (c["layout"][k]["x"], c["layout"][k]["y"]); lab, xl = {}, {}
    for g in order: q = [x for x in chains if x[0] == g]; lo, hi = arms[q[0]][0] - arms[q[0]][1], arms[q[-1]][0] + arms[q[-1]][1]; d["angles"][g] = round((lo + hi) / 2, 2); arms[g] = [round(lo, 2), round(hi, 2)]
    for x in proj: xl[x] = free(3460, 560, [at(x + "H")])
    for g in sorted(order, key=lambda g: arms[g][1] - arms[g][0]): lab[g] = free(3780, 1600, [at(x + ("U" if x + "U" in far else "H")) for x in chains if x[0] == g], 2)
    ticks = []; maxr = max(v[4] for k, v in arms.items() if len(v) == 5)
    for v in (2, 4, 6, 8, 10):
        r = R0 + SC * v
        if r > maxr + 300: continue
        for q in (-75, -10, 80, 170):
            for da in sorted(np.arange(-40, 40.1, .5), key=abs):
                t = math.radians(q + da); x, y = KX * r * math.cos(t), r * math.sin(t)
                if all(abs(x - b[0]) >= (460 + b[2]) / 2 or abs(y - b[1]) >= (320 + b[3]) / 2 for b in BX): ticks.append([v, round(x), round(y)]); BX.append((x, y, 460, 320)); break
    ex = np.array(BX); box = [round(float(v)) for v in ((ex[:, 0] - ex[:, 2] / 2).min() - 350, (ex[:, 1] - ex[:, 3] / 2).min() - 500, (ex[:, 0] + ex[:, 2] / 2).max() + 350, (ex[:, 1] + ex[:, 3] / 2).max() + 350)]
    return dict(ticks=ticks, r0=R0, s=SC, arms=arms, lab=lab, xl=xl, box=box, far=far, maxr=maxr)


def check(root, d, C, P):
    """任何一项不过就不写出。"""
    bad = []; g = d["geo"]; far = g["far"]; c = d["compact"]
    for nm, L, N, E in (("展开", d["layout"], d["nodes"], d["edges"]), ("合并", c["layout"], c["nodes"], c["edges"])):
        ks = list(L); Q = np.array([[L[k][q] for q in "xywh"] for k in ks], float); O = (abs(Q[:, None, 0] - Q[None, :, 0]) < (Q[:, None, 2] + Q[None, :, 2]) / 2) & (abs(Q[:, None, 1] - Q[None, :, 1]) < (Q[:, None, 3] + Q[None, :, 3]) / 2); np.fill_diagonal(O, 0)
        bad += [(nm, "卡片重叠", ks[i], ks[j]) for i, j in zip(*np.where(O)) if i < j] + [(nm, "布局不配", k) for k in set(N) ^ set(L)] + [(nm, "断边", e["a"], e["b"]) for e in E if e["a"] not in N or e["b"] not in N]
        bad += [(nm, "位置与距离不符", k) for k in ks if k[0] != "R" and (L[k]["r"] > g["r0"] if k[-1] == "L" else abs((L[k]["r"] - g["r0"]) / g["s"] - far[k]) > .2)]
    lo, hi = C.get("text_len", [16, 41])
    for k, n in {**d["nodes"], **c["nodes"]}.items():
        t = n["text"]
        if not (lo if k[0] != "R" else 10) <= len(t) <= (hi if k[0] != "R" else hi + 4) or not t.endswith("。") or re.search(r"[A-Za-z0-9]", t): bad.append((f"正文须为 {lo}–{hi} 字的白话句，句号结尾，不含字母和数字", k, len(t), t))
        if n["original"] == t: bad.append(("缺技术原文", k))
        if not n["source"].startswith("http") and not os.path.exists(os.path.join(root, n["source"])): bad.append(("缺来源文件", k, n["source"]))
        if set(d["ctry"].get(k, [])) - {x[0] for x in C["countries"]}: bad.append(("未登记的国家代码", k))
    bad += [("缺口等级须为 1–5", k) for k, v in d["gaps"].items() if v[0] not in (1, 2, 3, 4, 5)] + [("叉号与问号只能二选一", k) for k in set(d["gaps"]) & set(d["unknown"])]
    return bad


def main(root):
    root = os.path.abspath(root); B = lambda f: os.path.join(root, "board", f); C, P = load(B("config.json")), load(B("propositions.json")); cnt = load(B("counts.json"), {})
    C["countries"] = [[x[0], x[1], x[2] if len(x) > 2 else COUNTRY[i % len(COUNTRY)]] for i, x in enumerate(C.get("countries", []))]; order = list(C["groups"]); chains = [c["id"] for c in P["chains"]]; proj = {x["id"]: tuple(x["from"]) for x in P.get("cross", [])}
    pre = [("编号须为一个大写字母加数字，X 留给跨组命题，R 留给分项", c) for c in chains if not re.fullmatch(r"[A-QS-WYZ]\d+", c)] + [("分组没有命题", g) for g in order if not any(c[0] == g for c in chains)] + [("分组未登记", c) for c in chains if c[0] not in order] + [("编号重复", c) for c in set(chains) if chains.count(c) > 1] + [("跨组编号须为 X 加数字", x) for x in proj if not re.fullmatch(r"X\d+", x)]
    pre += [("counts.json 缺篇数，先跑 count_literature.py", c) for c in chains + list(proj) if not {"topic", "method", "aspect"} <= set(cnt.get(c, {}))]
    if pre: print("数据不完整：", *pre[:20], sep="\n  "); sys.exit(1)
    chains.sort(key=lambda c: order.index(c[0])); d, ids, steps, par, bad = assemble(root, C, P)
    far, npap = LY.distances(ids, cnt, steps, C.get("distance", {}).get("ref_n", 400))
    for k in d["nodes"]:
        if k[-1] == "U": far[k] = min(10, round(far[k[:-1] + "H"] + .9, 1)); npap[k] = None
    if bad: print("不通过，未写出：", *bad[:20], sep="\n  "); sys.exit(1)
    d["geo"] = dict(place(root, d, far, par, chains, proj, order), n=npap); bad = check(root, d, C, P)
    if bad: print("不通过，未写出：", len(bad), *bad[:20], sep="\n  "); sys.exit(1)
    d["citations"] = load(B("citations.json")) or dict(nodes={}, kids={}, pos={}, cat={}, sectors=[], kind={}, kinds=[], geo=dict(w=1, h=1, k=1.68, cx=1, cy=1, r0=1, r1=2, rings=[1], ticks=[], box=[0, 0, 1, 1]))
    pp, bad = papers(root, C, chains + list(proj), d["citations"])
    if bad: print("不通过，未写出：", *bad[:20], sep="\n  "); sys.exit(1)
    d["dirs"] = three(root, d, {k: v for k, v in d["geo"]["arms"].items() if len(v) == 5})
    d["meta"] = dict(papers=pp, title=C["title"], core=C["core"], key=C["key"], summary={g: [v["label"], v["finding"], v["ask"]] for g, v in C["groups"].items()}, topicNames={**{g: v["short"] for g, v in C["groups"].items()}, "X": "新题"},
                     topics={x["id"]: x["topic"] for x in P["chains"] + P.get("cross", [])}, shortTypes=C.get("short_types", {}), countBase=C.get("distance", {}).get("base", "检索到的文献"), stopYear=C.get("literature", {}).get("stop_year", 2000))
    t = io.open(os.path.join(HERE, "..", "assets", "board_template.html"), encoding="utf-8").read(); esc = C["title"].replace("&", "&amp;").replace("<", "&lt;")
    db = '<script id="db" type="application/json">' + json.dumps(d, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    out = os.path.join(root, "研究白板.html"); io.open(out, "w", encoding="utf-8", newline="\n").write(t.replace("{{TITLE}}", esc).replace("{{DB}}", db)); v = [x["H"].get("verdict") or "待检验" for x in P["chains"] + P.get("cross", [])]
    print("已写出", out); print("命题链", len(chains), "跨组", len(proj), "合并卡", len(d["compact"]["nodes"]), "展开卡", len(d["nodes"]), "判定", {x: v.count(x) for x in dict.fromkeys(v)}, "叉号", len(d["gaps"]), "问号", len(d["unknown"]), "每单位距离", d["geo"]["s"])


if __name__ == "__main__": sys.stdout.reconfigure(encoding="utf-8"); main(sys.argv[1])

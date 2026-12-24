#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
把追溯结果整理成文献树：挑出核心文献，按研究设计分类，再排成二维。写出 board/citations.json。
每多追溯一层引文就向外一圈；一条臂伸多远表示该来源的引文追溯了多少层。
核心文献 = 题名同时写到研究对象与主题；其余只有在它是核心文献通往来源的必经一环时才保留。相关文献不足 400 篇时全部保留。
用法：python citation_tree.py <课题目录>
"""
import collections, json, math, os, re, sys, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from scipy.optimize import linear_sum_assignment, minimize
from common import project, tsv, load, dump
ROOT, CFG, PROP = project(); LIT = CFG["literature"]; O = os.path.join(ROOT, "literature"); P = {r["id"]: r for r in tsv(os.path.join(O, "papers.tsv"))}; E = [(r["citing"], r["cited"]) for r in tsv(os.path.join(O, "edges.tsv"))]
W = {}
for l in open(os.path.join(O, "works.jsonl"), encoding="utf-8"):
    try: x = json.loads(l)
    except ValueError: continue
    if x["id"] in P: W[x["id"]] = x
SUBJ, TOP, BAD = (re.compile(LIT.get(q) or d, re.I) for q, d in (("subject", ""), ("topic", ""), ("tree_exclude", "(?!)")))
mode = LIT.get("tree") or ("all" if len(P) < 400 else "core")
core = {i for i, r in P.items() if r["seed"] or mode == "all" or SUBJ.search(r["title"]) and TOP.search(r["title"]) and not BAD.search(r["title"])}
up = collections.defaultdict(list); [up[b].append(a) for a, b in E if a in P and b in P]; lev = {i: int(P[i]["level"]) for i in P}; keep = set(core); par = {}
for i in sorted(P, key=lambda i: lev[i]):          # 首次到达的上级里优先核心文献
    c = [a for a in up[i] if lev[a] < lev[i]]
    if c: par[i] = min(c, key=lambda a: (a not in core, lev[a], -int(P[a]["cited"])))
for i in list(core):
    while i in par and par[i] not in keep: i = par[i]; keep.add(i)
kids = collections.defaultdict(list); [kids[a].append(b) for a, b in E if a in keep and b in keep and a != b]
cn = {"引文全部早于截止年": 1, "无引文记录": 2, "引文中无相关文献": 3, "继续": 0}
N = {i: [P[i]["title"][:220], int(P[i]["year"]), P[i]["author"], P[i]["journal"][:60], P[i]["pmid"] or P[i]["doi"].replace("https://doi.org/", ""), [s[:240] for s in P[i]["stats"].split(" ‖ ")[:3] if s], lev[i], cn.get(P[i]["stop"], 4), P[i]["seed"], int(i in core), int(P[i]["n_refs"]), par.get(i, "")] for i in keep}
if len(N) == sum(bool(n[8]) for n in N.values()): sys.exit("没有追溯到相关引文，不生成文献树（白板会自动隐藏该按钮）")
D = dict(nodes=N, kids={a: sorted(set(b), key=lambda x: -N[x][1]) for a, b in kids.items()}); old = load(os.path.join(ROOT, "board", "citations.json"), {}); D["ris"] = {i: f for i, f in old.get("ris", {}).items() if i in N}
if old.get("imp"): D["imp"], D["impDate"] = {i: v for i, v in old["imp"].items() if i in N}, old.get("impDate", "")          # 期刊影响力沿用；新增的文献要重跑 journal_impact.py

# ---------- 研究设计：题名 → PubMed 文献类型与主题词 → 摘要 ----------
K = ["荟萃与系统综述", "叙述性综述", "队列与登记", "病例对照", "横断面与调查", "遗传与家系", "干预试验", "动物与实验", "方法与指南", "设计未标明"]
META = re.compile(r"meta-?analy|systematic(?:ally)? (?:literature )?review|umbrella review|scoping review|pooled analysis", re.I)
CP = os.path.join(O, "epmc_types.json"); EP = load(CP, {})
def ask(ids):
    q = "SRC:MED AND (" + " OR ".join("EXT_ID:" + i for i in ids) + ")"; body = urllib.parse.urlencode(dict(query=q, resultType="core", format="json", pageSize=100)).encode()
    for t in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request("https://www.ebi.ac.uk/europepmc/webservices/rest/searchPOST", data=body), timeout=60) as r: return json.load(r)["resultList"]["result"]
        except Exception: time.sleep(3 * (t + 1))
    print("Europe PMC 暂不可用，只按题名和摘要分类"); return []
need = [x["pmid"] for x in W.values() if x["pmid"] and x["pmid"] not in EP]
with ThreadPoolExecutor(3) as ex:
    for res in ex.map(ask, [need[a:a + 50] for a in range(0, len(need), 50)]):
        for r in res: EP[r["pmid"]] = dict(pt=(r.get("pubTypeList") or {}).get("pubType", []), mesh=[m["descriptorName"] for m in (r.get("meshHeadingList") or {}).get("meshHeading", [])], sub=[q.get("qualifierName", "") for m in (r.get("meshHeadingList") or {}).get("meshHeading", []) for q in (m.get("meshQualifierList") or {}).get("meshQualifier", [])], ab=re.sub("<[^>]+>", " ", r.get("abstractText") or ""))
if need: dump(EP, CP)
src = collections.Counter()
def kind(x):
    e = EP.get(x["pmid"]) or dict(pt=[], mesh=[], sub=[], ab=""); t = x["title"]; a = x["abstract"] or e["ab"]; pt = " | ".join(e["pt"]).lower(); M = set(e["mesh"])
    def out(k, s): src[s] += 1; return k
    # 一、标题写明设计
    if META.search(t) or re.search(r"meta-analysis|systematic review", pt): return out(0, "标题或类型")
    if re.search(r"guideline|consensus development", pt) or re.search(r"guideline|consensus statement|practice parameter|task force|reporting of observational", t, re.I): return out(8, "标题或类型")
    if ("Animals" in M and "Humans" not in M) or re.search(r"\b(?:rats?|mice|mouse|zebrafish|SHR)\b|animal model", t, re.I): return out(7, "主题词")
    if re.search(r"randomized controlled trial|clinical trial(?!s as)|controlled clinical", pt) or re.search(r"randomi[sz]ed|placebo|double-?blind|open-?label|controlled trial|open clinical trial", t, re.I): return out(6, "标题或类型")
    if re.search(r"genome-?wide|mendelian randomi|polygenic|\bGWAS\b|genetic (?:correlation|overlap|architecture|variants?)|heritab|\btwins?\b|sibling|co-twin|polymorphism|linkage (?:study|analysis)|candidate gene|\bSNPs?\b|receptor .{0,25}gene|familial|transmission of|genetic and environmental|family(?:-genetic| study| risk)", t, re.I) or twin(M): return out(5, "标题或主题词")
    if re.search(r"case-?control", t, re.I): return out(3, "标题或类型")
    if re.search(r"cohort|longitudinal|prospective|register|registry|nationwide|follow-?up", t, re.I): return out(2, "标题或类型")
    if re.search(r"cross-?sectional|survey|prevalence", t, re.I) and "review" not in pt: return out(4, "标题或类型")
    if re.search(r"\breview\b", pt) or re.search(r"\breviews?\b|overview", t, re.I) or re.search(r"editorial|comment", pt) or x["type"] in ("review", "editorial", "book", "book-chapter"): return out(1, "标题或类型")
    # 二、PubMed 主题词标明设计
    if "Case-Control Studies" in M: return out(3, "主题词")
    if M & {"Cohort Studies", "Longitudinal Studies", "Follow-Up Studies", "Prospective Studies", "Retrospective Studies", "Registries"}: return out(2, "主题词")
    if M & {"Cross-Sectional Studies", "Health Surveys", "Prevalence"}: return out(4, "主题词")
    # 三、摘要用语
    if META.search(a) and re.search(r"(?:PubMed|MEDLINE|Embase)", a, re.I): return out(0, "摘要")
    if re.search(r"placebo|randomi[sz]ed (?:to|controlled|trial)|open-?label|double-?blind", a, re.I): return out(6, "摘要")
    if re.search(r"cohort|longitudinal|prospective(?:ly)?|followed up|follow-?up (?:study|of)|register|registry|insurance|claims|retrospective", a, re.I): return out(2, "摘要")
    if re.search(r"case-?control|matched controls?|healthy (?:controls?|children|subjects)|control (?:group|subjects|children)|(?:and|with|versus|vs\.?) (?:\d+ )?(?:\S+ ){0,3}controls\b", a, re.I): return out(3, "摘要")
    if re.search(r"cross-?sectional|prevalence|survey|community sample|questionnaire", a, re.I): return out(4, "摘要")
    if a and re.search(r"this (?:review|article|paper) (?:reviews|discusses|summari[sz]es|describes|examines|presents|provides)|we (?:review|discuss|propose|summari[sz]e)|literature|is (?:reviewed|discussed)", a, re.I) and not re.search(r"\bn\s?=\s?\d", a): return out(1, "摘要")
    return out(9, "未判定")
def twin(M): return bool(M & {"Twins", "Twin Studies as Topic", "Twins, Monozygotic", "Genome-Wide Association Study", "Mendelian Randomization Analysis", "Siblings", "Diseases in Twins"})
D["kind"] = {i: kind(W[i]) for i in N}; D["kinds"] = K; print("研究设计", {K[a]: b for a, b in collections.Counter(D["kind"].values()).items()}, "依据", dict(src))

# ---------- 二维排版 ----------
CW, CH, SX, SY, K, CX, CY = 620, 314, 353, 377, 1.68, 1000, 580          # 卡片、半步长、横向拉伸、中心椭圆
CAT = [tuple(x) for x in LIT.get("categories", [])]
cat = {i: next((c for c, r in CAT if re.search(r, n[0], re.I)), "其他") for i, n in N.items()}
ch = collections.defaultdict(list); [ch[n[11]].append(i) for i, n in N.items() if n[11]]
seeds = [i for i, n in N.items() if n[8]]; order = {}
def walk(i, out):
    out.append(i); [walk(c, out) for c in sorted(ch[i], key=lambda c: (cat[c], -N[c][1]))]; return out
sub = {s: walk(s, [])[1:] for s in seeds}; big = sorted([s for s in seeds if sub[s]], key=lambda s: -len(sub[s])); lone = [s for s in seeds if not sub[s]]
half = (len(big) + 1) // 2; ring = [x for p in zip(big[:half], big[half:][::-1] + [None]) for x in p if x]          # 大小来源相间，长臂之间留出空隙
CELL = 2 * SX * SY / K; L = max(n[6] for n in N.values()); cnt = np.array([[max(1.6, sum(N[x][6] == l for x in sub[s])) if any(N[x][6] == l for x in sub[s]) else 0 for l in range(1, L + 1)] for s in ring], float); FILL = .74; W0 = 2 * math.pi - math.radians(1.2) * len(ring)
R0 = math.sqrt((CY + CH * .3)**2 + 2 * CELL * len(seeds) / (2 * math.pi * .74)); need = 2 * CELL * cnt / FILL                       # 每层面积 = w/2·(r²−r'²)
soft = lambda x: (lambda w: sum(np.linalg.norm(need[:, l] / w, 9) for l in range(L)))(np.exp(x) / np.exp(x).sum() * W0)
x = minimize(soft, np.log(cnt.sum(1)**.6), method="L-BFGS-B").x; w = np.minimum(np.exp(x) / np.exp(x).sum() * W0, 1.9); GAP = (2 * math.pi - w.sum()) / len(ring); rb = [R0]
for l in range(L): rb.append(max(math.sqrt(rb[-1]**2 + (need[:, l] / w).max()), rb[-1] + 2.1 * SY))
a = -math.pi / 2 - w[0] / 2; T, sec, band = {}, [], {}
for q, s in enumerate(ring):
    mid = a + w[q] / 2; top = max(N[x][6] for x in sub[s]); T[s] = (mid, R0 - SY * .9); band[s] = (0, R0)
    for l in range(1, top + 1):
        g = sorted([x for x in sub[s] if N[x][6] == l], key=lambda x: (cat[N[x][11]], N[x][11], cat[x], -N[x][1])); r0, r1 = rb[l - 1], rb[l]; hw = min(w[q], need[q, l - 1] * 1.12 / (r1**2 - r0**2)) / 2 * .93
        for k, i in enumerate(g): f = (k * .618034 + .5) % 1; T[i] = (mid - hw + 2 * hw * (k + .5) / len(g), math.sqrt(r0**2 + f * (r1**2 - r0**2))); band[i] = (r0, r1)
    sec.append(dict(seed=s, m=mid, w=w[q], n=len(sub[s]), top=top)); a += w[q] + GAP
used = [T[s][0] % (2 * math.pi) for s in ring]
for s in lone: u = sorted(used); g = max(((u[(j + 1) % len(u)] - u[j]) % (2 * math.pi) or 7, u[j]) for j in range(len(u))); y = (g[1] + g[0] / 2) % (2 * math.pi); used.append(y); T[s] = (y, R0 - SY * 1.6); band[s] = (0, R0)
S = np.array([(i * SX, j * SY) for i in range(-90, 91) for j in range(-60, 61) if (i + j) % 2 == 0 and math.hypot(i * SX / K, j * SY) <= rb[-1] + SY and (i * SX / (CX + CW * .52))**2 + (j * SY / (CY + CH * .52))**2 >= 1], float)
ids = list(N); X = np.array([(T[i][1] * math.cos(T[i][0]), T[i][1] * math.sin(T[i][0])) for i in ids]); B = np.array([band[i] for i in ids]); U = np.column_stack([S[:, 0] / K, S[:, 1]]); sr = np.hypot(*U.T)
C = (U[None, :, 0] - X[:, :1])**2 + (U[None, :, 1] - X[:, 1:])**2; out = np.maximum(0, np.maximum(B[:, :1] - sr[None], sr[None] - B[:, 1:])); C = C + 40 * out**2 + (out > 0) * 4e6; _, col = linear_sum_assignment(C); pos = {i: [int(S[q][0]), int(S[q][1])] for i, q in zip(ids, col)}
P = np.array([pos[i] for i in ids], float); assert len({tuple(p) for p in P}) == len(ids); xx, yy = abs(P[:, None] - P[None])[..., 0], abs(P[:, None] - P[None])[..., 1]; O = (xx < CW) & (yy < CH); np.fill_diagonal(O, 0); assert not O.any(), "重叠"
rr = np.hypot(P[:, 0] / K, P[:, 1]); off = out[range(len(ids)), col]; print("落在本层圈内", f"{(off < 1).mean():.1%}", "最大越界", round(off.max())); assert (off < 1).mean() > .97

# 每条臂的外形：逐圈取实际卡片的角度范围，再连成平滑曲线
wrap_ = lambda t: (t + math.pi) % (2 * math.pi) - math.pi
def outline(c):
    pts = []; m = c["m"]
    for l in range(1, c["top"] + 1):
        g = [pos[x] for x in sub[c["seed"]] if N[x][6] == l]; th = [wrap_(math.atan2(y + dy, (x + dx) / K) - m) for x, y in g for dx in (-CW * .56, CW * .56) for dy in (-CH * .58, CH * .58)]; r = [math.hypot((x + dx) / K, y + dy) for x, y in g for dx in (-CW * .5, CW * .5) for dy in (-CH * .5, CH * .5)]; pts.append((min(th), max(th), (rb[l - 1] + rb[l]) / 2, max(r)))
    s0 = min(.5 * c["w"], .2); left = [(-min(s0, abs(pts[0][0])), R0 * .97)] + [(p[0], p[2]) for p in pts]; right = [(min(s0, pts[0][1]), R0 * .97)] + [(p[1], p[2]) for p in pts]; e = pts[-1][3] + 130; left.append((pts[-1][0] * .92, e)); right.append((pts[-1][1] * .92, e))
    xy = [(K * r * math.cos(m + t), r * math.sin(m + t)) for t, r in left + right[::-1]]; f = lambda p: f"{p[0]:.0f} {p[1]:.0f}"; mid = lambda p, q: ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2); d = "M" + f(xy[0]) + " L" + f(mid(xy[0], xy[1]))
    for j in range(1, len(xy) - 1): d += " Q" + f(xy[j]) + " " + f(mid(xy[j], xy[j + 1]))
    return d + " L" + f(xy[-1]) + " Z", e
LW, LH = 2950, 940; boxes = [(x, y, CW, CH) for x, y in P]; free = lambda x, y, w_, h_, pad: all(abs(x - b[0]) >= (w_ + b[2]) / 2 + pad or abs(y - b[1]) >= (h_ + b[3]) / 2 + pad for b in boxes)
for c in sorted(sec, key=lambda c: -c["n"]):
    c["d"], e = outline(c); best = None
    for r in np.arange(e, rb[-1] * 1.6, 120):
        for t in (0, .03, -.03, .06, -.06, .1, -.1, .15, -.15):
            x, y = K * r * math.cos(c["m"] + t), r * math.sin(c["m"] + t)
            if free(x, y, LW, LH, 110): best = (x, y); break
        if best: break
    c["lab"] = [round(best[0]), round(best[1])]; c["tip"] = [round(K * (e - 60) * math.cos(c["m"])), round((e - 60) * math.sin(c["m"]))]; boxes.append((*best, LW, LH))
ticks = []
for l in range(1, L + 1):
    q = [(abs(wrap_(t - math.pi * .22)), t) for t in np.linspace(0, 2 * math.pi, 721)]; t = next((t for _, t in sorted(q) if free(K * rb[l] * math.cos(t), rb[l] * math.sin(t), 1150, 420, 40)), None)
    if t is not None: x, y = K * rb[l] * math.cos(t), rb[l] * math.sin(t); ticks.append([l, round(x), round(y)]); boxes.append((x, y, 1150, 420))
Bx = np.array(boxes); box = [float((Bx[:, 0] - Bx[:, 2] / 2).min()) - 500, float((Bx[:, 1] - Bx[:, 3] / 2).min()) - 500, float((Bx[:, 0] + Bx[:, 2] / 2).max()) + 500, float((Bx[:, 1] + Bx[:, 3] / 2).max()) + 500]
D.update(pos=pos, cat=cat, sectors=[{k: v for k, v in c.items() if k not in ("m", "w")} for c in sec], geo=dict(w=CW, h=CH, k=K, cx=CX, cy=CY, r0=round(R0), r1=round(rb[-1]), rings=[round(r) for r in rb], ticks=ticks, box=[round(v) for v in box]))
dump(D, os.path.join(ROOT, "board", "citations.json"))
print("文献", len(ids), "圈半径", [round(r) for r in rb], "画布", [round(v) for v in box], "标签", len(sec), "圈标", len(ticks), "\n分类", collections.Counter(cat.values()).most_common(6))

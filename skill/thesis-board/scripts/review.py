#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
系统综述流程：补上白板没有的规范环节。数据都在 <课题目录>/review/，脚本只算数、对账、拦缺项，纳入与评价的判断由人或模型填表。
  python review.py init    <课题目录>               写 protocol.json 空表（问题、纳入排除、数据库、结局、偏倚工具、合并方法）
  python review.py lock    <课题目录>               检索前锁定方案；之后改动另写 amendments.md
  python review.py search  <课题目录>               按方案逐库检索并留档（PubMed、Europe PMC、Crossref、OpenAlex、ClinicalTrials.gov），去重写 records.tsv
  python review.py snow    <课题目录>               从已纳入文献和同题综述向前、向后各追一层引文（NIH iCite），写进检索留档；之后重跑 search 合并
  python review.py screen  <课题目录>               对两份独立筛选表 screen_甲.tsv、screen_乙.tsv：一致率、Kappa、待裁决清单
  python review.py unseen  <课题目录>               估计还漏多少：来源重叠、逐式新增、已知答案三条线
  python review.py extract <课题目录>               对两份独立提取表 extract_甲.tsv、extract_乙.tsv 逐格比对
  python review.py rob     <课题目录>               偏倚评价表是否填全、有没有依据；画黑白汇总图
  python review.py pool    <课题目录>               合并效应、异质性、预测区间、逐一剔除、亚组、小样本偏倚；画森林图
  python review.py grade   <课题目录>               证据确信度：逐项降级升级必须有理由
  python review.py flow    <课题目录>               核对筛选人数并画流程图
  python review.py check   <课题目录>               按 PRISMA 2020 的 27 项查缺，缺必报项返回 1
字段说明见 references/系统综述.md
"""
import collections, csv, datetime, hashlib, io, itertools, json, math, os, re, sys, time, urllib.parse, urllib.request, xml.etree.ElementTree as ET
from html import escape, unescape
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from common import *; import multilang as ml
import numpy as np; from scipy import stats
UA = {"User-Agent": "research-board/1.0"}; now = lambda: datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
def rows(p): return list(csv.DictReader(io.open(p, encoding="utf-8-sig"), delimiter="\t")) if os.path.exists(p) else []
def save(p, R, cols=None):
    cols = cols or list(R[0]) if R else cols or []
    with io.open(p, "w", encoding="utf-8", newline="") as f: w = csv.DictWriter(f, cols, delimiter="\t", extrasaction="ignore"); w.writeheader(); w.writerows(R)
def get(u, js=True, hdr={}):
    for k in range(4):
        try: b = urllib.request.urlopen(urllib.request.Request(u, headers={**UA, **hdr}), timeout=40).read().decode("utf-8", "replace"); return json.loads(b) if js else b
        except Exception as e: err = e; time.sleep(2 * (k + 1))
    raise OSError(f"取不到 {u[:90]}：{err}")
enc = urllib.parse.quote; tkey = lambda t: ml.norm(t)[:90]; long_ = lambda t: ml.weight(t) > ml.LONG; dkey = lambda d: re.sub(r"^https?://(dx\.)?doi\.org/", "", (d or "").strip().lower())
# ---------- 检索 ----------
def s_pubmed(q, cap):
    b = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"; r = get(b + f"esearch.fcgi?db=pubmed&retmode=json&retmax={min(cap, 9999)}&term=" + enc(q))["esearchresult"]; return int(r["count"]), by_pmid(r["idlist"])
def by_pmid(I):
    b = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"; O = []
    for k in range(0, len(I), 200):
        X = ET.fromstring(get(b + "efetch.fcgi?db=pubmed&retmode=xml&id=" + ",".join(I[k:k + 200]), False)); time.sleep(.4)
        for a in [*X.iter("PubmedArticle"), *X.iter("PubmedBookArticle")]:
            T = lambda p: "".join((a.find(p).itertext())) if a.find(p) is not None else ""; O.append(dict(pmid=T(".//PMID"), doi=next((i.text for i in a.findall(".//PubmedData/ArticleIdList/ArticleId") if i.get("IdType") == "doi"), "") or "", title=T(".//ArticleTitle") or T(".//BookTitle"), year=(re.search(r"\d{4}", T(".//JournalIssue/PubDate")) or [""])[0], abstract=" ".join("".join(x.itertext()) for x in a.findall(".//Abstract/AbstractText")), type=";".join(x.text or "" for x in a.findall(".//PublicationType"))))
    return O
def snow(seeds):
    """向后（参考文献）加向前（被引）一层，返回 {pmid: {来源种子}} 与没有引文数据的种子。"""
    E = collections.defaultdict(set); none = []
    for k in range(0, len(seeds), 100):
        D = {str(x["pmid"]): x for x in get("https://icite.od.nih.gov/api/pubs?pmids=" + ",".join(seeds[k:k + 100])).get("data", [])}
        for i in seeds[k:k + 100]:
            x = D.get(i, {}); L = [str(v["pmid"] if isinstance(v, dict) else v) for f in ("references", "cited_by", "citedByPmids", "citedPmids") for v in (x.get(f) or [])]; [E[j].add(i) for j in L]; L or none.append(i)
    [E.pop(i, None) for i in seeds]; return E, none
def lopsided(r):
    """比值的区间在对数尺度上应以点估计为中心；偏得太多多半是抄错或原文印错。返回偏离占半宽的比例。"""
    try: e, l, h = (math.log(float(r[k])) for k in ("est", "lo", "hi"))
    except (KeyError, ValueError, TypeError): return 0.
    return abs(e - (l + h) / 2) / ((h - l) / 2) if h > l else 9.
def s_epmc(q, cap):
    c = "*"; O = []; n = None
    while len(O) < cap:
        r = get(f"https://www.ebi.ac.uk/europepmc/webservices/rest/search?format=json&resultType=core&pageSize=500&cursorMark={enc(c)}&query=" + enc(q)); n = r["hitCount"]; L = r["resultList"]["result"]; O += [dict(pmid=x.get("pmid", ""), doi=x.get("doi", ""), title=x.get("title", ""), year=x.get("pubYear", ""), abstract=re.sub("<[^>]+>", " ", x.get("abstractText", "")), type=";".join(x.get("pubTypeList", {}).get("pubType", []))) for x in L]
        if not L or r.get("nextCursorMark") in (None, c): break
        c = r["nextCursorMark"]
    return n, O[:cap]
def s_crossref(q, cap):
    r = get(f"https://api.crossref.org/works?rows={min(cap, 1000)}&select=DOI,title,issued,abstract,type&query.title=" + enc(q))["message"]; return r["total-results"], [dict(pmid="", doi=x["DOI"], title=(x.get("title") or [""])[0], year=str(((x.get("issued") or {}).get("date-parts") or [[""]])[0][0] or ""), abstract=re.sub("<[^>]+>", " ", x.get("abstract", "")), type=x.get("type", "")) for x in r["items"]]
def s_openalex(q, cap):
    O = []; p = 1; n = None; k = ml.openalex_key()
    while len(O) < cap and p <= 10:
        r = get(f"https://api.openalex.org/works?per-page=200&page={p}&select=doi,ids,title,publication_year,type,abstract_inverted_index&filter=title_and_abstract.search:" + enc(q), hdr={"Authorization": "Bearer " + k} if k else {}); n = r["meta"]["count"]
        for x in r["results"]:
            v = x.get("abstract_inverted_index") or {}; w = sorted((i, k) for k, I in v.items() for i in I); O.append(dict(pmid=re.sub(r"\D", "", (x.get("ids") or {}).get("pmid", "")), doi=dkey(x.get("doi")), title=x.get("title") or "", year=str(x.get("publication_year") or ""), abstract=" ".join(k for _, k in w), type=x.get("type") or ""))
        if len(r["results"]) < 200: break
        p += 1
    return n, O[:cap]
def s_ctgov(q, cap):
    r = get(f"https://clinicaltrials.gov/api/v2/studies?countTotal=true&pageSize={min(cap, 1000)}&query.term=" + enc(q)); O = []
    for x in r["studies"]: i = x["protocolSection"]["identificationModule"]; O.append(dict(pmid="", doi="", title=i.get("officialTitle") or i.get("briefTitle", ""), year=x["protocolSection"].get("statusModule", {}).get("startDateStruct", {}).get("date", "")[:4], abstract=x["protocolSection"].get("descriptionModule", {}).get("briefSummary", ""), type="试验注册", nct=i["nctId"]))
    return r.get("totalCount", len(O)), O
DB = dict(PubMed=s_pubmed, EuropePMC=s_epmc, Crossref=s_crossref, OpenAlex=s_openalex, ClinicalTrials=s_ctgov, **ml.AUTO)          # 后面这些是中文和其他语种来源，见 references/多语种文献.md
def ask(q, i, V):
    """查一条式子，返回 (命中数, 记录, 怎么查的)。知网等只读人工导出文件，放在 review/exports/。"""
    if q["db"] in ml.AUTO: n, O = ml.AUTO[q["db"]](q["q"], q.get("cap", 2000), q.get("lang", "")); return n, O, "程序" + ("；" + ml.q_cnj.note if q["db"] == "期刊官网" else "")
    if q["db"] not in ml.MANUAL: return *DB[q["db"]](q["q"], q.get("cap", 2000)), "程序"
    F, h, d = ml.exports(os.path.join(V, "exports"), i, q["db"])
    if not F: raise OSError(f"等人工导出：放进 review/exports/第{i}式_{q['db']}_命中N_日期.txt")
    O = [o for f in F for o in ml.imported(f)[1]]; return h if h is not None else len(O), O, "人工导出" + (f" {d}" if d else "，没写检索日期") + ("" if h is not None else "，没写页面命中数")
def dedupe(L):
    """按 PMID、DOI、题名加年份（容差一年）合并；题名相同但编号不同的不并（书章常同名）。返回 (记录, 合并数)。"""
    O = []; ix = {}
    for x in L:
        y = int(x["year"]) if str(x["year"]).isdigit() else 0; t = tkey(x["title"]); A_ = [a for a in {t, *map(tkey, (x.get("alt") or "").split(" ‖ "))} if long_(a)]; K = [("p", x["pmid"])] * bool(x["pmid"]) + [("d", dkey(x["doi"]))] * bool(x["doi"]) + [("t", a, y + d) for a in A_ for d in (-1, 0, 1)]; h = next((ix[k] for k in K[:2 if x["pmid"] and x["doi"] else 1] if k in ix), None) if (x["pmid"] or x["doi"]) else None
        if h is None: h = next((ix[k] for k in K if k in ix and not (k[0] == "t" and any(x[q] and O[ix[k]][q] and f(x[q]) != f(O[ix[k]][q]) for q, f in (("pmid", str), ("doi", dkey))))), None)
        if h is None: h = len(O); O.append(dict(x, src=set(), qs=set(), type=x.get("type", "")))
        o = O[h]; o["src"].add(x["src"]); o["qs"].add(x.get("qn")); o["title"] != x["title"] and x["title"] and tkey(x["title"]) != tkey(o["title"]) and tkey(x["title"]) not in map(tkey, (o.get("alt") or "").split(" ‖ ")) and o.update(alt=" ‖ ".join(filter(None, [o.get("alt"), x["title"]]))); [o.__setitem__(k, x[k]) for k in ("pmid", "doi", "abstract", "year", "title", "alt", "lang", "journal", "url") if not o.get(k) and x.get(k)]
        for k in [("p", o["pmid"]), ("d", dkey(o["doi"]))] + [("t", a, y) for a in A_]:
            if k[-1]: ix.setdefault(k, h)
    return O, len(L) - len(O)
# ---------- 筛选与漏检 ----------
def kappa(A, B):
    C = sorted(set(A) | set(B)); n = len(A); po = sum(a == b for a, b in zip(A, B)) / n; pe = sum(A.count(c) * B.count(c) for c in C) / n ** 2; return po, (po - pe) / (1 - pe) if pe < 1 else float("nan")
def chao(S):
    """S：每篇相关文献被哪些来源找到。返回 已找到、Chao 下界估计、两两重叠估计。"""
    f = collections.Counter(len(s) for s in S); n = len(S); m = len(set().union(*S)) if S else 0; f1, f2 = f[1], f[2]; k = (m - 1) / m if m else 0; N = n + k * (f1 * (f1 - 1) / (2 * (f2 + 1)) if f2 == 0 else f1 ** 2 / (2 * f2)); P = {}
    for a, b in itertools.combinations(sorted(set().union(*S)) if S else [], 2):
        x = sum(a in s for s in S); y = sum(b in s for s in S); c = sum(a in s and b in s for s in S); P[a, b] = ((x + 1) * (y + 1) / (c + 1) - 1, x, y, c)
    return n, N, P
def stop_p(total, seen, found, target=.95):
    """按随机顺序读了 seen 篇、找到 found 篇相关时，检验“召回低于 target”。P 小才可停。total 为全部待读篇数。"""
    K = math.floor(found / target) + 1; return float(stats.hypergeom.cdf(found, total, min(K, total), seen)) if total - seen >= K - found else 0.0
# ---------- 合并 ----------
def pool(y, se, method="REML"):
    y, v = np.asarray(y, float), np.asarray(se, float) ** 2; k = len(y); w = 1 / v; mf = (w * y).sum() / w.sum(); Q = (w * (y - mf) ** 2).sum(); dl = max(0, (Q - (k - 1)) / (w.sum() - (w ** 2).sum() / w.sum())) if k > 1 else 0.; t = dl
    if method == "REML" and k > 1:
        def nl(t): W = 1 / (v + t); m = (W * y).sum() / W.sum(); return .5 * (np.log(v + t).sum() + np.log(W.sum()) + (W * (y - m) ** 2).sum())
        from scipy.optimize import minimize_scalar; r = minimize_scalar(nl, bounds=(0, max(10 * dl, 10 * y.var(ddof=1), 1e-6)), method="bounded", options=dict(xatol=1e-10)); t = r.x if r.fun < nl(0) else 0.
    W = 1 / (v + t); m = (W * y).sum() / W.sum(); s = W.sum() ** -.5; q = (W * (y - m) ** 2).sum() / (k - 1) if k > 1 else 1; hk = s * math.sqrt(max(1, q)); tc = stats.t.ppf(.975, k - 1) if k > 1 else 1.96; ph = math.sqrt(t + s * s)
    tp = stats.t.ppf(.975, k - 2) if k > 2 else float("nan"); typ = (k - 1) * w.sum() / (w.sum() ** 2 - (w ** 2).sum()) if k > 1 else float("nan")
    return dict(k=k, est=m, se=s, lo=m - 1.959964 * s, hi=m + 1.959964 * s, hk_se=hk, hk_lo=m - tc * hk, hk_hi=m + tc * hk, tau2=t, Q=Q, Qp=float(stats.chi2.sf(Q, k - 1)) if k > 1 else float("nan"), I2=100 * t / (t + typ) if k > 1 else 0., pi_lo=m - tp * ph, pi_hi=m + tp * ph, fixed=mf, w=(W / W.sum()).tolist())
def egger(y, se): r = stats.linregress(1 / np.asarray(se, float), np.asarray(y, float) / np.asarray(se, float)); return r.intercept, r.intercept_stderr, 2 * stats.t.sf(abs(r.intercept / r.intercept_stderr), len(y) - 2)
def effect(r):
    """一行转成 (估计, 标准误)。认四格表 a b c d、两组均数、比值加区间、相关系数，或直接给 est se。"""
    g = lambda k: float(r[k]) if str(r.get(k, "")).strip() not in ("", "NA") else None; m = r.get("measure", "OR")
    if g("a") is not None:
        a, b, c, d = (g(k) for k in "abcd")
        if 0 in (a, b, c, d): a, b, c, d = a + .5, b + .5, c + .5, d + .5
        return (math.log(a * d / b / c), math.sqrt(1 / a + 1 / b + 1 / c + 1 / d)) if m == "OR" else (math.log(a / (a + b) / (c / (c + d))), math.sqrt(1 / a - 1 / (a + b) + 1 / c - 1 / (c + d)))
    if g("m1") is not None:
        n1, n2 = g("n1"), g("n2"); s1, s2 = g("sd1"), g("sd2"); d = g("m1") - g("m2")
        if m == "MD": return d, math.sqrt(s1 ** 2 / n1 + s2 ** 2 / n2)
        df = n1 + n2 - 2; sp = math.sqrt(((n1 - 1) * s1 ** 2 + (n2 - 1) * s2 ** 2) / df); J = 1 - 3 / (4 * df - 1); h = J * d / sp; return h, math.sqrt(1 / n1 + 1 / n2 + h * h / (2 * (n1 + n2)))
    if g("r") is not None: return math.atanh(g("r")), 1 / math.sqrt(g("n") - 3)
    if g("se") is not None: return g("est"), g("se")
    e, l, h = g("est"), g("lo"), g("hi"); L = math.log if m in ("OR", "RR", "HR", "IRR") else float; return L(e), (L(h) - L(l)) / 3.919928
RATIO = ("OR", "RR", "HR", "IRR")
# ---------- 图：黑白矢量 ----------
def svg(w, h, B): return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" font-family="Times New Roman, SimSun, serif" font-size="13"><rect width="{w}" height="{h}" fill="#fff"/>' + "".join(B) + "</svg>"
tx = lambda x, y, s, a="start", b=0, z=13: f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{a}" font-size="{z}"' + (' font-weight="bold"' if b else "") + f">{escape(str(s))}</text>"
ln = lambda a, b, c, d, k="": f'<line x1="{a:.1f}" y1="{b:.1f}" x2="{c:.1f}" y2="{d:.1f}" stroke="#000" {k}/>'
def forest(R, p, m):
    x = lambda v: 300 + (v - lo) / (hi - lo) * 300; f = math.exp if m in RATIO else float; A = [r["y"] - 1.96 * r["s"] for r in R] + [r["y"] + 1.96 * r["s"] for r in R] + [0, p["pi_lo"] if p["k"] > 2 else 0, p["pi_hi"] if p["k"] > 2 else 0]; q = np.quantile(A, [.02, .98]); lo, hi = min(q[0], 0) - .05, max(q[1], 0) + .05; H = 40 + 22 * len(R) + 80; c = lambda v: min(max(v, lo), hi)
    B = [tx(10, 20, "研究", b=1), tx(615, 20, f"{m}（95%置信区间）", b=1), tx(890, 20, "权重%", "end", 1), ln(10, 28, 890, 28), ln(x(0), 30, x(0), H - 42, 'stroke-dasharray="3 3"')]
    for i, r in enumerate(R):
        Y = 46 + 22 * i; z = 3 + 9 * math.sqrt(r["w"] / max(q["w"] for q in R)); B += [tx(10, Y + 4, r["study"][:44]), ln(x(c(r["y"] - 1.96 * r["s"])), Y, x(c(r["y"] + 1.96 * r["s"])), Y), f'<rect x="{x(c(r["y"])) - z / 2:.1f}" y="{Y - z / 2:.1f}" width="{z:.1f}" height="{z:.1f}" fill="#777"/>', tx(615, Y + 4, f"{f(r['y']):.2f}（{f(r['y'] - 1.96 * r['s']):.2f}，{f(r['y'] + 1.96 * r['s']):.2f}）"), tx(890, Y + 4, f"{100 * r['w']:.1f}", "end")]
    Y = 52 + 22 * len(R); B += [tx(10, Y + 4, "随机效应合并", b=1), f'<path d="M{x(c(p["hk_lo"])):.1f} {Y}L{x(p["est"]):.1f} {Y - 7}L{x(c(p["hk_hi"])):.1f} {Y}L{x(p["est"]):.1f} {Y + 7}Z" fill="#000"/>', tx(615, Y + 4, f"{f(p['est']):.2f}（{f(p['hk_lo']):.2f}，{f(p['hk_hi']):.2f}）", b=1)]
    if p["k"] > 2: B += [tx(10, Y + 26, "预测区间"), ln(x(c(p["pi_lo"])), Y + 22, x(c(p["pi_hi"])), Y + 22, 'stroke-width="2"'), tx(615, Y + 26, f"（{f(p['pi_lo']):.2f}，{f(p['pi_hi']):.2f}）")]
    T = [v for v in ((.1, .2, .5, 1, 2, 5, 10, 20) if m in RATIO else np.round(np.linspace(lo, hi, 5), 2)) if lo <= (math.log(v) if m in RATIO else v) <= hi]; B += [ln(300, H - 42, 600, H - 42)] + [ln(x(math.log(v) if m in RATIO else v), H - 42, x(math.log(v) if m in RATIO else v), H - 37) + tx(x(math.log(v) if m in RATIO else v), H - 24, f"{v:g}", "middle", z=11) for v in T] + [tx(10, H - 6, f"异质性：I²={p['I2']:.0f}%，τ²={p['tau2']:.3f}，Q={p['Q']:.1f}（P={p['Qp']:.3g}）", z=12)]
    return svg(900, H, B)
def flowsvg(c):
    b = lambda x, y, w, h, L: [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="#fff" stroke="#000"/>'] + [tx(x + 10, y + 20 + 18 * i, l) for i, l in enumerate(L)]; ar = lambda a, y, d, z: [ln(a, y, d, z, 'marker-end="url(#a)"')]; ex = [f"{k}：{v}" for k, v in c["fulltext_excluded"].items()]; D = [f"{k}：{v}" for k, v in c["db"].items()]; h0 = 30 + 18 * len(D); y1 = 40 + h0 + 30; hx = max(46, 30 + 18 * len(ex)); y = [y1, y1 + 76, y1 + 152, y1 + 152 + max(76, hx + 30)]
    B = ['<defs><marker id="a" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="8" markerHeight="8" orient="auto"><path d="M0 0L8 4L0 8Z"/></marker></defs>'] + b(20, 20, 330, h0, [f"检索到的记录：{sum(c['db'].values())}"] + D) + b(420, 20, 330, 46, [f"去除重复：{c['duplicates']}"]) + b(20, y[0], 330, 46, [f"读题名摘要：{c['screened']}"]) + b(420, y[0], 330, 46, [f"排除：{c['ta_excluded']}"]) + b(20, y[1], 330, 46, [f"找全文：{c['sought']}"]) + b(420, y[1], 330, 46, [f"没有取到全文：{c['not_retrieved']}"]) + b(20, y[2], 330, 46, [f"读全文：{c['assessed']}"]) + b(420, y[2], 330, hx, [f"排除：{sum(c['fulltext_excluded'].values())}"] + ex) + b(20, y[3], 330, 46, [f"纳入研究：{c['included']}"])
    B += ar(350, 43, 420, 43) + ar(185, 20 + h0, 185, y[0]) + ar(350, y[0] + 23, 420, y[0] + 23) + ar(185, y[0] + 46, 185, y[1]) + ar(350, y[1] + 23, 420, y[1] + 23) + ar(185, y[1] + 46, 185, y[2]) + ar(350, y[2] + 23, 420, y[2] + 23) + ar(185, y[2] + 46, 185, y[3]); return svg(770, y[3] + 66, B)
# ---------- 主程序 ----------
PROT = dict(title="", question=dict(人群="", 暴露或干预="", 对照="", 结局="", 研究类型=""), rationale="", include=[], exclude=[], queries=[dict(db="PubMed", q="", cap=2000)], not_searched=[dict(db="Embase", why="")], gold=[], primary_outcome="", measure="OR", subgroups=[], rob_tool="", rob_domains=[], min_diff="", registration="未注册", funding="", competing="", limits="")
ITEMS = [(1, "题名写明是系统综述", "m:系统综述|荟萃|meta|systematic"), (2, "结构化摘要", "人工"), (3, "理由", "p:rationale"), (4, "目的与问题", "p:question"), (5, "纳入排除标准", "p:include"), (6, "信息来源与日期", "f:searches.json"), (7, "每个库的完整检索式", "f:searches.json"), (8, "筛选过程，几人独立", "f:screen_乙.tsv"), (9, "提取过程，几人独立", "f:extract_乙.tsv"), (10, "提取哪些变量", "f:extract_甲.tsv"), (11, "偏倚评价工具", "p:rob_tool"), (12, "效应量", "p:measure"), (13, "合并方法", "f:pool.json"), (14, "报告偏倚的评价", "f:pool.json"), (15, "确信度评价方法", "f:grade.json"), (16, "筛选流程与排除清单", "f:flow.json"), (17, "纳入研究特征", "f:included.tsv"), (18, "各研究偏倚", "f:rob.tsv"), (19, "各研究结果", "f:pool.json"), (20, "合并结果", "f:pool.json"), (21, "报告偏倚结果", "f:pool.json"), (22, "确信度结果", "f:grade.json"), (23, "讨论与局限", "p:limits"), (24, "注册与方案", "p:registration"), (25, "资助", "p:funding"), (26, "利益冲突", "p:competing"), (27, "数据与代码可得", "人工")]
def counts(R, V):
    s = load(os.path.join(V, "searches.json")); D = rows(os.path.join(V, "decisions.tsv")); a = [d for d in D if d["ta"] == "纳入"]; g = [d for d in a if d.get("fulltext") == "取到"]; x = collections.Counter(d["reason"] or "没写原因" for d in g if d["final"] != "纳入"); lab = lambda q: q["db"] + ("（没查成）" if q.get("failed") else ""); raw = collections.OrderedDict((k, 0) for k in dict.fromkeys(lab(q) for q in s["queries"])); [raw.__setitem__(lab(q), raw[lab(q)] + q["got"]) for q in s["queries"]]
    return dict(db=raw, duplicates=s["merged"], screened=len(D), ta_excluded=len(D) - len(a), sought=len(a), not_retrieved=len(a) - len(g), assessed=len(g), fulltext_excluded=dict(x.most_common()), included=sum(d["final"] == "纳入" for d in g)), s
def unseen(V):
    M = rows(os.path.join(V, "records.tsv")); D = {d["id"]: d for d in rows(os.path.join(V, "decisions.tsv"))}; inc = [m for m in M if (D.get(m["id"], {}).get("final") or D.get(m["id"], {}).get("ta")) == "纳入"]; s = load(os.path.join(V, "searches.json")); P = load(os.path.join(V, "protocol.json")); n, N, W = chao([set(m["src"].split(";")) for m in inc]) if inc else (0, 0, {}); seen = set(); C = []
    U = [set(m["src"].split(";")) for m in inc]; same = []
    for (a, b), (_, x, y, c) in W.items():
        if min(x, y) >= 5 and c / min(x, y) >= .85: same.append(f"{a}、{b}")
    for i, q in enumerate(s["queries"]): h = {m["id"] for m in inc if str(i + 1) in m["queries"].split(";")}; q.get("failed") or C.append(dict(n=i + 1, db=q["db"], new=len(h - seen), hit=len(h), read=q["got"])); seen |= h
    G = P.get("gold", []); K = {dkey(m["doi"]) for m in M} | {m["pmid"] for m in M}; miss = [g for g in G if not ({dkey(g.get("doi")), str(g.get("pmid", ""))} - {""}) & K]; g = len(G) - len(miss); z = 1.96; p = g / len(G) if G else 0; d = 1 + z * z / len(G) if G else 1; w = [round(((p + z * z / 2 / len(G)) + e * z * math.sqrt(p * (1 - p) / len(G) + z * z / 4 / len(G) ** 2)) / d, 3) for e in (-1, 1)] if G else None
    turned = len({x["db"].split("第")[0] for x in C if x["hit"]} - ({same[0].split("、")[1]} if same else set())) >= 2 and any("追引" in x["db"] for x in C); dry = len(C) > 1 and all(x["new"] == 0 for x in C[-2:]) or bool(C) and "追引" in C[-1]["db"] and C[-1]["new"] == 0
    v = "仍有新增，继续查" if not dry else "没有已知答案可对，只能说这些来源查不出新的" if not G else f"已知答案只检到 {g}/{len(G)}，属于没找到，不是没有；换检索词或换来源" if p < .9 else "这些来源见底，但还没有换方向（追引、换检索词、全文检索）" if not turned else "可以停：换过方向、连续没有新增、已知答案过九成。写明停在哪些来源"
    return dict(same=same, gold_ci=w, verdict=v, found=n, est=N, pairs={"、".join(k): v for k, v in W.items()}, curve=C, gold=len(G), gold_found=g, gold_missed=miss)
def main():
    sys.stdout.reconfigure(encoding="utf-8"); a = sys.argv[1:]
    if len(a) < 2: sys.exit(__doc__)
    c, R = a[0], os.path.abspath(a[1]); V = os.path.join(R, "review"); J = lambda n: os.path.join(V, n); os.makedirs(V, exist_ok=True); P = load(J("protocol.json"), None)
    if c == "init": assert not P, "已有方案，不覆盖"; dump(PROT, J("protocol.json")); return print("已写", J("protocol.json"))
    assert P, "先运行 init 并填写方案"; H = hashlib.sha256(open(J("protocol.json"), "rb").read()).hexdigest(); L = load(J("lock.json"), None)
    if c == "lock":
        assert not L, "已锁定；改动写 amendments.md"; assert not os.path.exists(J("searches.json")), "已经检索过，不能再说是检索前锁定"; bad = [k for k in ("title", "include", "exclude", "primary_outcome", "measure", "rob_tool") if not P[k]] + [k for k, v in P["question"].items() if not v] + [f"第{i + 1}条检索式" for i, q in enumerate(P["queries"]) if not q["q"] or q["db"] not in DB and q["db"] not in ml.MANUAL] + [x["db"] + "没写为什么不查" for x in P["not_searched"] if not x["why"]]; assert not bad, "方案缺：" + "、".join(bad); dump(dict(sha256=H, at=now()), J("lock.json")); print("已锁定", H[:16]); g = sorted({ml.NAME.get(q.get("lang") or (ml.MANUAL.get(q["db"]) or [""])[0] or ml.script(q["q"]), "") for q in P["queries"]} - {"", "英文"}); return print("英文以外的检索：" + ("、".join(g) if g else "没有。人群或主题与中文等语种有关时应补（multilang.py sources），否则把语种限制写进局限"))
    if c in ("search", "check", "flow"): assert L, "方案还没有锁定"; assert L["sha256"] == H or os.path.exists(J("amendments.md")), "方案锁定后改过，却没有 amendments.md"
    if c == "search":
        Q = []; A = []
        for i, q in enumerate(P["queries"]):
            f = J(os.path.join("raw", f"q{i + 1}.json")); C = load(f, None)
            if not C or C["q"] != q["q"]:
                try: n, O, how = ask(q, i + 1, V); C = dict(q=q["q"], n=n, O=O, at=now(), how=how); dump(C, f)
                except (OSError, ValueError, KeyError, AssertionError, ET.ParseError) as e: Q.append(dict(db=q["db"], q=q["q"], hits=None, got=0, at=now(), failed=str(e)[-90:])); print(q["db"], "没查成：", str(e)[-90:], flush=True); continue
            n, O = C["n"], C["O"]; Q.append(dict(db=q["db"], q=q["q"], hits=n, got=len(O), at=C["at"], how=C.get("how", "程序"), truncated=n > len(O))); A += [dict(o, src=q["db"], qn=i + 1) for o in O]; print(q["db"], "命中", n, "取回", len(O), "（没取全，须写明取了多少）" if n > len(O) else "", (C.get("how") or "").replace("程序；", "").replace("程序", ""), flush=True)
        for j in range(1, 9):
            C = load(J(os.path.join("raw", f"snow{j}.json")), None)
            if C: Q.append(dict(db=f"追引第{j}轮", q=C["q"], hits=C["n"], got=len(C["O"]), at=C["at"], truncated=False)); A += [dict(o, src="追引", qn=len(P["queries"]) + j) for o in C["O"]]; print(f"追引第{j}轮 命中", C["n"], "合筛选词", len(C["O"]), flush=True)
        O, m = dedupe(A)
        for i, o in enumerate(O): o["id"] = f"R{i + 1:05d}"; o["lang"] = o.get("lang") or ml.script(o["title"]); o["src"] = ";".join(sorted(o["src"])); o["queries"] = ";".join(map(str, sorted(o["qs"]))); [o.__setitem__(k, re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", str(o.get(k) or ""))))) for k in ("title", "alt", "abstract")]
        save(J("records.tsv"), O, ["id", "pmid", "doi", "year", "title", "alt", "lang", "journal", "type", "src", "queries", "url", "abstract"]); g = collections.Counter(ml.NAME.get(o["lang"], "未标语种") for o in O); print("语种：" + "，".join(f"{k} {v}" for k, v in g.most_common())); dump(dict(queries=Q, merged=m, records=len(O), langs=g), J("searches.json")); print("去重后", len(O), "合并", m); z = [q["db"] for q in Q if q.get("failed")]; z and print("没查成的库：" + "、".join(z) + "。稍后重跑 search 会接着查；始终查不成须写进局限"); sys.exit(bool(z))
    if c == "snow":
        F = P.get("snow_filter"); assert F, "方案里先写 snow_filter（正则，题名摘要须符合才进筛选）"; D = {d["id"]: d for d in rows(J("decisions.tsv"))}; M = rows(J("records.tsv")); j = next(k for k in range(1, 9) if not os.path.exists(J(os.path.join("raw", f"snow{k}.json")))); S = sorted({m["pmid"] for m in M if m["pmid"] and "纳入" in (D.get(m["id"], {}).get("final") or D.get(m["id"], {}).get("ta") or "")} | set(P.get("snow_seeds", []))); assert S, "没有种子：先完成一轮筛选"
        E, none = snow(S); I = sorted(E, key=int); O = [o for o in by_pmid(I) if re.search(F, o["title"] + " " + o["abstract"], re.I | re.S)]; dump(dict(q=f"{len(S)} 个种子前后各一层；筛选词 {F}", n=len(I), O=O, at=now(), seeds=S, no_data=none), J(os.path.join("raw", f"snow{j}.json"))); print(f"第{j}轮：{len(S)} 个种子（{len(none)} 个没有引文数据），相连 {len(I)}，合筛选词 {len(O)}。重跑 search 合并"); return
    if c == "screen":
        A, B = ({r["id"]: r for r in rows(J(f"screen_{k}.tsv"))} for k in "甲乙"); I = [r["id"] for r in rows(J("records.tsv"))]; m = [i for i in I if i not in A or i not in B]; assert not m, f"有 {len(m)} 条没有双人筛选，例如 {m[:3]}"; X = [A[i]["decision"] for i in I]; Y = [B[i]["decision"] for i in I]; assert set(X + Y) <= {"纳入", "排除"}, "decision 只能写 纳入 或 排除"; po, k = kappa(X, Y); d = [dict(id=i, 甲=A[i]["decision"], 甲理由=A[i].get("reason", ""), 乙=B[i]["decision"], 乙理由=B[i].get("reason", "")) for i in I if A[i]["decision"] != B[i]["decision"]]; save(J("screen_待裁决.tsv"), d, ["id", "甲", "甲理由", "乙", "乙理由"]); dump(dict(n=len(I), agree=po, kappa=k, conflict=len(d), by=[next(iter(z.values())).get("by", "") for z in (A, B)]), J("screen.json")); print(f"{len(I)} 条，一致 {po:.1%}，Kappa {k:.2f}，待裁决 {len(d)}"); return
    if c == "unseen":
        u = unseen(V); dump(u, J("unseen.json")); print(f"已纳入 {u['found']}，按来源重叠估计至少 {u['est']:.1f}，约漏 {max(0, u['est'] - u['found']):.1f}"); [print("  第%d式 %s：读 %d，命中 %d，新增 %d" % (x["n"], x["db"], x["read"], x["hit"], x["new"])) for x in u["curve"]]; print(f"已知应收 {u['gold']} 篇，检到 {u['gold_found']}（95%区间 {u['gold_ci'][0]:.0%}～{u['gold_ci'][1]:.0%}）") if u["gold"] else print("没有已知答案：找一篇同题综述的纳入清单填进 protocol.gold，并把那篇综述排除在追引种子之外"); u["same"] and print("来源不独立，上面的重叠估计作废：" + "；".join(u["same"]) + " 收录几乎相同"); print("判定：" + u["verdict"]); return
    if c == "extract":
        A, B = ({(r["study"], r.get("outcome", "")): r for r in rows(J(f"extract_{k}.tsv"))} for k in "甲乙"); d = []; n = 0
        for k in sorted(set(A) | set(B)):
            if k not in A or k not in B: d.append(dict(study=k[0], outcome=k[1], field="整行", 甲="有" if k in A else "无", 乙="有" if k in B else "无")); continue
            for f in A[k]:
                if f in ("study", "outcome", "by", "note", "quote"): continue
                n += 1; u, v = (str(z[k].get(f, "")).strip() for z in (A, B)); same = u == v
                try: same = same or abs(float(u) - float(v)) < 1e-9
                except ValueError: pass
                if not same: d.append(dict(study=k[0], outcome=k[1], field=f, 甲=u, 乙=v))
        save(J("extract_待裁决.tsv"), d, ["study", "outcome", "field", "甲", "乙"]); dump(dict(cells=n, conflict=len(d)), J("extract.json")); return print(f"比对 {n} 格，不一致 {len(d)}")
    if c == "rob":
        X = rows(J("rob.tsv")); D = P["rob_domains"]; assert X and D, "缺 rob.tsv 或 protocol.rob_domains"; bad = [f"{r['study']} {d}" for r in X for d in D if r.get(d) not in ("低", "有疑虑", "高") or not r.get(d + "依据")]; print("缺判断或依据：" + "；".join(bad[:8]) if bad else "都有判断和依据"); B = [tx(10, 24, "研究", b=1)] + [tx(330 + 90 * j, 24, d[:7], "middle", 1, 12) for j, d in enumerate(D)]; S = {"低": ("#fff", "+"), "有疑虑": ("#bbb", "?"), "高": ("#444", "−")}
        for i, r in enumerate(X): B += [tx(10, 54 + 26 * i, r["study"][:44])] + [f'<circle cx="{330 + 90 * j}" cy="{50 + 26 * i}" r="10" fill="{S.get(r.get(d), ("#fff", ""))[0]}" stroke="#000"/><text x="{330 + 90 * j}" y="{54.5 + 26 * i}" text-anchor="middle" fill="{"#fff" if r.get(d) == "高" else "#000"}">{S.get(r.get(d), ("", ""))[1]}</text>' for j, d in enumerate(D)]
        io.open(J("偏倚评价.svg"), "w", encoding="utf-8").write(svg(330 + 90 * len(D), 70 + 26 * len(X), B)); sys.exit(bool(bad))
    if c == "pool":
        O = collections.defaultdict(list); [O[r.get("outcome", "")].append(r) for r in rows(J("effects.tsv"))]; assert O, "缺 effects.tsv"; Z = {}
        for o, X in O.items():
            odd = [f"{r['study']}（偏 {lopsided(r):.0%}）" for r in X if lopsided(r) > .15]; odd and print("  区间与点估计不对称，先回原文核对：" + "、".join(odd))
            S = [dict(study=r["study"], y=e, s=s, g=r.get("subgroup", ""), sample=r.get("sample", "")) for r in X for e, s in [effect(r)]]; m = X[0].get("measure", P["measure"]); dup = [k for k, n in collections.Counter(s["sample"] for s in S if s["sample"]).items() if n > 1]; assert not dup, f"{o}：同一人群进了多次 {dup}，先选一份或合成一份"; assert len(S) > 1, f"{o}：只有一项研究，不合并"; y, se = [s["y"] for s in S], [s["s"] for s in S]; p = pool(y, se); [s.update(w=w) for s, w in zip(S, p["w"])]; f = math.exp if m in RATIO else float
            loo = [(S[i]["study"], pool(y[:i] + y[i + 1:], se[:i] + se[i + 1:])["est"]) for i in range(len(S))] if len(S) > 2 else []; G = collections.defaultdict(list); [G[s["g"]].append(s) for s in S if s["g"]]; odds = odd; sub = {g: pool([s["y"] for s in v], [s["s"] for s in v]) for g, v in G.items() if len(v) > 1}; qb = None
            if len(sub) > 1: e = np.array([v["est"] for v in sub.values()]); w = np.array([v["se"] ** -2 for v in sub.values()]); q = float((w * (e - (w * e).sum() / w.sum()) ** 2).sum()); qb = dict(Q=q, p=float(stats.chi2.sf(q, len(e) - 1)))
            eg = egger(y, se) if len(S) >= 10 else None; Z[o] = dict(measure=m, **p, loo=loo, lopsided=odds, subgroups=sub, between=qb, egger=dict(b=eg[0], se=eg[1], p=float(eg[2])) if eg else "少于 10 项，不做小样本偏倚检验", studies=S); nm = re.sub(r"[^\w一-龥]", "_", o) or "主要结局"; io.open(J("森林图_" + nm + ".svg"), "w", encoding="utf-8").write(forest(S, p, m))
            print(f"{o or '主要结局'}：{len(S)} 项，{m} {f(p['est']):.2f}（{f(p['hk_lo']):.2f}，{f(p['hk_hi']):.2f}），预测区间（{f(p['pi_lo']):.2f}，{f(p['pi_hi']):.2f}），I²={p['I2']:.0f}%"); loo and print(f"  逐一剔除 {f(min(v for _, v in loo)):.2f}～{f(max(v for _, v in loo)):.2f}"); print(f"  小样本偏倚 P={eg[2]:.2g}" if eg else "  少于 10 项，不做小样本偏倚检验"); qb and print(f"  亚组间差异 P={qb['p']:.2g}")
        dump(Z, J("pool.json")); return
    if c == "grade":
        X = load(J("grade_in.json"), None); assert X, "缺 grade_in.json：[{outcome, start:高|低, down:{偏倚风险:[级数,理由],不一致:…,间接性:…,不精确:…,发表偏倚:…}, up:{…}}]"; N = ["极低", "低", "中", "高"]; O = []
        for x in X: bad = [k for k in ("偏倚风险", "不一致", "间接性", "不精确", "发表偏倚") if k not in x["down"] or not x["down"][k][1]] + [k for k, v in x.get("up", {}).items() if not v[1]]; assert not bad, f"{x['outcome']} 没写理由：{bad}"; assert not x.get("up") or not sum(v[0] for v in x["down"].values()), "已有降级时不再升级"; s = dict(高=3, 低=1)[x["start"]] - sum(v[0] for v in x["down"].values()) + sum(v[0] for v in x.get("up", {}).values()); O.append(dict(x, level=N[max(0, min(3, s))])); print(x["outcome"], O[-1]["level"])
        dump(O, J("grade.json")); return
    if c == "flow":
        k, s = counts(R, V); bad = []; tot = sum(k["db"].values()); k["screened"] + k["duplicates"] != tot and bad.append(f"检索 {tot} ≠ 重复 {k['duplicates']} + 筛选 {k['screened']}"); inc = rows(J("included.tsv")); len(inc) != k["included"] and bad.append(f"决定表纳入 {k['included']}，特征表 {len(inc)}"); "没写原因" in k["fulltext_excluded"] and bad.append("有全文排除没写原因"); dump(dict(k, issues=bad), J("flow.json")); io.open(J("筛选流程.svg"), "w", encoding="utf-8").write(flowsvg(k)); print(json.dumps(k, ensure_ascii=False)); print("对不上：" + "；".join(bad) if bad else "人数对得上"); sys.exit(bool(bad))
    if c == "check":
        O = []
        for n, t, r in ITEMS: ok = None if r == "人工" else bool(re.search(r[2:], P["title"], re.I)) if r[0] == "m" else bool(P.get(r[2:])) if r[0] == "p" else os.path.exists(J(r[2:])); O.append(dict(n=n, item=t, state="人工核对" if ok is None else "有" if ok else "缺")); print(n, t, O[-1]["state"])
        z = [q["db"] for q in load(J("searches.json"), {}).get("queries", []) if q.get("failed") and q["db"] not in P["limits"]]; z and print("没查成又没写进局限：" + "、".join(z))
        dump(O, J("prisma.json")); K = counts(R, V)[0] if os.path.exists(J("decisions.tsv")) and os.path.exists(J("searches.json")) else None; u = load(J("unseen.json"), {}); np_ = max([len(v["studies"]) for v in (load(J("pool.json"), {}) or {}).values()] + [0]); H = [f"合并用了 {np_} 项，流程图只纳入 {K['included'] if K else 0} 项，多出的数据来自摘要或别人的提取"] * bool(K and np_ > K["included"]) + [f"没取到全文 {K['not_retrieved']}/{K['sought']}"] * bool(K and K["not_retrieved"] > .1 * max(1, K["sought"])) + [f"已知答案只检到 {u.get('gold_found')}/{u.get('gold')}"] * bool(u.get("gold") and u["gold_found"] < .9 * u["gold"]) + [f"停止判定：{u.get('verdict')}"] * (not str(u.get("verdict", "")).startswith("可以停")); print("表格有这一项不等于做得好，以下须写进局限：" + "；".join(H) if H else "没有质量提示"); m = ["没查成的库"] * bool(z) + [o["n"] for o in O if o["state"] == "缺"]; print("缺", m or "无"); sys.exit(bool(m))
    sys.exit(__doc__)
if __name__ == "__main__":
    try: main()
    except AssertionError as e: sys.exit("拒绝：" + str(e))

#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
从引文出发找文献：读参考文献 → 按“刊名、年、卷、页”定位 → 下载官方引文文件 → 再从查到的文章往下追。中文老文章没有 DOI、PMID 也能找。
  python follow.py refs    <PMID|PMC号|DOI|期刊官网文章页|文本或 RIS 文件> [输出.tsv]     列出参考文献
  python follow.py locate  <refs.tsv|文本文件> <输出目录> [--topic 中文正则]                      逐条定位并下载引文文件
  python follow.py grow    <输出目录> <种子…> [--topic 正则] [--depth 2] [--max 60] [--cited]  滚雪球；种子可写 site:(近视眼 OR 近视障碍)；--cited 同时查谁引用了它
  python follow.py journal <刊名> <ISSN> [别名|别名…]                                  试出这本刊的 DOI 编号规则，能用才登记
定位办法：中文刊的 DOI 多按“刊号.年.期.篇序”编号，登记机构对每个 DOI 返回题名、第一作者、卷、期、首页；按页码二分查找，再用作者或题名核对。
只存服务器原样返回的内容；卷页对上而作者、题名对不上的写“待核对”，不下载；人看过候选后把 DOI 填进 refs.tsv 的 doi 列重跑。说明见 references/多语种文献.md
"""
import collections, csv, datetime, html, io, json, os, re, sys, threading, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import multilang as M; from common import load, dump
A = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets"); JF = os.path.join(A, "cn_doi.json"); SURN = load(os.path.join(A, "surnames.json"), {})
CACHE = {}; RAW = {}; LOCK = threading.Lock(); CSL = {"Accept": "application/vnd.citationstyles.csl+json"}; T0 = re.compile(r"\d+")
num = lambda s: (T0.search(str(s or "")) or [""])[0].lstrip("0")
def jkey(s): return re.sub(r"\b(the|of|and|s)\b", "", re.sub(r"[^\w\u3400-\u9fff]+", " ", str(s).lower())).replace(" ", "")
def journal(name, L=None):
    k = jkey(name); k0 = re.sub(r"(医学|自然科学|社会科学)版$", "", k); return next((j for j in (load(JF, []) if L is None else L) for a in [j["name"], *j.get("alias", [])] if jkey(a) in (k, k0)), None) if k else None
# ---------- 登记机构：一个 DOI → 题录 ----------
TOPIC = [None]; SITE = threading.Lock(); LASTK = [0]; GATE = threading.Semaphore(12)
def csl(d):
    """登记机构约四分之一的请求会卡住（与快慢无关），短等、多试几次；4 开头的状态码是真的没有。"""
    q = urllib.request.Request("https://doi.org/" + urllib.parse.quote(d, safe="/():"), headers={**M.UA, **CSL})
    for t in (2, 2, 2, 3, 4):
        try:
            with GATE, urllib.request.urlopen(q, timeout=t, context=M.CTX) as r: return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429, 451): raise M.Refused(f"doi.org 拒绝访问（HTTP {e.code}）")
            if e.code < 500: raise OSError(f"HTTP {e.code}")
        except (OSError, ValueError): pass
    raise OSError("没回应")
def meta(d):
    """返回题录；没有登记是 None。原始内容留在 RAW，存盘时原样写。没回应的单独标 {"slow":1}，不当成不存在。"""
    if d in CACHE: return CACHE[d]
    try:
        b = csl(d)
        j = json.loads(b); t = j.get("title"); t = t[0] if isinstance(t, list) else t; a = (j.get("author") or [{}])[0]; c = j.get("container-title"); r = dict(doi=d, title=M.strip(t), author=(a.get("family", "") + " " + a.get("given", "")).strip() or a.get("literal", ""), journal=(c[0] if isinstance(c, list) else c) or "", vol=num(j.get("volume")), issue=num(j.get("issue")), page=num(j.get("page")), year=str((((j.get("issued") or {}).get("date-parts") or [[""]])[0] or [""])[0]), abstract=M.strip(j.get("abstract")), n=len(j.get("author") or [])); RAW[d] = b
    except M.Refused: raise
    except OSError as e: r = None if re.search(r"HTTP 4\d\d", str(e)) else {"slow": 1}
    except ValueError: r = None
    with LOCK: CACHE[d] = r
    return r
good = lambda m: bool(m and not m.get("slow") and m["page"])
PATS = ["10.3969/j.issn.{s}.{y}.{i:02d}.{n:03d}", "10.3760/cma.j.issn.{s}.{y}.{i:02d}.{n:03d}", "10.3321/j.issn:{s}.{y}.{i:02d}.{n:03d}", "10.3969/j.issn.{s}.{y}.{i:02d}.{n:02d}"]
def make(p, s, y, i, n, v=""): return p.format(s=s, y=y, i=i, n=n, v=v or 0)
PROBE = (8, 3, 14, 1, 20)
def probe(p, s, y, i, v):
    for n in PROBE:
        m = meta(make(p, s, y, i, n, v))
        if good(m): return n, int(m["page"])
def many(D):
    with ThreadPoolExecutor(8) as ex: return list(ex.map(meta, D))
def hunt(p, s, y, i, v, page, at, step=8):
    """在一期里找首页等于 page 的文章。先隔 8 篇撒一排点，夹住页码后只查那一段；个别篇序与页码不同向也不怕，凡夹得住的段都查。"""
    g = lambda N: {n: int(m["page"]) for n, m in zip(N, many([make(p, s, y, i, n, v) for n in N])) if good(m)}; G = dict([at]); a = 1
    while a < 400:
        N = list(range(a, a + 8 * step, step)); x = g(N); G.update(x); a = N[-1] + step
        if not x or max(x) < N[4] or max(G.values()) > page: break          # 到了期末，或已越过这一页
    K = sorted(G); C = [(k, l) for k, l in zip(K, K[1:]) if min(G[k], G[l]) <= page <= max(G[k], G[l])] + ([(K[-1], K[-1] + step)] if G[K[-1]] <= page else []) + ([(0, K[0])] if G[K[0]] >= page else [])
    N = sorted({n for k, l in C[:6] for n in range(max(1, k - 2), l + 3)}); return [m for m in many([make(p, s, y, i, n, v) for n in N]) if good(m) and int(m["page"]) == page]
def surname(a):
    """作者 → 姓的拼音候选。“罗美玲”“Luo M”“M Luo”“LUO Mei-ling”都能比。"""
    a = re.split(r"[,;，；、]", a or "")[0].strip()
    if not a: return set()
    if M.script(a) == "zh": c = a.replace(" ", ""); return set(SURN.get(c[:2], "").split()) or set(SURN.get(c[:1], "").split())
    return {t.lower() for t in re.findall(r"[A-Za-zü]{2,}", a) if not (t.isupper() and len(t) <= 2 and len(a.split()) > 1)}
def initials(a):
    """名的首字母：英文“Zhang HY”“Hong-yan Zhang”取 HY；中文名要装 pypinyin 才能比，没装返回空。"""
    a = re.split(r"[,;，；、]", a or "")[0].strip(); L3 = [t for t in a.split() if t.isupper() and 1 <= len(t) <= 3]
    if M.script(a) != "zh": return L3[0] if L3 else ""
    try: from pypinyin import lazy_pinyin
    except ImportError: return ""
    a = a.replace(" ", ""); return "".join(x[0] for x in lazy_pinyin(a[2 if a[:2] in SURN else 1:])).upper()
def agree(r, m, loose=False):
    """卷页已经对上，再看作者或题名。返回 (结论, 依据)。"""
    import difflib; a, b = M.norm(r["title"]), M.norm(m["title"]); same = bool(a and b) and M.script(r["title"]) == M.script(m["title"]); q = difflib.SequenceMatcher(None, a, b).ratio() if same else 0
    if same and (q > .6 or min(len(a), len(b)) >= 6 and (a in b or b in a)): return "确认", "题名相符"
    s, t = surname(r["authors"]), surname(m["author"])
    if s and t and s & t and loose and not same:          # 每期从第一页编的刊，同页同姓可能碰巧，再比名的首字母
        x, z = initials(r["authors"]), initials(m["author"]); return ("确认", "刊、年、卷、首页、第一作者姓和名的首字母相符") if x and x == z else ("待核对", "各期都从第一页编，只有姓相符") if not (x and z) else ("待核对", "姓相符，名的首字母不同")
    if s and t: return ("待核对", "作者同姓，题名不同") if s & t and same else ("确认", "刊、年、卷、首页、第一作者姓相符") if s & t else ("待核对", "第一作者不同")
    return "待核对", "没有可比的作者或题名"
def locate(r, J=None):
    """参考文献一条 → (状态, 题录列表, 说明)。"""
    j = journal(r["journal"], J); y, v, p = num(r["year"]), num(r["vol"]), num(r["page"])
    if not j and not p: return "不是期刊文章", [], "没有刊名和页码，多半是书、标准或学位论文，要到出版单位或学校查"
    if not j: return "刊未登记", [], f"“{r['journal'] or '无刊名'}”不在 cn_doi.json，用 journal 命令加"
    if not (y and p): return "信息不全", [], "缺年或首页"
    p = int(p); F = range(1, j.get("freq", 12) + 1); v = v or (str(int(y) - j["v0"]) if j.get("v0") else ""); I = [int(num(r["issue"]))] if num(r["issue"]) else list(F); near = []; hit = 0
    slow = sum(bool(m and m.get("slow")) for m in list(CACHE.values()))
    for P in dict.fromkeys([*j.get("own", []), *j["pat"], *PATS]):          # 同一本刊各年用的写法可能不同
        for s in j["issn"] if isinstance(j["issn"], list) else [j["issn"]]:
            with ThreadPoolExecutor(3) as ex:
                if len(I) > 3 and not any(ex.map(lambda i: probe(P, s, y, i, v), (I[1], I[len(I) // 2], I[-1]))): continue          # 先试三期，都没有就不是这种写法
            with ThreadPoolExecutor(6) as ex: X = {i: x for i, x in zip(I, ex.map(lambda i: probe(P, s, y, i, v), I)) if x}
            if not X: continue
            hit += len(X); K = sorted(X); g = [X[i][1] for i in K]; run = len(K) > 2 and all(a < b for a, b in zip(g, g[1:]))          # 全年连续编页
            if run: e = [i for i in K if X[i][1] <= p]; c = ([e[-1]] if e else []) + [i for i in K if X[i][1] > p][:1]
            else: c = K
            with ThreadPoolExecutor(4) as ex: Z = [m for z in ex.map(lambda i: hunt(P, s, y, i, v, p, X[i]), c) for m in z]
            Z = [m for m in Z if not v or not m["vol"] or m["vol"] == v]; W = [(m, *agree(r, m, loose=not run and len(I) > 1)) for m in Z]; ok = [w for w in W if w[1] == "确认"]
            if len(ok) == 1: return "确认", [ok[0][0]], ok[0][2]
            near += ok or W
    if TOPIC[0] and len(near) and near[0][0]["page"]:          # 同页好几篇：姓相符又合题的只有一篇，才认
        t = [w for w in near if TOPIC[0].search(w[0]["title"]) and surname(r["authors"]) & surname(w[0]["author"])]
        if len({w[0]["doi"] for w in t}) == 1: return "确认", [t[0][0]], "刊、年、卷、首页、第一作者姓相符，同页只有这篇合题"
    slow = sum(bool(m and m.get("slow")) for m in list(CACHE.values())) - slow; tail = f"；登记机构有 {slow} 次没回应，可能漏，过后重跑" if slow else ""
    if near: return "待核对", [w[0] for w in near], "；".join(dict.fromkeys(w[2] for w in near)) + (f"；同页 {len(near)} 篇" if len(near) > 1 else "")
    return ("未找到", [], f"该年 {hit} 期有登记，没有这一页" + tail) if hit else ("未登记", [], f"{j['name']} {y} 年查不到登记的 DOI" + tail)
# ---------- 参考文献 ----------
GB = re.compile(r"^\s*(?:[\[［(（]?\d+[\]］)）]?[.、]?\s*)?(?P<a>[^\[\]]{2,200}?)[.．]\s*(?P<t>[^\[\]]{4,300}?)\s*[\[［]J(?:/OL)?[\]］]\s*[.．,，]?\s*(?P<j>[^,，\d]{2,80}?)\s*[,，.．:：]\s*(?P<y>(?:19|20)\d\d)(?:-\d\d-\d\d)?\s*[,，.．;；]?\s*(?P<v>\d+)?\s*(?:[(（](?P<i>[\w.]+)[)）])?\s*[:：,，]\s*(?P<p>[A-Za-z]?\d+)")
VA = re.compile(r"^\s*(?:[\[(]?\d+[\])]?[.、]?\s*)?(?P<a>[^.]{2,300}?)\.\s*(?P<t>.{8,400}?)[.?!]\s*(?P<j>[^.\d]{2,80}?)\.?\s*(?P<y>(?:19|20)\d\d)[^;:]{0,12};\s*(?P<v>\d+)\s*(?:\((?P<i>[\w.]+)\))?\s*[:：]\s*(?P<p>[A-Za-z]?\d+)")
def line(s):
    s = re.sub(r"\s+", " ", s).strip(); g = GB.search(s) or VA.search(s); d = re.search(r"\b10\.\d{4,}/[^\s\"<>，。；]+", s); k = re.search(r"PMID:?\s*(\d{5,9})", s)
    if g: r = M.rec(title=g["t"], authors=g["a"], journal=g["j"].strip(" .,"), year=g["y"], vol=g["v"], issue=g["i"], page=g["p"])
    else:
        if not (d or k) and len(s) < 15: return None
        r = M.rec(title=s[:300], year=(re.findall(r"\b(?:19|20)\d\d\b", s) or [""])[-1]); r["type"] = "未解析"
    r["doi"] = M.doi_(d[0].rstrip(".,;)")) if d else ""; r["pmid"] = k[1] if k else ""; return r
def page_refs(u):
    """期刊官网文章页 → (本文题录, 参考文献)。中英文对照的两条按年、卷、页并成一条，留中文。"""
    t = M.get(u, gap=2, tries=2); c = lambda n: M.strip((re.search(rf'<meta name="(?:{n})"[^>]*content="([^"]*)"', t, re.I) or ["", ""])[1]); me = M.rec(title=c("dc.title|citation_title"), doi=re.sub("^doi:", "", c("dc.identifier|citation_doi")), year=c("dc.date|citation_publication_date|citation_date"), vol=c("dc.citation.volume|citation_volume"), issue=c("dc.citation.issue|citation_issue"), page=c("dc.citation.spage|citation_firstpage"), journal=c("dc.source|citation_journal_title"), authors=c("dc.creator|citation_authors?"), abstract=c("dc.description|citation_abstract"), lang="zh", url=u); s = t
    for _ in range(2): s = html.unescape(s)
    s = re.sub(r'(?i)<br\s*/?>|</(?:p|li|tr|td|div)>|\\n|"reference(?:_en|_cn)?":"', "\n", s); O = {}
    for l in s.split("\n"):
        l = M.strip(l)
        if not re.search(r"[\[［]J(?:/OL)?[\]］]", l) or len(l) > 900: continue
        r = line(l)
        if not r or r["type"] or M.norm(r["title"]) == M.norm(me["title"]) or r["year"] == me["year"] and num(r["vol"]) == num(me["vol"]) and num(r["page"]) == num(me["page"]) and num(me["page"]): continue
        k = (r["year"], num(r["vol"]), num(r["page"])) if num(r["page"]) else M.norm(r["title"])[:40]; o = O.get(k)
        if not o: O[k] = r
        elif M.script(r["title"]) and not M.script(o["title"]): r["alt"] = o["title"]; r["doi"] = r["doi"] or o["doi"]; O[k] = r
        else: o["doi"] = o["doi"] or r["doi"]; o["alt"] = o["alt"] or (r["title"] if M.script(o["title"]) and not M.script(r["title"]) else "")
    return me, list(O.values())
def pmc(i):
    import xml.etree.ElementTree as ET; x = ET.fromstring(M.get(f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id={i}&rettype=xml", raw=True)); O = []
    for f in x.iter("ref"):
        g = lambda n: M.strip(" ".join(f.find(".//" + n).itertext())) if f.find(".//" + n) is not None else ""; w = {e.get("pub-id-type"): (e.text or "").strip() for e in f.iter("pub-id")}; a = f.find(".//name")
        O.append(M.rec(title=g("article-title") or M.strip(" ".join(f.itertext()))[:300], authors=(a.findtext("surname", "") + " " + a.findtext("given-names", "")).strip() if a is not None else g("string-name"), journal=g("source"), year=g("year"), vol=g("volume"), issue=g("issue"), page=g("fpage"), pmid=w.get("pmid"), doi=w.get("doi")))
    return O
def crossref(d):
    O = []
    for f in M.J("https://api.crossref.org/works/" + M.enc(d))["message"].get("reference") or []:
        r = line(f["unstructured"]) if f.get("unstructured") else None; r = r if r and not r["type"] else M.rec(title=f.get("article-title") or f.get("volume-title") or f.get("unstructured", "")[:300]); r["authors"] = r["authors"] or f.get("author", ""); r["journal"] = f.get("journal-title") or r["journal"]
        for a, b in (("year", "year"), ("vol", "volume"), ("issue", "issue"), ("page", "first-page")): r[a] = r[a] or str(f.get(b, ""))
        r["doi"] = r["doi"] or M.doi_(f.get("DOI")); O.append(r)
    return O
def refs(x):
    """返回 (参考文献, 来源说明)。"""
    if os.path.exists(x):
        s = M.decode(open(x, "rb").read())
        if x.lower().endswith(".tsv"): csv.field_size_limit(10 ** 8); return [{k: v or "" for k, v in r.items()} for r in csv.DictReader(io.StringIO(s), delimiter="\t")], "表格"
        if re.search(r"(?m)^(TY  - |%0 |RT |PMID- |@\w+\{)", s): return M.parse(s)[1], "引文文件"
        return [r for r in map(line, s.splitlines()) if r], "文本"
    if re.match(r"https?://", x): return page_refs(x)[1], "期刊官网"
    if re.match(r"(?i)PMC\d+$", x): return pmc(x[3:]), "PMC 全文"
    d = M.doi_(x)
    if re.fullmatch(r"\d{5,9}", x):
        j = M.J("https://www.ebi.ac.uk/europepmc/webservices/rest/search?format=json&resultType=lite&query=ext_id:" + x + "%20src:med")["resultList"]["result"]; assert j, "PubMed 没有这个编号"
        if j[0].get("pmcid"):
            R = pmc(j[0]["pmcid"][3:])
            if R: return R, "PMC 全文"
        d = j[0].get("doi", ""); assert d, "没有 DOI，也没有 PMC 全文，取不到参考文献"
    b, u = M.site_of(M.rec(doi=d), M.SITES)
    if u: return page_refs(u)[1], "期刊官网"
    return crossref(d), "Crossref"
def citers(r, cap=200):
    """谁引用了它：有 PMID 查 Europe PMC，否则按 DOI 查 OpenAlex。中文老文章多半查不到，返回空不等于没人引。"""
    if r.get("pmid"): return [M.rec(pmid=c["id"] if c.get("source") == "MED" else "", title=c.get("title"), authors=c.get("authorString"), journal=c.get("journalAbbreviation"), year=c.get("pubYear"), vol=c.get("volume"), issue=c.get("issue"), page=c.get("pageInfo")) for c in (M.J(f"https://www.ebi.ac.uk/europepmc/webservices/rest/MED/{r['pmid']}/citations?format=json&pageSize={cap}").get("citationList") or {}).get("citation") or []]
    if not r.get("doi"): return []
    k = M.openalex_key(); h = {"Authorization": "Bearer " + k} if k else None; g = lambda u: M.J("https://api.openalex.org/works" + u, hdr=h)
    try: w = g("/doi:" + urllib.parse.quote(r["doi"], safe="/()") + "?select=id")["id"].rsplit("/", 1)[1]
    except OSError as e:
        if "HTTP 404" in str(e): return []
        raise
    B = lambda x: x.get("biblio") or {}
    return [M.rec(doi=x.get("doi"), pmid=((x.get("ids") or {}).get("pmid") or "").rsplit("/", 1)[-1], title=x.get("title"), year=x.get("publication_year"), lang=x.get("language"), vol=B(x).get("volume"), issue=B(x).get("issue"), page=B(x).get("first_page"), authors=((x.get("authorships") or [{}])[0].get("author") or {}).get("display_name", ""), journal=((x.get("primary_location") or {}).get("source") or {}).get("display_name", "")) for x in g(f"?per-page={cap}&filter=cites:{w}&select=doi,ids,title,publication_year,language,biblio,authorships,primary_location")["results"]]
# ---------- 每条 → 编号 → 引文文件 ----------
def pubmed(R):
    """按刊、年、卷、页批量换 PMID（PubMed 的 citation matcher），只认唯一命中。"""
    Q = [r for r in R if not r["pmid"] and not r["doi"] and r["journal"] and not M.script(r["journal"]) and num(r["page"]) and r["year"]]
    for a in range(0, len(Q), 40):
        q = "\r".join("|".join((re.sub(r"[|\s]+", " ", r["journal"]), r["year"], str(r["vol"]), str(r["page"]).split("-")[0], re.sub(r"[|\s]+", " ", r["authors"].split(";")[0].split(",")[0]), str(i), "")) for i, r in enumerate(Q[a:a + 40], a))
        for l in M.get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/ecitmatch.cgi?db=pubmed&retmode=xml&bdata=" + M.enc(q)).splitlines():
            c = l.strip().split("|")
            if len(c) > 6 and c[-1].isdigit() and c[-2].isdigit(): Q[int(c[-2])]["pmid"] = c[-1]
def nap(r, full=False):
    """国家科技期刊平台按题名找同一篇：题名相符，且年份、首页、刊名里至少两项对上。返回题录或 None。"""
    import difflib; t = r["title"]
    if not M.script(t) or len(M.norm(t)) < 6: return None
    W = [x for x in re.split(r"[^\w\u3400-\u9fff]+", t) if len(x) > 1 and M.script(x)]; W = sorted(W, key=len, reverse=True)[:1] or [t]
    for q in dict.fromkeys([f'题名："{re.sub(chr(34), "", t)}"', f'题名："{W[0]}"', f'题名："{W[0][-10:]}"' if len(W[0]) > 14 else ""]):
        if not q: continue
        for x in M.nap(q, 20)[1]:
            k = difflib.SequenceMatcher(None, M.norm(t), M.norm(x["title"]), autojunk=False).ratio(); e = (x["year"] == str(r["year"])) + (num(x["page"]) == num(r["page"]) != "") + (jkey(x["journal"]) == jkey(r["journal"]) or bool(journal(x["journal"])) and journal(x["journal"]) is not None and journal(r["journal"]) is not None and journal(x["journal"])["name"] == journal(r["journal"])["name"])
            if e >= 2 and k > .75: return x
    return None
def kin(a, b):
    """刊名缩写和全名是不是同一本：缩写里的词多数是全名里某个词的开头。"""
    A, B = ([w for w in re.findall(r"[a-z]+", str(x).lower()) if w not in ("the", "of", "and", "in", "j", "journal", "for")] for x in (a, b)); return bool(A and B) and sum(any(w.startswith(u) or u.startswith(w) for w in B) for u in A) >= max(1, .7 * len(A)) and sum(any(w.startswith(u) or u.startswith(w) for u in A) for w in B) >= .5 * len(B)
def bytitle(r):
    """没有编号、也不是登记过的中文刊：按题名查 Crossref。题名九成相同、年份差一年内，并且卷、首页或刊名对得上才认（别的刊会用同一题名登摘评）。"""
    import difflib; t = M.norm(r["title"])
    if M.script(r["title"]) or len(t) < 25: return ""
    for x in M.J("https://api.crossref.org/works?rows=4&select=DOI,title,issued,volume,page,container-title&query.bibliographic=" + M.enc((r["title"] + " " + r["journal"])[:300]))["message"]["items"]:
        q = difflib.SequenceMatcher(None, t, M.norm((x.get("title") or [""])[0]), autojunk=False).ratio(); y = ((x.get("issued") or {}).get("date-parts") or [[0]])[0][0] or 0; same = num(x.get("volume")) == num(r["vol"]) != "" or num(x.get("page")) == num(r["page"]) != ""
        if q >= .9 and (not r["year"] or abs(int(r["year"]) - y) <= 1) and (same or len(t) >= 50 and q >= .95 and kin(r["journal"], (x.get("container-title") or [""])[0])): return x["DOI"].lower()
    return ""
def fetch(r, D, J=None):
    """定位、下载，再用国家科技期刊平台补全中文文献的作者和止页；登记机构找不到的也去平台找。"""
    x, o, w = None, None, ""
    if M.script(r["title"]) and not (r["pmid"] or r["doi"]):          # 先问平台：一两秒，拿到编号就不用逐页猜
        try: x = nap(r)
        except (OSError, ValueError, KeyError, TypeError): w = "；国家科技期刊平台没回应"
        if x and x["doi"]: o = fetch0(dict(r, doi=x["doi"]), D, J); o = o if o["file"] and o["state"] == "确认" else None; o and o.update(why="国家科技期刊平台给的编号，题名相符")
    o = o or fetch0(r, D, J)
    if not M.script(o["title"]) or o["src"] == "期刊官网": return o
    if not x and not w and M.norm(o["title"]) != M.norm(r["title"]):          # 英文参考文献定位到中文题名以后再问
        try: x = nap(o)
        except (OSError, ValueError, KeyError, TypeError): w = "；国家科技期刊平台没回应"
    if o["file"].startswith("DOI_"): o["src"] = "DOI 登记机构（只有第一作者和首页，入稿前补全）"
    if not x: return dict(o, why=o["why"] + w)
    if o["state"] != "确认":
        o.update(state="确认", why="国家科技期刊平台题名相符，年份、首页、刊名至少两项对上", cand="", src="国家科技期刊平台（只有题录，没有引文文件）"); o["doi"] = o["doi"] or x["doi"]
        if o["doi"] and good(meta(o["doi"])) and o["doi"] in RAW: n = "DOI_" + re.sub(r"[^\w.-]+", "_", o["doi"])[:110] + ".json"; open(os.path.join(D, n), "wb").write(RAW[o["doi"]]); o.update(file=n, src="DOI 登记机构（只有第一作者和首页，全部作者和止页见本表）")
    elif o["file"].startswith("DOI_"): o["src"] = "DOI 登记机构（只有第一作者和首页，全部作者和止页见本表）"
    if x["authors"].count(";") >= o["authors"].count(";") or "等" in o["authors"]: o["authors"] = x["authors"] or o["authors"]
    if num(x["page"]) and num(o["page"]) and num(x["page"]) != num(o["page"]): o["why"] += f"；平台写的是 {x['vol']}({x['issue']}):{x['page']}，与参考文献不同，引用前核对"
    if num(x["page"]) == num(o["page"]) and "-" in x["page"]: o["page"] = x["page"]
    for k in ("alt", "abstract", "issue", "vol", "url"): o[k] = o[k] or x[k]
    return o
def fetch0(r, D, J=None):
    """一条参考文献 → 结果行。先编号，再定位；期刊官网优先，其次登记机构。"""
    o = dict(r, state="", why="", file="", src=""); safe = lambda s: re.sub(r"[^\w.-]+", "_", s)[:110]; put = lambda f, b, s: (open(os.path.join(D, f), "wb").write(b), o.update(file=f, src=s))
    if not (r["pmid"] or r["doi"] or journal(r["journal"], J)):
        try: d = bytitle(r)
        except (OSError, ValueError, KeyError): d = ""
        if d: r = dict(r, doi=d, matched="题名"); o.update(doi=d)
    if r["pmid"] or r["doi"]:
        f, b, s, w = M.cite1(M.rec(**{k: r.get(k, "") for k in ("pmid", "doi", "title", "alt", "url")}), M.SITES)
        if f: put(f, b, s); o.update(state="确认", why={"题名": "Crossref 按题名匹配", True: "PubMed 按刊年卷页匹配"}.get(r.get("matched"), "自带编号")); return o
        if r.get("matched") is True and not r["doi"]:          # PubMed 按卷页配错了篇，编号不能留，改按题名找
            r = dict(r, pmid="", matched=False); o.update(pmid="")
            if not M.script(r["title"]):
                try: d = bytitle(r)
                except (OSError, ValueError, KeyError): d = ""
                if d: return fetch0(dict(r, doi=d, matched="题名"), D, J)
        o["why"] = w
        if not journal(r["journal"], J): o["state"] = "有编号，没取到引文"; return o
    s, L, w = locate(r, J); o.update(state=s, why="；".join(filter(None, [o["why"], w])))
    if s != "确认": L = sorted(L, key=lambda m: not (TOPIC[0] and TOPIC[0].search(m["title"])))[:6]; o["cand"] = " ‖ ".join(f"{m['title']}（{m['author']}，{m['journal']} {m['year']},{m['vol']}({m['issue']}):{m['page']}，{m['doi']}）" for m in L); return o
    m = L[0]; o.update(doi=m["doi"], issue=m["issue"], vol=m["vol"] or o["vol"], journal=m["journal"], abstract=o["abstract"] or m["abstract"], alt=r["title"] if M.norm(r["title"]) != M.norm(m["title"]) else r["alt"], title=m["title"], lang="zh")
    if not M.script(o["authors"]): o["authors"] = m["author"]
    j = next((x for x in M.journals() if x["issn"] and x["issn"].upper() in m["doi"].upper() or x["name"] == m["journal"]), None)
    if j and M.allowed(j["base"]):          # 官网有存档就用官网的，作者和页码更全
        u = f"{j['base']}/CN/Y{m['year']}/V{m['vol']}/I{m['issue']}/{m['page']}"
        try:
          with SITE:          # 官网一次只来一个
            t = M.get(u, gap=2, tries=1); i = re.search(r"articleIds?[\"'= :]+(\d+)", t)
            if i: b = M.get(f"{j['base']}/CN/article/exportCitation.do?articleIds={i[1]}&fileType=BibTex&contentType=md", gap=2, raw=True, tries=1); w = M.same(b.decode("utf-8", "replace"), o); not w and (put(f"{safe(m['doi'])}.bib", b, "期刊官网"), o.update(url=u))
        except OSError: pass
    if not o["file"]: put(f"DOI_{safe(m['doi'])}.json", RAW[m["doi"]], "DOI 登记机构（只有第一作者和首页，入稿前补全）") if m["doi"] in RAW else o.update(why=o["why"] + "；题录来自缓存，重跑可下载")
    return o
COL = ["state", "why", "file", "src", "level", "from", "cited", "pmid", "doi", "title", "alt", "authors", "year", "journal", "vol", "issue", "page", "lang", "url", "cand", "abstract"]
def write(p, L):
    with io.open(p, "w", encoding="utf-8-sig", newline="") as f: w = csv.DictWriter(f, COL, delimiter="\t", extrasaction="ignore"); w.writeheader(); w.writerows({k: re.sub(r"[\t\r\n]+", " ", str(v)) for k, v in o.items()} for o in L)
def keep(D, put=False):
    """登记机构的原文存在输出目录，断了重跑接着用；没回应的不存。"""
    f = os.path.join(D, "登记机构缓存.json")
    if put: dump(dict(meta={k: v for k, v in list(CACHE.items()) if not (v and v.get("slow"))}, raw={k: b.decode("utf-8", "replace") for k, b in list(RAW.items()) if CACHE.get(k)}), f)
    elif os.path.exists(f): x = load(f); CACHE.update(x["meta"]); RAW.update({k: v.encode("utf-8") for k, v in x["raw"].items()})
def run(R, D):
    C = os.path.join(D, "引文文件"); os.makedirs(C, exist_ok=True); keep(D); before = [bool(r["pmid"]) for r in R]
    try: pubmed(R)
    except OSError as e: print("PubMed 匹配没做成：", e)
    for r, b in zip(R, before): r["matched"] = bool(r["pmid"]) and not b
    G = collections.defaultdict(list); [G[f"#{i % 3}" if r["pmid"] or r["doi"] else i].append((i, r)) for i, r in enumerate(R)]          # 有编号的排三队，照顾 PubMed 的限速
    def one(L):
        O = []
        for i, r in L:
            try: O.append((i, fetch(r, C)))
            except (OSError, ValueError, KeyError) as e: O.append((i, dict(r, file="", src="", state="没查成", why=f"{type(e).__name__} {e}"[:120])))
            with SITE:
                if time.time() - LASTK[0] > 8: LASTK[0] = time.time(); keep(D, True)
        return O
    with ThreadPoolExecutor(9) as ex: X = [x for g in ex.map(one, G.values()) for x in g]
    keep(D, True)
    return [o for _, o in sorted(X, key=lambda x: x[0])]
def tell(L):
    c = collections.Counter(o["state"] for o in L); s = collections.Counter(o["src"].split("（")[0] for o in L if o.get("file")); print(f"{len(L)} 条：" + "，".join(f"{k} {v}" for k, v in c.most_common()) + f"；引文文件 {sum(s.values())}：" + "，".join(f"{k} {v}" for k, v in s.items())); n = sum("只有第一作者" in o.get("src", "") for o in L); n and print(f"其中 {n} 份来自登记机构，只有第一作者和首页，入稿前要补全")
def grow(D, S, topic="", depth=2, cap=60, cited=False):
    """滚雪球：读种子的参考文献，合并、按被引次数排，合题的去定位；在期刊官网有文章页的继续读它的参考文献。"""
    rx = re.compile(topic or ".", re.I); TOPIC[0] = rx if topic else None; N = {}; seen = set(); note = []; front = []; key = lambda r: ("p", r["pmid"]) if r.get("pmid") else ("v", r["year"], num(r["vol"]), num(r["page"])) if num(r["page"]) and num(r["vol"]) else ("d", r["doi"]) if r.get("doi") else ("t", M.norm(r["title"])[:40]); C = os.path.join(D, "引文文件"); os.makedirs(C, exist_ok=True)
    for s in S:
        if s.startswith("site:"): n, X = M.q_cnj(s[5:], 10 ** 5); note.append(f"官网检索 {s[5:]}：{len(X)} 篇，读前 {min(cap, len(X))} 篇"); front += [(x["url"], x["title"]) for x in X if x["url"].startswith("http")][:cap]
        else: front.append((s, s))
    for lv in range(1, depth + 1):
        front = [f for f in front if f[0] not in seen][:cap]; seen |= {f[0] for f in front}; H = collections.defaultdict(list); [H[urllib.parse.urlsplit(u).netloc].append((u, t)) for u, t in front]
        def read(L):
            O = []
            for u, t in L:
                try: O.append((u, t, refs(u)[0], ""))
                except (OSError, ValueError, KeyError, AssertionError) as e: O.append((u, t, [], str(e)[:80]))
            return O
        with ThreadPoolExecutor(6) as ex: Z = [z for g in ex.map(read, H.values()) for z in g]
        bad = [z for z in Z if z[3]]; none = sum(not z[2] and not z[3] for z in Z); note.append(f"第 {lv} 层：读 {len(Z)} 篇的参考文献，共 {sum(len(z[2]) for z in Z)} 条" + (f"，没读成 {len(bad)} 篇（{bad[0][3]}）" if bad else "") + (f"，页面没有参考文献 {none} 篇" if none else "")); new = []
        for u, t, R, _ in Z:
            for r in R:
                if not rx.search(r["title"] + " " + r["alt"]): continue
                k = key(r)
                if k in N: N[k]["from"].add(t[:40]); continue
                N[k] = dict(r, level=lv, **{"from": {t[:40]}}); new.append(k)
        if cited:          # 再看谁引用了种子和已确认的文章
            G = [dict(pmid=u if re.fullmatch(r"\d{5,9}", u) else "", doi=M.doi_(u) if u.startswith("10.") or "doi.org/" in u else (re.search(r"/CN/(10\.\d{4,}/[^?#]+)", u) or ["", ""])[1], t=t) for u, t in front]; c0 = err = 0
            for g in [g for g in G if g["pmid"] or g["doi"]]:
                try: X = [x for x in citers(g) if x["title"] and rx.search(x["title"])]
                except (OSError, ValueError, KeyError): err += 1; continue
                for x in X:
                    k = key(x); c0 += 1
                    if k in N: N[k]["from"].add("被引方向：" + g["t"][:32])
                    else: N[k] = dict(x, level=lv, **{"from": {"被引方向：" + g["t"][:32]}}); new.append(k)
            note.append(f"第 {lv} 层：施引文献合题 {c0} 条" + (f"，{err} 篇没查成" if err else ""))
        O = run([dict(N[k]) for k in new], D); front = []
        for k, o in zip(new, O): fr = N[k]["from"]; N[k] = dict(o, **{"from": fr}); b, u = M.site_of(M.rec(doi=o["doi"], url=o["url"]), M.SITES); o["state"] == "确认" and front.append((u or o["pmid"] or o["doi"], o["title"]))
        I = {}
        for k in list(N):          # 参考文献写法不一，定位后编号相同的并成一条
            C2 = [c for c in (N[k].get("pmid") and "p" + N[k]["pmid"], N[k].get("doi") and "d" + N[k]["doi"].lower()) if c]; h = next((I[c] for c in C2 if c in I), None)
            if h is None: I.update({c: k for c in C2})
            else:
                x = N.pop(k); N[h]["from"] |= x["from"]; I.update({c: h for c in C2}); f = x.get("file")
                if f and not N[h].get("file"): N[h].update(file=f, src=x["src"])
                elif f and f not in {o.get("file") for o in N.values()} and os.path.exists(os.path.join(C, f)): os.remove(os.path.join(C, f))          # 同一篇只留一份引文文件，免得导入后重复
        front = [f for f in front if f[0]]; L = sorted((dict(o, cited=len(o["from"]), **{"from": " ‖ ".join(sorted(o["from"]))}) for o in N.values()), key=lambda o: (-o["cited"], o["level"])); write(os.path.join(D, "关联文献.tsv"), L); dump(dict(date=datetime.date.today().isoformat(), seeds=S, topic=topic, depth=depth, cap=cap, note=note, state=dict(collections.Counter(o["state"] for o in L))), os.path.join(D, "追溯记录.json"))
        if not front: break
    return L, note
def add(name, issn, alias=(), years=(2004, 2009, 2014, 2019), save=True):
    """试编号规则：登记机构返回的刊名要对得上，并核对卷号与年份是否同步。"""
    S = [s.strip().upper() for s in issn.split("/")]; H = []; T = [(P, s, y, i, n) for P in PATS for s in S for y in years for i in (2,) for n in (5, 12)]
    with ThreadPoolExecutor(8) as ex: H = [(t, m) for t, m in zip(T, ex.map(lambda t: meta(make(*t)), T)) if good(m)]
    names = collections.Counter(m["journal"] for _, m in H); pat = [P for P in PATS if any(t[0] == P for t, _ in H)]; iss = [s for s in S if any(t[1] == s for t, _ in H)]
    if not H: return None, "这些年份都没有登记的 DOI"
    a = [x for x in dict.fromkeys([*alias, *names]) if jkey(x) != jkey(name)]; v = collections.Counter(int(m["year"]) - int(m["vol"]) for _, m in H if m["vol"].isdigit() and m["year"].isdigit()).most_common(1); j = dict(name=name, alias=a, issn=iss, pat=pat, freq=12, years=sorted({t[2] for t, _ in H})); v and j.update(v0=v[0][0])
    P, s, y = H[-1][0][:3]
    with ThreadPoolExecutor(6) as ex: j["freq"] = max([12] + [k for k, m in zip((18, 24, 30, 36), ex.map(lambda k: any(good(meta(make(P, s, y, k, n))) for n in (5, 12)), (18, 24, 30, 36))) if m])
    if save: L = [i for i in load(JF, []) if i["name"] != name] + [j]; dump(L, JF)
    return j, "登记机构给的刊名：" + "、".join(names)
def main():
    sys.stdout.reconfigure(encoding="utf-8"); a = sys.argv[1:]
    if len(a) < 2: sys.exit(__doc__)
    if a[0] == "journal": j, w = add(a[1], a[2], a[3].split("|") if len(a) > 3 else ()); return print("已登记" if j else "没登记", a[1], j or "", w)
    if a[0] == "refs":
        R, s = refs(a[1]); print(f"{s}：{len(R)} 条，有编号 {sum(bool(r['pmid'] or r['doi']) for r in R)}，没解析 {sum(r.get('type') == '未解析' for r in R)}"); return (write(a[2], R), print("已写", a[2])) if len(a) > 2 else [print(" ", r["authors"][:16], r["title"][:44], "｜", r["journal"][:24], r["year"], r["vol"], r["page"]) for r in R]
    if a[0] == "locate":
        TOPIC[0] = re.compile(a[a.index("--topic") + 1], re.I) if "--topic" in a else None
        R, _ = refs(a[1]); R = [M.rec(**{k: r.get(k, "") for k in M.rec()}) for r in R]; L = run(R, a[2]); write(os.path.join(a[2], "定位结果.tsv"), L); tell(L); return [print("  " + o["state"], o["title"][:36], "｜", o["journal"][:20], o["year"], o["vol"], o["page"], "｜", o["why"][:70], o.get("cand", "")[:160]) for o in L if not o.get("file")]
    if a[0] == "grow":
        o = {k: a[a.index("--" + k) + 1] for k in ("topic", "depth", "max") if "--" + k in a}; S = [x for i, x in enumerate(a[2:], 2) if not x.startswith("--") and a[i - 1] not in ("--topic", "--depth", "--max")]; L, note = grow(a[1], S, o.get("topic", ""), int(o.get("depth", 2)), int(o.get("max", 60)), "--cited" in a); print("\n".join(note)); return tell(L)
    sys.exit(__doc__)
if __name__ == "__main__":
    try: main()
    except AssertionError as e: sys.exit("拒绝：" + str(e))

#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
多语种文献：中文和其他语种的检索、人工导出文件的导入、官方引文文件下载。
  python multilang.py sources                         各来源覆盖什么、能不能程序查、不能查的怎么办
  python multilang.py terms  <英文概念> [概念2 …]      从 Wikidata 取各语种名称和别名，作检索词草稿（须人看过再用）
  python multilang.py find   <检索.json> <输出目录>    按语种逐源检索、去重，写 records.tsv 和 log.json
  python multilang.py site   <期刊官网> [刊名] [DOI前段] [ISSN]   核对网站规则和检索页，能用才登记
  python multilang.py import <导出文件> [输出.tsv]     读知网、万方、维普、SinoMed、LILACS 等人工导出的文件（RIS、EndNote、NBIB、BibTeX、Refworks）
  python multilang.py cite   <records.tsv> <输出目录>  逐篇下载官方引文文件，核对题名后才存；没有官方文件的写明原因
检索.json：{"cap":200,"queries":[{"lang":"zh","db":"OpenAIRE","q":"屈光不正性近视眼 AND 睡眠"},{"lang":"zh","db":"知网","q":"…","file":"导出.txt","n":123,"date":"2026-12-27"}]}
同样的 db 名也能写进 review.py 的 protocol.json。说明见 references/多语种文献.md
"""
import collections, csv, datetime, html, io, json, os, re, ssl, sys, time, unicodedata, urllib.error, urllib.parse, urllib.request, xml.etree.ElementTree as ET
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from common import load, dump
UA = {"User-Agent": "research-board/1.0"}; enc = lambda s: urllib.parse.quote(s, safe=""); LAST = {}
try: import certifi; CTX = ssl.create_default_context(cafile=certifi.where())          # 部分站点的根证书系统里没有；仍然校验证书
except ImportError: CTX = ssl.create_default_context()
class Refused(OSError): "站点拒绝程序访问。不换身份、不绕过，改走人工导出。"
def get(u, hdr=None, gap=.4, raw=False, tries=3, data=None):
    h = urllib.parse.urlsplit(u).netloc; err = ""
    for k in range(tries):
        time.sleep(max(0, LAST.get(h, 0) + gap - time.time())); LAST[h] = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(u, data=data, headers={**UA, **(hdr or {})}), timeout=40, context=CTX) as r:
                if r.status == 202: raise Refused(f"{h} 要求人机验证")
                b = r.read(); return b if raw else b.decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 412, 451): raise Refused(f"{h} 拒绝访问（HTTP {e.code}）")
            if e.code in (400, 404, 405, 406, 410): raise OSError(f"HTTP {e.code}")
            err = f"HTTP {e.code}"; w = e.headers.get("Retry-After", ""); time.sleep(min(int(w), 30) if w.isdigit() else 2 * (k + 1))
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e: err = str(getattr(e, "reason", e))[:80]; time.sleep(2 * (k + 1)) if "CERTIFICATE" not in err else None
        if "CERTIFICATE" in err: break
    raise OSError(f"{h}：{err}")
J = lambda u, **k: json.loads(get(u, **k))
# ---------- 文字 ----------
strip = lambda s: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(s or "")))).strip()
def norm(s):
    """任何文字都能用的题名键：全角半角、大小写、重音、标点统一；汉字、假名、谚文、西里尔、阿拉伯字母保留。"""
    s = unicodedata.normalize("NFKC", strip(s)).casefold().replace("ı", "i"); o = []
    for c in unicodedata.normalize("NFD", s):
        if unicodedata.category(c) == "Mn" and not 0x3099 <= ord(c) <= 0x309A: continue          # 去重音，保留日文浊点
        o.append(c)
    return "".join(c for c in unicodedata.normalize("NFC", "".join(o)) if c.isalnum())
WIDE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]"); weight = lambda k: len(k) + 1.2 * len(WIDE.findall(k)); LONG = 20          # 题名键够长才拿来合并：拉丁字母 21 个，汉字 10 个
doi_ = lambda d: re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", (d or "").strip(), flags=re.I).lower()
def script(s):
    """按文字判断语种，只作来源没标语种时的后备；拉丁字母分不出语种，返回空。"""
    s = s or ""
    if re.search(r"[\u3040-\u30ff]", s): return "ja"
    if re.search(r"[\uac00-\ud7af]", s): return "ko"
    if re.search(r"[\u3400-\u9fff]", s): return "zh"
    if re.search(r"[\u0400-\u04ff]", s): return "ru"
    if re.search(r"[\u067e\u0686\u0698\u06af\u06cc\u06a9]", s): return "fa"
    return "ar" if re.search(r"[\u0600-\u06ff]", s) else ""
L3 = dict(chi="zh", zho="zh", jpn="ja", kor="ko", rus="ru", spa="es", esl="es", por="pt", fre="fr", fra="fr", ger="de", deu="de", tur="tr", per="fa", fas="fa", ara="ar", pol="pl", ita="it", dut="nl", nld="nl", eng="en", ukr="uk", cze="cs", ces="cs", hun="hu", dan="da", swe="sv", nor="no", fin="fi", ind="id", vie="vi", tha="th", heb="he", gre="el", ell="el", rum="ro", ron="ro", hrv="hr", scr="hr", srp="sr", bul="bg", slo="sk", slk="sk", slv="sl", cat="ca", lit="lt", ice="is", may="ms")
NAME = dict(zh="中文", ja="日文", ko="韩文", ru="俄文", es="西班牙文", pt="葡萄牙文", fr="法文", de="德文", tr="土耳其文", fa="波斯文", ar="阿拉伯文", pl="波兰文", it="意大利文", nl="荷兰文", en="英文", uk="乌克兰文", cs="捷克文", hu="匈牙利文", id="印尼文", vi="越南文", th="泰文", he="希伯来文", el="希腊文")
def lang(c, title=""):
    c = str(c or "").strip().lower(); s = script(title)
    for p in re.split(r"[/;, ]+", c): 
        if p in L3: return L3[p]
        if p[:2] in NAME and (len(p) == 2 or p[2] == "-"): return p[:2]
    return {"中文": "zh", "chinese": "zh", "japanese": "ja", "korean": "ko", "russian": "ru", "turkish": "tr", "türkçe": "tr", "spanish": "es", "portuguese": "pt", "english": "en"}.get(c) or s
def rec(**k):
    r = dict(pmid="", doi="", title="", alt="", year="", abstract="", type="", lang="", journal="", authors="", issn="", vol="", issue="", page="", url=""); r.update({a: ("" if b is None else b) for a, b in k.items()}); r["title"] = strip(r["title"]); r["alt"] = " ‖ ".join(dict.fromkeys(strip(x) for x in (r["alt"] if isinstance(r["alt"], (list, tuple)) else [r["alt"]]) if x and norm(x) != norm(r["title"]))); r["doi"] = doi_(r["doi"]); r["year"] = (re.search(r"(1[89]|20)\d\d", str(r["year"])) or [""])[0]; r["abstract"] = strip(r["abstract"]); r["lang"] = lang(r["lang"], r["title"]); return r
# ---------- 可以程序查的来源（官方接口，或站点规则允许） ----------
def q_pubmed(q, cap, lg=""):
    """PubMed 的非英文文献：题名是英译，原文题名在 VernacularTitle。检索词用英文，语种自动加。"""
    c = next((k for k, v in L3.items() if v == lg), ""); t = f"({q}) AND {c}[la]" if c and "[la]" not in q else q; b = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
    r = J(b + f"esearch.fcgi?db=pubmed&retmode=json&retmax={min(cap, 9999)}&term=" + enc(t))["esearchresult"]; O = []; I = r["idlist"]
    for k in range(0, len(I), 200):
        for a in ET.fromstring(get(b + "efetch.fcgi?db=pubmed&retmode=xml&id=" + ",".join(I[k:k + 200]))).iter("PubmedArticle"):
            T = lambda p: "".join(a.find(p).itertext()) if a.find(p) is not None else ""
            O.append(rec(pmid=T(".//PMID"), doi=next((i.text for i in a.findall(".//PubmedData/ArticleIdList/ArticleId") if i.get("IdType") == "doi"), ""), title=T(".//ArticleTitle").strip("[]. "), alt=T(".//VernacularTitle"), year=T(".//JournalIssue/PubDate"), abstract=" ".join("".join(x.itertext()) for x in a.findall(".//Abstract/AbstractText")), lang=";".join(x.text for x in a.findall(".//Language") if x.text != "eng") or "eng", journal=T(".//Journal/Title"), authors="; ".join(f"{x.findtext('LastName') or ''} {x.findtext('Initials') or ''}".strip() for x in a.findall(".//AuthorList/Author")[:6]), issn=T(".//Journal/ISSN"), vol=T(".//JournalIssue/Volume"), issue=T(".//JournalIssue/Issue"), page=T(".//MedlinePgn"), type=";".join(x.text for x in a.findall(".//PublicationType"))))
    return int(r["count"]), O
def q_epmc(q, cap, lg=""):
    """Europe PMC 能搜中文全文里的原词；整个词要加引号，否则按单字拆开。"""
    c = "*"; O = []; n = 0
    while len(O) < cap:
        r = J(f"https://www.ebi.ac.uk/europepmc/webservices/rest/search?format=json&resultType=core&pageSize={min(500, cap)}&cursorMark={enc(c)}&query=" + enc(q)); n = r["hitCount"]; L = r["resultList"]["result"]
        for x in L: j = x.get("journalInfo") or {}; O.append(rec(pmid=x.get("pmid"), doi=x.get("doi"), title=(x.get("title") or "").strip("[]. "), year=x.get("pubYear"), abstract=x.get("abstractText"), type=";".join((x.get("pubTypeList") or {}).get("pubType", [])), lang=x.get("language"), journal=(j.get("journal") or {}).get("title"), authors=x.get("authorString"), issn=(j.get("journal") or {}).get("issn"), vol=j.get("volume"), issue=j.get("issue"), page=x.get("pageInfo")))
        if not L or r.get("nextCursorMark") in (None, c): break
        c = r["nextCursorMark"]
    return n, O[:cap]
def split_or(q):
    """(A OR B OR C) AND (D OR E) → A AND D、A AND E …；拆不开返回空。"""
    G = [re.split(r"\s+OR\s+", g.strip().strip("()").strip()) for g in re.split(r"\s+AND\s+(?![^()]*\))", q)]; import itertools
    return [] if any("(" in t or ")" in t for g in G for t in g) or max(map(len, G)) < 2 else [" AND ".join(t) for t in itertools.product(*G)]
def q_openaire(q, cap, lg=""):
    """词数太多时接口返回 400，自动拆成小检索式再合并；这时总数是合并后的篇数。"""
    try: return openaire1(q, cap)
    except OSError as e:
        S = split_or(q) if "HTTP 400" in str(e) else []
        if not S or len(S) > 60: raise
    T = {}; full = True
    for x in S:
        n, O = openaire1(x, cap); full &= n <= len(O); [T.setdefault((o["doi"], norm(o["title"]), o["year"]), o) for o in O]
    L = list(T.values()); return max(len(L), 0 if full else cap + 1), L[:cap]
def openaire1(q, cap):
    """汇集 PubScholar、DOAJ、CyberLeninka、各国机构库；支持 AND、OR、括号和引号。数据集和软件不要。"""
    O = []; p = 1; n = 0
    while len(O) < cap and p <= 20:
        r = J(f"https://api.openaire.eu/graph/v2/researchProducts?pageSize=100&page={p}&type=publication&search=" + enc(q), gap=1); n = r["header"]["numFound"]; L = r["results"]
        for x in L:
            P = {(i.get("scheme") or "").lower(): i.get("value") for i in (x.get("pids") or [])}; c = x.get("container") or {}; I = [u for i in (x.get("instances") or []) for u in (i.get("urls") or [])]
            for i in (x.get("instances") or []): [P.setdefault((a.get("scheme") or "").lower(), a.get("value")) for a in (i.get("pids") or []) + (i.get("alternateIdentifiers") or [])]
            v = re.search(r"Vol (\w+)(?:, Iss (\w+))?(?:, Pp (\w+))?", " ".join(x.get("sources") or [])); O.append(rec(pmid=P.get("pmid"), doi=P.get("doi"), title=x.get("mainTitle"), alt=x.get("subTitle"), year=x.get("publicationDate"), abstract=" ".join(x.get("descriptions") or []), lang=(x.get("language") or {}).get("code"), journal=c.get("name"), authors="; ".join(a["fullName"] for a in (x.get("authors") or [])[:6]), issn=c.get("issnPrinted") or c.get("issnOnline"), vol=c.get("vol") or (v and v[1]), issue=c.get("iss") or (v and v[2]), page=c.get("sp") or (v and v[3]), url=I[0] if I else "", type="；".join(i["value"] for i in (x.get("collectedFrom") or [])[:3])))
        if len(L) < 100: break
        p += 1
    return n, O[:cap]
def q_doaj(q, cap, lg=""):
    O = []; p = 1; n = 0
    while len(O) < cap and p <= 10:
        r = J(f"https://doaj.org/api/search/articles/{enc(q)}?pageSize=100&page={p}", gap=.6); n = r["total"]; L = r["results"]
        for x in L: b = x["bibjson"]; j = b.get("journal") or {}; O.append(rec(doi=next((i.get("id") for i in b.get("identifier", []) if i.get("type", "").lower() == "doi"), ""), title=b.get("title"), year=b.get("year"), abstract=b.get("abstract"), lang=script(b.get("title")) or ((j.get("language") or [""])[0] if len(j.get("language") or []) == 1 else ""), journal=j.get("title"), authors="; ".join(a.get("name", "") for a in b.get("author", [])[:6]), issn=(j.get("issns") or [""])[0], vol=j.get("volume"), issue=j.get("number"), page=b.get("start_page"), url=next((i.get("url") for i in b.get("link", [])), "")))
        if len(L) < 100: break
        p += 1
    return n, O[:cap]
def q_crossref(q, cap, lg=""):
    r = J(f"https://api.crossref.org/works?rows={min(cap, 200)}&select=DOI,title,original-title,issued,abstract,type,container-title,author,ISSN,volume,issue,page&query.bibliographic=" + enc(q))["message"]          # 按相关度排，总数没有意义
    return r["total-results"], [rec(doi=x["DOI"], title=(x.get("title") or [""])[0], alt=x.get("original-title"), year=((x.get("issued") or {}).get("date-parts") or [[""]])[0][0], abstract=x.get("abstract"), type=x.get("type"), journal=(x.get("container-title") or [""])[0], authors="; ".join(f"{a.get('family', a.get('name', ''))} {a.get('given', '')}".strip() for a in (x.get("author") or [])[:6]), issn=(x.get("ISSN") or [""])[0], vol=x.get("volume"), issue=x.get("issue"), page=x.get("page")) for x in r["items"]]
def openalex_key():
    """密钥可选，由用户自己申请：环境变量 OPENALEX_KEY，或 OPENALEX_KEY_FILE 指向的文件。只在请求头里用，不显示、不写进留档、不打包。"""
    k = os.environ.get("OPENALEX_KEY", ""); f = os.environ.get("OPENALEX_KEY_FILE", "")
    if not k and os.path.isfile(f): k = io.open(f, encoding="utf-8-sig").read().strip()
    return k if re.fullmatch(r"[\w-]{10,80}", k) else ""
def q_openalex(q, cap, lg=""):
    k = openalex_key(); O = []; p = 1; n = 0
    while len(O) < cap and p <= 10:
        r = J(f"https://api.openalex.org/works?per-page=100&page={p}&select=doi,ids,title,publication_year,type,language,primary_location,biblio,authorships&filter=title_and_abstract.search:{enc(q)}" + (f",language:{lg}" if lg else ""), hdr={"Authorization": "Bearer " + k} if k else None); n = r["meta"]["count"]; L = r["results"]
        for x in L: s = (x.get("primary_location") or {}).get("source") or {}; b = x.get("biblio") or {}; O.append(rec(pmid=re.sub(r"\D", "", (x.get("ids") or {}).get("pmid", "")), doi=x.get("doi"), title=x.get("title"), year=x.get("publication_year"), lang=script(x.get("title")) or x.get("language"), type=x.get("type"), journal=s.get("display_name"), issn=s.get("issn_l"), authors="; ".join(a["author"]["display_name"] for a in (x.get("authorships") or [])[:6]), vol=b.get("volume"), issue=b.get("issue"), page=b.get("first_page")))
        if len(L) < 100: break
        p += 1
    return n, O[:cap]
def q_jstage(q, cap, lg=""):
    """日本科学技术振兴机构官方接口。题名日英两种都给。空格即“且”。"""
    O = []; n = 0; A = "{http://www.w3.org/2005/Atom}"; Q = "{http://prismstandard.org/namespaces/basic/2.0/}"
    while len(O) < cap:
        X = ET.fromstring(get(f"https://api.jstage.jst.go.jp/searchapi/do?service=3&count={min(100, cap)}&start={len(O) + 1}&text=" + enc(q), gap=1)); n = int(X.findtext("{http://a9.com/-/spec/opensearch/1.1/}totalResults") or 0); L = X.findall(A + "entry")
        for e in L:
            t = lambda p: e.findtext(p.replace("/", "/" + A).replace("^", A)) or ""; ja, en = t("^article_title/ja"), t("^article_title/en"); O.append(rec(doi=e.findtext(Q + "doi"), title=ja or en, alt=en if ja else "", year=t("^pubyear"), lang="ja" if ja else "en", journal=t("^material_title/ja") or t("^material_title/en"), authors="; ".join(x.text or "" for x in (e.findall(f"{A}author/{A}ja/{A}name") or e.findall(f"{A}author/{A}en/{A}name"))[:6]), issn=e.findtext(Q + "issn") or e.findtext(Q + "eIssn"), vol=e.findtext(Q + "volume"), issue=e.findtext(Q + "number"), page=e.findtext(Q + "startingPage"), url=t("^article_link/ja")))
        if len(L) < min(100, cap) or len(O) >= n: break
    return n, O[:cap]
def q_cinii(q, cap, lg=""):
    """日本国立情报学研究所官方检索，收日本医学中央杂志条目，比 J-STAGE 全。空格即“且”，竖线为“或”。"""
    O = []; n = 0
    while len(O) < cap:
        r = J(f"https://cir.nii.ac.jp/opensearch/articles?format=json&count={min(200, cap)}&start={len(O) + 1}&q=" + enc(q), gap=1.1); n = r.get("opensearch:totalResults", 0); L = r.get("items", [])
        for x in L: O.append(rec(doi=next((i.get("@value") for i in x.get("dc:identifier", []) if i.get("@type") == "cir:DOI"), ""), title=x.get("title"), year=x.get("prism:publicationDate"), lang=script(x.get("title")) or "", abstract=x.get("description"), journal=x.get("prism:publicationName"), authors="; ".join((x.get("dc:creator") or [])[:6]), issn=x.get("prism:issn"), vol=x.get("prism:volume"), issue=x.get("prism:number"), page=x.get("prism:startingPage"), url=(x.get("link") or {}).get("@id")))
        if not L or len(O) >= n: break
    return n, O[:cap]
def q_koreamed(q, cap, lg=""):
    """韩国医学期刊编辑协会。没有开放接口，规则允许访问检索页；检索词用英文，只取前一页（按相关度）。"""
    s = get("https://koreamed.org/SearchBasic.php?RID=0&DT=1&QY=" + enc(q), gap=2); m = re.search(r"([\d,]+)\s+results?", re.sub(r"<[^>]+>", " ", s)); O = []
    for b in s.split('<dl class="resultItem">')[1:]:
        t = re.search(r'RID=(\d+)" class="title">(.*?)</a>', b, re.S); L = [strip(x) for x in re.findall(r'<li class="fcPoint"[^>]*>(.*?)</li>', b, re.S)]
        if not t: continue
        v = re.search(r"((?:19|20)\d\d)[^;]*;(\w*)(?:\((\w+)\))?:(\w+)", " ".join(L)); d = re.search(r"doi\.org/([^'\"]+)", b); O.append(rec(doi=d and d[1], title=t[2], year=v and v[1], journal=L[1] if len(L) > 1 else "", authors=strip((re.search(r'<p class="citation">(.*?)</p>', b, re.S) or ["", ""])[1]).replace(", ", "; "), vol=v and v[2], issue=v and v[3], page=v and v[4], abstract=(re.search(r'<div class="snippet">(.*?)</div>', b, re.S) or ["", ""])[1], url="https://koreamed.org/SearchBasic.php?RID=" + t[1], lang=script(strip(t[2])), type="韩国期刊，正文语种待核"))
    if not O and not re.search(r"no (?:search )?results?|0 results", s, re.I): raise OSError("KoreaMed 页面结构变了，解析不出条目")
    return int(m[1].replace(",", "")) if m else len(O), O[:cap]
def q_dergipark(q, cap, lg=""):
    """土耳其 DergiPark 给用户代理开放的检索接口：两秒一次，最多前 500 条，不批量下载全文，引用时给原文链接。"""
    O = []; p = 1; n = 0; tx = lambda v: "".join(i["text"] for i in v or [])
    while len(O) < min(cap, 500):
        r = J(f"https://dergipark.org.tr/tr/search/api/article?page={p}&q=" + enc(q), gap=2.1); n = r["total"]; L = r["hits"]
        for x in L: O.append(rec(doi=x.get("doi"), title=tx(x.get("title")), year=x.get("year"), lang=((x.get("languages") or [{}])[0]).get("code"), abstract=" … ".join(tx(e) for e in x.get("excerpts") or []), journal=(x.get("journal") or {}).get("title"), authors="; ".join(a["name"] for a in (x.get("authors") or [])[:6]), vol=x.get("volume"), issue=x.get("number"), page=(x.get("pages") or {}).get("first"), type=x.get("type"), url="https://dergipark.org.tr" + (x.get("url") or "")))
        p += 1
        if not L or p > r.get("pages", 1): break
    return n, O[:cap]
def q_trdizin(q, cap, lg=""):
    O = []; p = 1; n = 0
    while len(O) < cap and p <= 10:
        r = J(f"https://search.trdizin.gov.tr/api/defaultSearch/publication/?q={enc(q)}&order=relevance-DESC&page={p}&limit=50", gap=2)["hits"]; n = r["total"]["value"]; L = r["hits"]
        for x in L: x = x["_source"]; A = x.get("abstracts") or []; j = x.get("journal") or {}; i = x.get("issue") or {}; T = [a.get("title") for a in sorted(A, key=lambda a: a.get("language") != x.get("language")) if a.get("title")]; O.append(rec(doi=x.get("doi"), title=(T or [x.get("orderTitle")])[0], alt=T[1:], year=x.get("publicationYear"), lang=x.get("language"), abstract=" ".join(a.get("abstract") or "" for a in A), journal=j.get("name"), authors="; ".join(a.get("inPublicationName") or "" for a in (x.get("authors") or [])[:6]), issn=j.get("issn") or j.get("eissn"), vol=i.get("volume"), issue=i.get("number"), page=x.get("startPage"), type=x.get("publicationType"), url=f"https://search.trdizin.gov.tr/tr/yayin/detay/{x.get('id')}"))
        if len(L) < 50: break
        p += 1
    return n, O[:cap]
def q_hal(q, cap, lg=""):
    r = J(f"https://api.archives-ouvertes.fr/search/?wt=json&rows={min(cap, 1000)}&fl=title_s,subTitle_s,doiId_s,pubmedId_s,language_s,producedDateY_i,abstract_s,journalTitle_s,authFullName_s,journalIssn_s,volume_s,issue_s,page_s,halId_s,docType_s,uri_s&q=" + enc(q))["response"]
    return r["numFound"], [rec(pmid=x.get("pubmedId_s"), doi=x.get("doiId_s"), title=x["title_s"][0], alt=x["title_s"][1:], year=x.get("producedDateY_i"), abstract=" ".join(x.get("abstract_s") or []), lang=(x.get("language_s") or [""])[0], journal=x.get("journalTitle_s"), authors="; ".join((x.get("authFullName_s") or [])[:6]), issn=x.get("journalIssn_s"), vol=x.get("volume_s"), issue=(x.get("issue_s") or [""])[0], page=x.get("page_s"), type=x.get("docType_s"), url=x.get("uri_s")) for x in r["docs"]]
def q_lareferencia(q, cap, lg=""):
    """拉丁美洲与西班牙的机构库，学位论文多。"""
    O = []; p = 1; n = 0; F = "".join(f"&field[]={f}" for f in ("title", "languages", "urls", "publicationDates", "id", "formats", "summary", "authors"))
    while len(O) < cap and p <= 10:
        r = J(f"https://www.lareferencia.info/vufind/api/v1/search?limit=100&page={p}&lookfor={enc(q)}{F}", gap=1); n = r["resultCount"]; L = r.get("records") or []
        for x in L: U = [u["url"] for u in x.get("urls") or []]; O.append(rec(doi=next((u for u in U if "doi.org/" in u), ""), title=x.get("title"), year=(x.get("publicationDates") or [""])[0], lang=(x.get("languages") or [""])[0], abstract=" ".join(x.get("summary") or []), authors="; ".join(list((x.get("authors") or {}).get("primary") or {})[:6]), type=";".join(x.get("formats") or []), url=(U or [""])[0]))
        if len(L) < 100: break
        p += 1
    return n, O[:cap]
CNJ = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "cn_journals.json"); journals = lambda: load(CNJ, [])
def allowed(base, path="/CN/article/advancedSearchResult.do"):
    """看网站规则许不许程序访问；取不到规则（不是 404）按不许算。"""
    import urllib.robotparser as rp
    try: t = get(base + "/robots.txt", tries=2)
    except OSError as e: return "HTTP 404" in str(e)
    p = rp.RobotFileParser(); p.parse(t.splitlines() if re.search(r"(?im)^\s*user-agent", t) else []); return p.can_fetch(UA["User-Agent"], base + path)
def groups(q):
    """(A OR B) AND C → [[A, B], [C]]。只认“同义词用 OR 放一组，组间用 AND”；别的写法报错，不猜。"""
    G = [g.strip() for g in re.split(r"\s+AND\s+(?![^()]*\))", q.strip())]; O = []
    for g in G:
        g = g[1:-1] if g.startswith("(") and g.endswith(")") else g; assert "(" not in g and ")" not in g and " AND " not in g, "期刊官网的检索式只能写成 (词 OR 词) AND (词 OR 词)"; O.append([t.strip().strip('"') for t in re.split(r"\s+OR\s+", g) if t.strip()])
    assert O and all(O), "检索式是空的"; return O
def jsql(T):
    """一组同义词 → 平台的检索语句。平台只认左结合、右边接单个字段；右边放括号组合会被悄悄忽略（实测），所以不发“且”。"""
    F = [f"{t}[{f}]" for t in T for f in ("Title", "Keyword", "Abstract")]; x = f"({F[0]})"
    for f in F[1:]: x = f"({x} OR {f})"
    return f"({x} AND 1[Journal])"
def jparse(t):
    """结果页 → (总数, 记录)。新旧两种版式都认；认不出返回 None，不当成零篇。"""
    u = re.sub(r"\s+", " ", t)
    if "没有找到与条件相符" in u: return 0, []
    n = re.search(r"共(?:找到)?\s*(?:<[^>]+>\s*)*(\d+)(?:\s*<[^>]+>)*\s*条", u); O = []
    B = re.split(r'(?i)(?=<(?:li|tr|div)[^>]*\bid="?art\d+)', u)[1:]
    for b in B:
        a = re.search(r'<a[^>]*href="([^"#]*/CN/(?:10\.\d{4,}/|Y\d{4}/|abstract/|article/)[^"#]*)"[^>]*>(.*?)</a>', b); v = re.search(r"([^<>]{2,40}?)[.\s]*(?:&nbsp;|\s)*((?:19|20)\d\d)\s*,\s*(?:Vol\.?\s*)?(\d+)\s*\(\s*(\w+)\s*\)\s*[:：]\s*(\w+(?:-\w+)?)", re.sub(r"</?strong>", "", b))
        if not a or not strip(a[2]): continue
        au = re.search(r'class="(?:j-author|abs_zuozhe_cn)"[^>]*>(.*?)</', b); ab = re.search(r'class="j-abstract"[^>]*>(.*?)</div>', b) or re.search(r'id="?Abstract\d+"?[^>]*>(.*?)</div>', b); d = re.search(r"/CN/(10\.\d{4,}/[^\"#]+)", a[1])
        O.append(rec(doi=d and d[1], title=a[2], year=v and v[2], abstract=ab and ab[1], lang="zh", journal=strip(v[1]).strip(". ") if v else "", authors=strip(au[1]).replace(",", "; ").replace("，", "; ").replace(";  ", "; ") if au else "", vol=v and v[3], issue=v and v[4].lstrip("0"), page=v and v[5], url=a[1]))
    if B and len(O) < len(B): raise OSError(f"结果页 {len(B)} 条只认出 {len(O)} 条")          # 宁可报错，不悄悄丢
    return (int(n[1]) if n else len(O), O) if n or O else None
def q_cnj(q, cap, lg=""):
    """中文期刊官网站内检索（同一家平台的刊，名单在 assets/cn_journals.json，用 site 命令加）。两秒一次。
    官网只查第一组同义词，其余各组在本机按题名、摘要筛，所以把最窄的概念写在前面。"""
    g = groups(q); z = jsql(g[0]); keep = lambda o: all(any(norm(t) in norm(o["title"] + o["abstract"]) for t in T) for T in g[1:]); L = journals(); assert L, "没有登记期刊官网"
    def one(j):
        if not allowed(j["base"]): return j, None, [], "网站规则不许程序访问"
        O = []; p = 1; n = 0
        while p <= 40:
            try: x = jparse(get(j["base"] + "/CN/article/advancedSearchResult.do", gap=2, tries=2, data=urllib.parse.urlencode(dict(searchSQL=z if p == 1 else f"({z} AND {p}[Pager])")).encode()))
            except OSError as e: return j, n, O, str(e)
            if x is None: return j, n, O, "结果页认不出"
            n = x[0]; new = [o for o in x[1] if o["url"] not in {i["url"] for i in O}]; O += [dict(o, issn=j.get("issn", ""), journal=o["journal"] or j["name"]) for o in new]
            if not new or len(O) >= n: break
            p += 1
        return j, n, O, ""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(6) as ex: X = list(ex.map(one, L))
    bad = [f"{j['name']}：{w}" for j, _, _, w in X if w]; q_cnj.note = "查了 " + "、".join(f"{j['name']} {n}" for j, n, _, w in X if not w) + ("；没查成 " + "；".join(bad) if bad else "")
    if len(bad) == len(X): raise OSError("期刊官网都没查成：" + "；".join(bad))
    full = all(len(O) >= (n or 0) for _, n, O, w in X if not w); A = [o for _, _, O, _ in X for o in O]; K = [o for o in A if keep(o)]
    if len(g) > 1: q_cnj.note += f"；读了 {len(A)} 篇（无摘要 {sum(not o['abstract'] for o in A)}），在本机按其余条件筛出 {len(K)}"
    return (sum(n or 0 for _, n, _, _ in X) if len(g) == 1 else len(K) + (not full)), K[:cap]
NAP = "https://opaj.napstic.cn"
def nap(q, size=100, page=1):
    """国家科技期刊平台（中国科学技术信息研究所，公开，网站规则许可）的一页结果 → (总数, 记录)。"""
    x = J(f"{NAP}/search/literature?size={size}&pageNo={page}&q=" + enc(q), gap=1)["result"]["searchResult"]; O = []
    for l in x["list"]:
        t, p = l.get("title") or {}, l.get("publication") or {}; n = p.get("name") or {}; a = l.get("abstract") or {}
        O.append(rec(doi=(l.get("url") or {}).get("doi"), title=t.get("zh") or t.get("raw"), alt=t.get("en"), year=p.get("year"), abstract=(a.get("raw") or a.get("zh") or "") + " " + (a.get("en") or ""), lang=l.get("language") or "zh", journal=n.get("zh") or n.get("raw"), authors="; ".join(c["name"] for c in l.get("creators") or [] if c.get("name")), issn=p.get("issn"), vol=p.get("volume"), issue=p.get("issue"), page=re.sub(r"^P\.?|,\d+$", "", str(p.get("page") or "")), url=NAP + "/periodicalArticle/" + l["identifier"]["uniqueId"]))
    return x["total"], O
def q_nap(q, cap, lg=""):
    """平台的“且”和“或”混写会算错（实测）。两条路取省的：两组词两两组合只发“且”；或只读命中最少的一组，其余在本机筛。"""
    F = ("题名", "关键词", "摘要"); one = lambda T: " or ".join(f'{f}："{t}"' for t in T for f in F); A, full, tot = {}, True, 0
    def read(z):
        n = got = 0; p = 1
        while p <= 60:
            n, X = nap(z, 100, p); got += len(X); A.update((x["url"], x) for x in X)
            if not X or got >= n: break
            p += 1
        return n, got >= n
    g = groups(q)
    if len(g) > 1:
        N = sorted((nap(one(T), 1)[0], i) for i, T in enumerate(g)); a, b = g[N[0][1]], g[N[1][1]]; P = [f'{f}："{x}" and {h}："{y}"' for x in a for y in b for f in F for h in F]
        L = P if len(P) < N[0][0] / 100 else [one(a)]
    else: L = [one(g[0])]
    for z in L: tot, ok = read(z); full = full and ok
    K = [o for o in A.values() if all(any(norm(t) in norm(o["title"] + o["alt"] + o["abstract"]) for t in T) for T in g)] if len(g) > 1 else list(A.values())
    q_nap.note = f"发了 {len(L)} 条检索式，读了 {len(A)} 篇，按全部条件筛出 {len(K)}" + ("" if full else "；命中太多没读完") if len(g) > 1 else ""
    return (tot if len(g) == 1 else len(K) + (not full)), K[:cap]
def add_site(base, name="", doi="", issn=""):
    base = base.rstrip("/"); assert allowed(base), "网站规则不许程序访问，不能加"; x = jparse(get(base + "/CN/article/advancedSearchResult.do", data=urllib.parse.urlencode(dict(searchSQL="((研究[Title]) AND 1[Journal])")).encode())); assert x and x[1], "不是这个平台，或结果页认不出"
    o = x[1][0]; j = dict(name=name or o["journal"], base=base, doi=doi or re.sub(r"\d.*$", "", o["doi"].split("/", 1)[1]) and o["doi"].split("/")[0] + "/" + re.sub(r"\d.*$", "", o["doi"].split("/", 1)[1]) or o["doi"].split("/")[0] + "/", issn=issn); L = [i for i in journals() if i["base"] != base] + [j]; dump(L, CNJ); return j, x[0]
AUTO = {"国家科技期刊平台": q_nap, "期刊官网": q_cnj, "PubMed非英文": q_pubmed, "EuropePMC原文": q_epmc, "OpenAIRE": q_openaire, "DOAJ": q_doaj, "Crossref原文": q_crossref, "OpenAlex原文": q_openalex, "J-STAGE": q_jstage, "CiNii": q_cinii, "KoreaMed": q_koreamed, "DergiPark": q_dergipark, "TRDizin": q_trdizin, "HAL": q_hal, "LaReferencia": q_lareferencia}
ABOUT = [("国家科技期刊平台", "约四百种以上中文刊，含 2000 年前后；缺中华系、中国妇幼保健等", "中文词，支持 AND OR 括号；一秒一页"), ("期刊官网", "已登记的中文期刊，含没有 PMID 的旧文", "中文词，支持 AND OR 括号；每刊两秒一次"), ("PubMed非英文", "各语种，有英文摘要的期刊", "英文词，语种自动加"), ("EuropePMC原文", "同上，并能搜 PMC 里的中文全文", "原文词，整词加引号"), ("OpenAIRE", "PubScholar（中文）、DOAJ、各国机构库、学位论文", "原文词，支持 AND OR 括号引号"), ("DOAJ", "各国开放获取期刊", "原文词"), ("Crossref原文", "登记了原文题名的期刊", "原文词，按相关度，总数无意义"), ("OpenAlex原文", "各语种；每日额度，可选密钥", "原文词"), ("J-STAGE", "日本学会期刊", "日文，空格为且"), ("CiNii", "日本全部学术文献题录", "日文，空格为且"), ("KoreaMed", "韩国医学期刊", "英文词，一页"), ("DergiPark", "土耳其期刊", "土耳其文，两秒一次"), ("TRDizin", "土耳其国家索引", "土耳其文"), ("HAL", "法国机构库与学位论文", "法文"), ("LaReferencia", "拉美与西班牙机构库、学位论文", "西班牙文或葡萄牙文")]
MANUAL = {"知网": ("zh", "https://www.cnki.net", "规则禁止程序抓取", "勾选→导出与分析→EndNote 或 Refworks"), "万方": ("zh", "https://www.wanfangdata.com.cn", "没有免费接口", "勾选→批量引用→EndNote 或 NoteExpress"), "维普": ("zh", "https://qikan.cqvip.com", "拒绝程序访问", "勾选→导出题录→EndNote"), "SinoMed": ("zh", "https://www.sinomed.ac.cn", "需登录", "结果输出→NoteExpress 或 EndNote"), "NSTL": ("zh", "https://www.nstl.gov.cn", "页面接口加密", "勾选→导出 RIS"), "华艺": ("zh", "https://www.airitilibrary.com", "规则禁止 AI 抓取", "匯出書目→EndNote"), "医中志": ("ja", "https://search.jamas.or.jp", "付费", "没有权限就登记为没查，用 CiNii 补"), "KCI": ("ko", "https://www.kci.go.kr", "规则禁止程序抓取", "导出 RIS 或 EndNote"), "RISS": ("ko", "https://www.riss.kr", "没有免费接口", "내보내기→EndNote"), "CyberLeninka": ("ru", "https://cyberleninka.ru", "规则禁止程序检索", "逐篇复制引文；部分已在 OpenAIRE"), "eLibrary.ru": ("ru", "https://www.elibrary.ru", "需登录", "导出 RIS 或 BibTeX"), "SciELO": ("es", "https://search.scielo.org", "拒绝程序访问", "Export→RIS；多数已在 DOAJ"), "LILACS": ("es", "https://pesquisa.bvsalud.org/portal/", "拒绝程序访问", "Export→RIS"), "全球医学索引": ("", "https://pesquisa.bvsalud.org/gim/", "拒绝程序访问", "Export→RIS；含西太平洋、东地中海、东南亚、非洲区域索引"), "SID": ("fa", "https://www.sid.ir", "未核实规则", "导出 RIS；PubMed 和 DOAJ 先查")}
# ---------- 去重：同一篇的中英文条目也要并到一起 ----------
def keys(r):
    K = [("p", r["pmid"])] * bool(r["pmid"]) + [("d", r["doi"])] * bool(r["doi"]); y = int(r["year"] or 0)
    K += [("t", k, y) for k in {norm(t) for t in [r["title"], *r["alt"].split(" ‖ ")]} if weight(k) > LONG]
    i = re.sub(r"[^0-9xX]", "", str(r["issn"]))[:8].upper(); g = re.match(r"\D*(\d+)", str(r["page"])); return K + ([("v", i, str(r["vol"]).strip(), str(r["issue"]).strip(), g[1])] if len(i) == 8 and str(r["vol"]).strip() and g else [])          # 刊号、卷、期、首页与语种无关
def place(r): g = re.match(r"\D*(\d+)", str(r["page"])); v = str(r["vol"]).strip(); return (v, g[1]) if v and g else None
def alike(x, o):
    import difflib; return any(a and b and (a in b or b in a or difflib.SequenceMatcher(None, a, b).ratio() > .85) for a in map(norm, [x["title"], *x["alt"].split(" ‖ ")]) for b in map(norm, [o["title"], *o["alt"].split(" ‖ ")]))
def merge(L):
    """编号、题名（年份容差一年）、刊号加卷期加首页，任一相同即并；两边 DOI 或 PMID 不同就不并，只提示。返回 (记录, 合并数, 待核对)。"""
    O = []; ix = {}; ask = []
    for x in L:
        K = keys(x); T = [k for k in K if k[0] != "t"] + [("t", k[1], k[2] + d) for k in K if k[0] == "t" for d in (0, -1, 1)]; h = None
        for k in T:
            if k not in ix: continue
            o = O[ix[k]]; clash = [f for f in ("pmid", "doi") if x[f] and o[f] and x[f] != o[f]]
            if clash and k[0] not in ("p", "d"): ask.append((x["title"][:60], o["title"][:60], "、".join(clash) + " 不同")); continue
            if k[0] == "v":
                if x["year"] and o["year"] and abs(int(x["year"]) - int(o["year"])) > 1: continue
                if script(x["title"]) == script(o["title"]) and not alike(x, o): ask.append((x["title"][:60], o["title"][:60], "刊卷期页相同，题名不同")); continue
            if k[0] == "t" and place(x) and place(o) and place(x) != place(o): ask.append((x["title"][:60], o["title"][:60], "题名相同，卷页不同")); continue
            h = ix[k]; break
        if h is None: h = len(O); O.append(dict(x, src=set(), queries=set()))
        o = O[h]; o["src"].add(x["src"]); o["queries"].add(str(x["query"])); A = [a for a in [o["title"], *o["alt"].split(" ‖ "), x["title"], *x["alt"].split(" ‖ ")] if a]; best = next((a for a in A if script(a)), o["title"])
        o["title"] = best; S = {norm(best)}; o["alt"] = " ‖ ".join(a for a in A if norm(a) not in S and not S.add(norm(a))); o["lang"] = script(best) or o["lang"] or x["lang"]
        for f in x:
            if f not in ("src", "query", "title", "alt", "lang") and not o.get(f) and x[f]: o[f] = x[f]
        for k in keys(o): ix.setdefault(k, h)
    return O, len(L) - len(O), ask
# ---------- 人工导出文件 ----------
def decode(b):
    if b[:2] in (b"\xff\xfe", b"\xfe\xff"): return b.decode("utf-16")
    for c in ("utf-8-sig", "gb18030", "big5", "shift_jis", "euc-kr", "windows-1251", "latin-1"):
        try: s = b.decode(c)
        except UnicodeDecodeError: continue
        if c in ("utf-8-sig", "latin-1") or re.search(r"[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af\u0400-\u04ff]", s): return s
    return b.decode("utf-8", "replace")
RISK = dict(T1="title", TI="title", CT="title", TT="alt", T3="", AU="authors", A1="authors", PY="year", Y1="year", JF="journal", JO="journal", T2="journal", JA="journal", SN="issn", VL="vol", IS="issue", SP="page", DO="doi", AB="abstract", N2="abstract", LA="lang", UR="url", AN="")
ENDN = {"T": "title", "Q": "alt", "A": "authors", "D": "year", "J": "journal", "B": "journal", "@": "issn", "V": "vol", "N": "issue", "P": "page", "R": "doi", "X": "abstract", "G": "lang", "U": "url"}
REFW = dict(T1="title", OT="alt", A1="authors", YR="year", JF="journal", SN="issn", VO="vol", IS="issue", OP="page", DO="doi", AB="abstract", LA="lang", LK="url")
NBIB = dict(PMID="pmid", TI="title", TT="alt", AU="authors", DP="year", JT="journal", IS="issn", VI="vol", IP="issue", PG="page", AB="abstract", LA="lang", LID="doi", AID="doi")
NOTE = {"Title": "title", "Translated Title": "alt", "Author": "authors", "Year": "year", "Journal": "journal", "ISSN": "issn", "ISBN/ISSN": "issn", "Volume": "vol", "Issue": "issue", "Pages": "page", "DOI": "doi", "Abstract": "abstract", "Language": "lang", "URL": "url", "Link": "url"}
def tagged(s, pat, M, end=None):
    O = []; cur = collections.defaultdict(list); f = None
    def push():
        if cur.get("title"): O.append({k: ("; ".join(v) if k == "authors" else (v if k == "alt" else (next((re.sub(r"\s*\[doi\]", "", i) for i in v if "10." in i), "") if k == "doi" else v[0]))) for k, v in cur.items()})
        cur.clear()
    for l in s.replace("\r", "").split("\n"):
        m = re.match(pat, l)
        if m:
            t = m[1]
            if t == end: push(); f = None; continue
            if t in ("0", "TY", "RT", "PMID", "Reference Type") : push()
            f = M.get(t); m[2].strip() and f and cur[f].append(m[2].strip())
        elif f and l.strip() and l[:1] in " \t": cur[f][-1:] = [(cur[f][-1] if cur[f] else "") + " " + l.strip()]
        elif not l.strip(): f = None
    push(); return O
def tex(s): return re.sub(r"[{}]", "", unicodedata.normalize("NFC", re.sub(r"\{?\\([`'^\"~=.cvuHk])\s*\{?\\?(\w)\}?\}?", lambda m: m[2] + {"`": "\u0300", "'": "\u0301", "^": "\u0302", '"': "\u0308", "~": "\u0303", "=": "\u0304", ".": "\u0307", "c": "\u0327", "v": "\u030c", "u": "\u0306", "H": "\u030b", "k": "\u0328"}[m[1]], s)))
def bibtex(s):
    O = []
    for e in re.split(r"(?m)^\s*@(?=\w+\s*\{)", s)[1:]:
        d = {}
        for m in re.finditer(r"(\w+)\s*=\s*(\{(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*\}|\"[^\"]*\"|\w+)", e): d[m[1].lower()] = tex(m[2].strip('{}" '))
        d.get("title") and O.append(dict(title=d["title"], authors=d.get("author", "").replace(" and ", "; "), year=d.get("year", ""), journal=d.get("journal") or d.get("booktitle", ""), issn=d.get("issn", ""), vol=d.get("volume", ""), issue=d.get("number", ""), page=d.get("pages", ""), doi=d.get("doi", ""), abstract=d.get("abstract", ""), lang=d.get("language", ""), url=d.get("url", "")))
    return O
def parse(s):
    """认出格式并读成记录；认不出就报错，不猜。"""
    if re.search(r"(?m)^TY  ?- ", s): F, O = "RIS", tagged(s, r"^([A-Z][A-Z0-9])  ?- ?(.*)$", RISK, "ER")
    elif re.search(r"(?m)^PMID ?- ", s): F, O = "NBIB", tagged(s, r"^([A-Z]{2,4}) *- (.*)$", NBIB)
    elif re.search(r"(?m)^%0 ", s): F, O = "EndNote", tagged(s, r"^%(.) ?(.*)$", ENDN)
    elif re.search(r"(?m)^RT ", s): F, O = "Refworks", tagged(s, r"^([A-Z][A-Z0-9]) (.*)$", REFW)
    elif re.search(r"(?m)^\{Reference Type\}:", s): F, O = "NoteExpress", tagged(s, r"^\{([^}]+)\}: ?(.*)$", NOTE)
    elif re.search(r"(?m)^\s*@\w+\s*\{", s): F, O = "BibTeX", bibtex(s)
    else: raise AssertionError("认不出这份导出文件的格式；请选 RIS、EndNote、NoteExpress、Refworks、NBIB 或 BibTeX 重新导出")
    return F, [rec(**o) for o in O]
def exports(D, n, db):
    """review/exports/ 里按名字认：第3式_知网_命中123_20261227.txt；分批导出的在末尾加 _1、_2。返回 (文件, 页面命中数, 日期)。"""
    F = sorted(f for f in (os.listdir(D) if os.path.isdir(D) else []) if re.match(rf"第{n}式_{re.escape(db)}(?=[_.])", f)); h = next((int(m[1]) for f in F if (m := re.search(r"命中(\d+)", f))), None); d = next((m[1] for f in F if (m := re.search(r"_(20\d{6})(?=[_.])", f))), ""); return [os.path.join(D, f) for f in F], h, d
def imported(p, declared=None):
    b = open(p, "rb").read(); F, O = parse(decode(b)); assert O, "文件里没有条目"; d = "" if declared in (None, "", len(O)) else f"页面显示 {declared} 条，文件里只有 {len(O)} 条，请核对是否分批导出"; return F, O, d
# ---------- 官方引文文件：下载什么存什么，不自己拼 ----------
SITES = {j["doi"]: j["base"] for j in journals() if j.get("doi")}          # DOI 前段 → 期刊官网
def same(text, r):
    """引文文件里的题名要对得上记录的题名或译名；只有英文题名可比时，改核对 DOI 或 PMID。"""
    T = [norm(x) for x in [r["title"], *r["alt"].split(" ‖ ")] if x]; C = []
    if text.lstrip().startswith("{"): d = json.loads(text); C = [d.get("title", "")] if isinstance(d.get("title"), str) else d.get("title") or []
    elif re.search(r"(?m)^\s*@\w+", text): C = [x["title"] for x in bibtex(text)]
    else: C = re.findall(r"(?m)^(?:TI|T1|TT|T2|CT)  ?- ?(.+)$", text)
    C = [norm(tex(c)) for c in C if c]; import difflib
    if not C: return "返回内容不是引文文件"
    if any(a and b and (a == b or min(len(a), len(b)) >= 8 and (a in b or b in a) or difflib.SequenceMatcher(None, a, b).ratio() > .85) for a in T for b in C): return ""
    low = text.lower(); other = all(bool(script(a)) != bool(script(b)) for a in T for b in C)
    return "" if other and (r["doi"] and r["doi"] in low or r["pmid"] and re.search(rf"\b{r['pmid']}\b", text)) else "题名对不上，可能指向另一篇"
def site_of(r, S):
    if r["doi"]:
        for k, v in S.items():
            if r["doi"].startswith(k): return v, f"{v}/CN/{r['doi']}"
    u = r.get("url", ""); return (urllib.parse.urlunsplit(urllib.parse.urlsplit(u)[:2] + ("", "", "")), u) if u and re.search(r"/CN/|/article/", u) and re.match(r"https?://", u) and not re.search(r"doaj\.org|pubscholar|dergipark|jstage", u) else (None, None)
def cite1(r, S):
    """返回 (文件名, 内容, 来源, 原因)。次序：PubMed，期刊官网，DOI 登记机构，HAL。"""
    why = []; no = set(); H = lambda u: urllib.parse.urlsplit(u).netloc; safe = lambda s: re.sub(r"[^\w.-]+", "_", s)[:110]
    def go(name, u, f, src, hdr=None):
        if H(u) in no: return          # 已经拒绝过，不换格式再试
        try: b = get(u, hdr, raw=True, tries=2)
        except Refused as e: no.add(H(u)); why.append(f"{src}：{e}"); return
        except (OSError, ValueError) as e: why.append(f"{src}：{e}"); return
        w = same(b.decode("utf-8", "replace"), r) if b.strip() else "返回空文件"
        if w: why.append(f"{src}：{w}"); return
        return f, b, src, ""
    if r["pmid"]:
        x = go("", "https://api.ncbi.nlm.nih.gov/lit/ctxp/v1/pubmed/?format=ris&id=" + r["pmid"], f"PMID_{r['pmid']}.ris", "PubMed")
        if x: return x
    base, page = site_of(r, S)
    if page:
        try:
            s = get(page, tries=2); m = re.search(r"articleIds?[\"'= :]+(\d+)|export-citation-form-ids\"\)\.value='(\d+)'", s)
            if "exportCitation.do" in s and m:
                i = m[1] or m[2]; x = go("", f"{base}/CN/article/exportCitation.do?articleIds={i}&fileType=BibTex&contentType=md", f"{safe(r['doi'] or urllib.parse.urlsplit(base).netloc + '_' + i)}.bib", "期刊官网")
                if x: return x
            else: why.append("期刊官网：页面没有引文导出")
        except OSError as e: why.append(f"期刊官网：{e}")
    if r["doi"]:
        D = "https://doi.org/" + urllib.parse.quote(r["doi"], safe="/()"); x = go("", D, f"DOI_{safe(r['doi'])}.ris", "DOI 登记机构", {"Accept": "application/x-research-info-systems"}) or go("", D, f"DOI_{safe(r['doi'])}.json", "DOI 登记机构（CSL-JSON，Zotero 可导入）", {"Accept": "application/vnd.citationstyles.csl+json"})
        if x: return x
    h = re.search(r"/((?:hal|dumas|tel|inserm|halshs|pasteur|cea|hceres|medihal)-\d+)", r.get("url", ""))
    if h:
        x = go("", "https://api.archives-ouvertes.fr/search/?wt=bibtex&q=halId_s:" + h[1], f"HAL_{h[1]}.bib", "HAL")
        if x: return x
    return "", b"", "", "；".join(why) or "没有 PMID、DOI，也不在已知期刊官网；请在来源页面人工导出后用 import"
# ---------- 术语 ----------
def terms(c, L=("zh", "zh-hant", "ja", "ko", "ru", "es", "pt", "fr", "de", "tr", "fa", "ar", "it", "pl")):
    r = J("https://www.wikidata.org/w/api.php?action=wbsearchentities&language=en&format=json&limit=5&search=" + enc(c))["search"]
    if not r: return None
    e = J("https://www.wikidata.org/w/api.php?action=wbgetentities&format=json&props=labels|aliases|descriptions|claims&ids=" + "|".join(x["id"] for x in r))["entities"]; best = next((e[x["id"]] for x in r if {"P486", "P494", "P2892"} & set(e[x["id"]].get("claims", {}))), e[r[0]["id"]])          # 优先取有医学主题词或疾病编码的条目
    return dict(id=best["id"], en=best["labels"].get("en", {}).get("value", c), about=best.get("descriptions", {}).get("en", {}).get("value", ""), terms={l: list(dict.fromkeys([best["labels"][l]["value"]] * (l in best["labels"]) + [a["value"] for a in best.get("aliases", {}).get(l, [])])) for l in L if l in best["labels"] or l in best.get("aliases", {})})
# ---------- 主程序 ----------
COL = ["id", "pmid", "doi", "title", "alt", "year", "lang", "journal", "authors", "issn", "vol", "issue", "page", "type", "src", "queries", "url", "abstract"]
def save(p, O):
    with io.open(p, "w", encoding="utf-8", newline="") as f: w = csv.DictWriter(f, COL, delimiter="\t", extrasaction="ignore"); w.writeheader(); w.writerows(dict(o, id=o.get("id") or f"L{i + 1:05d}", src=";".join(sorted(o["src"])) if isinstance(o.get("src"), set) else o.get("src", ""), queries=";".join(sorted(o["queries"], key=int)) if isinstance(o.get("queries"), set) else "") for i, o in enumerate(O))
def find(P, D):
    os.makedirs(D, exist_ok=True); L = []; G = []
    def one(a):
        i, q = a; d, l = q["db"], q.get("lang", ""); g = dict(n=i + 1, db=d, lang=l, q=q["q"], date=q.get("date") or datetime.date.today().isoformat())
        try:
            if d in AUTO: n, X = AUTO[d](q["q"], q.get("cap") or P.get("cap", 200), l); g.update(total=n, got=len(X), how="程序"); n > len(X) and d not in ("Crossref原文",) and g.update(note=f"共 {n} 条，只取了 {len(X)}"); d in ("期刊官网", "国家科技期刊平台") and g.update(note="；".join(filter(None, [g.get("note"), AUTO[d].note])))
            elif q.get("file"): F, X, w = imported(q["file"] if os.path.isabs(q["file"]) else os.path.join(D, q["file"]), q.get("n")); g.update(total=q.get("n") or len(X), got=len(X), how="人工导出（" + F + "）", note=w)
            elif d in MANUAL: g.update(failed=1, how="待人工导出", note=f"{MANUAL[d][2]}；到 {MANUAL[d][1]} 检索后导出，写进 file"); X = []
            else: raise AssertionError("不认识的来源：" + d)
        except (OSError, ValueError, KeyError, TypeError, ET.ParseError) as e: g.update(failed=1, how="没查成", note=f"{type(e).__name__} {e}"[:160]); X = []
        return g, [dict(x, src=d, query=i + 1) for x in X]
    from concurrent.futures import ThreadPoolExecutor
    B = collections.defaultdict(list); [B[q["db"]].append((i, q)) for i, q in enumerate(P["queries"])]          # 同一来源排队，不同来源同时
    with ThreadPoolExecutor(8) as ex: R = [y for x in ex.map(lambda b: [one(a) for a in b], B.values()) for y in x]
    R.sort(key=lambda x: x[0]["n"]); O, m, ask = merge([x for _, X in R for x in X]); save(os.path.join(D, "records.tsv"), O); dump(dict(queries=[g for g, _ in R], merged=m, records=len(O), ask=ask), os.path.join(D, "log.json")); return [g for g, _ in R], O, m, ask
def main():
    sys.stdout.reconfigure(encoding="utf-8"); a = sys.argv[1:]
    if not a: sys.exit(__doc__)
    if a[0] == "sources":
        print("程序可查："); [print(f"  {n}｜{w}｜{h}") for n, w, h in ABOUT]; print("只能人工导出（不绕过站点限制）："); return [print(f"  {n}｜{NAME.get(l, '多语种')}｜{w}｜{u}｜{h}") for n, (l, u, w, h) in MANUAL.items()]
    assert len(a) > 1, "缺参数"
    if a[0] == "site": j, n = add_site(*a[1:5]); return print("已登记", j["name"], j["base"], "DOI 前段", j["doi"], "；试查题名含“研究”的", n, "篇")
    if a[0] == "terms":
        for c in a[1:]:
            t = terms(c); print(f"## {c}：" + ("没找到" if not t else f"{t['id']} {t['en']}（{t['about']}）")); t and [print(f"  {l}：" + "、".join(v)) for l, v in t["terms"].items()]
        return print("草稿，不能直接用：补上旧称、简称和当地写法，删掉歧义词，再检索")
    if a[0] == "find":
        G, O, m, ask = find(load(a[1]), a[2]); [print(f"{g['n']}. {g['db']}（{NAME.get(g['lang'], g['lang'] or '不限')}）{g['how']}：" + (f"{g['got']}/{g['total']}" if not g.get("failed") else "没有结果") + (f"；{g['note']}" if g.get("note") else "")) for g in G]
        c = collections.Counter(o["lang"] or "未标" for o in O); print(f"去重后 {len(O)} 条，合并 {m} 条；" + "，".join(f"{NAME.get(k, k)} {v}" for k, v in c.most_common())); ask and print("题名相同但编号不同，请核对：", ask[:5]); return
    if a[0] == "import":
        F, O, _ = imported(a[1]); print(F, len(O), "条"); [print("  ", o["year"], o["lang"], o["title"][:60], "｜", o["journal"]) for o in O[:5]]; o = a[2] if len(a) > 2 else os.path.splitext(a[1])[0] + ".tsv"; save(o, O); return print("已写", o)
    if a[0] == "cite":
        csv.field_size_limit(10 ** 8); R = [{k: v or "" for k, v in r.items()} for r in csv.DictReader(io.open(a[1], encoding="utf-8-sig"), delimiter="\t")]; D = a[2]; os.makedirs(D, exist_ok=True); S = {**SITES, **(load(os.path.join(D, "journal_sites.json"), {}))}; LOG = os.path.join(D, "引文下载.json"); T = load(LOG, {})
        for r in R:
            k = r["pmid"] or r["doi"] or norm(r["title"])
            if T.get(k, {}).get("file") and os.path.exists(os.path.join(D, T[k]["file"])): continue
            f, b, src, w = cite1(r, S); f and open(os.path.join(D, f), "wb").write(b); T[k] = dict(file=f, src=src, why=w, title=r["title"], lang=r["lang"], date=datetime.date.today().isoformat()); dump(T, LOG)
        ok = [t for t in T.values() if t["file"]]; print(f"官方引文文件 {len(ok)}/{len(T)}：", dict(collections.Counter(t["src"] for t in ok))); return [print("  没取到：", t["title"][:40], "｜", t["why"][:160]) for t in T.values() if not t["file"]]
    sys.exit(__doc__)
if __name__ == "__main__":
    try: main()
    except AssertionError as e: sys.exit("拒绝：" + str(e))

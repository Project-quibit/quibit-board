#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
引文审判：每条准备写进成稿的引文先按“有罪”立案，拿到证据逐项洗清后才放行。“有罪”说的是这次引用，不是评价作者。
  python trial.py add     <课题目录> <引文.json>   立案。每条 {id, title, year, uses:[{at, claim, numbers}]}；id 写 pmid: 或 doi:
  python trial.py sync    <课题目录> <引文.json>   以这份清单为准重新立案：清单里没有的引用处撤案，内容没变的保留举证。改稿后用它
  python trial.py board   <课题目录>              把白板上全部参考论文立案（用 L 卡的原文作引用内容）
  python trial.py collect <课题目录>              取证：著录、摘要、撤稿与更正记录，存 center/evidence/（可断点续跑，--fresh 重取）
  python trial.py plead   <课题目录> <举证.json>   逐处举证 [{id, at, quote, src, fit, why, by}]；by 写谁举证；quote 须是原文里的一小段，程序会到证据里找
  python trial.py judge   <课题目录>              按规则判决，写 center/引文判决.tsv
  python trial.py gate    <课题目录>              有任何一条没洗清就返回 1，供成稿、打包前调用
指控五项：身份、撤稿、原文支持、数字相符、数字自洽。证不出来算没洗清，不算清白。说明见 references/引文审判与矛盾打假.md
"""
import concurrent.futures as cf, datetime, difflib, html, io, json, math, os, re, sys, time, unicodedata, urllib.parse, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from common import *
UA = {"User-Agent": "research-board/1.0"}; now = lambda: datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"); FN = lambda i: re.sub(r"[^\w.-]", "_", i.lower())
CH = ("身份", "撤稿", "原文支持", "数字相符", "数字自洽"); FIT = {"支持": "洗清", "部分支持": "未洗清", "不支持": "坐实"}
def norm(s): s = unicodedata.normalize("NFKC", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).replace("·", ".").replace("−", "-").replace("–", "-").replace("—", "-").replace("‐", "-").replace("‑", "-").replace("’", "'"); s = re.sub(r"(?<=\d)[ \u2009\u202f,](?=\d{3}(?!\d))", "", s); return re.sub(r"\s+", " ", s).strip().lower()
def get(u, js=True):
    for k in range(3):
        try: b = urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=25).read().decode("utf-8", "replace"); return json.loads(b) if js else b
        except urllib.error.HTTPError as e:
            if e.code == 404: return None
            time.sleep(1.5 * (k + 1))
        except Exception: time.sleep(1.5 * (k + 1))
    raise OSError("取不到 " + u.split("?")[0])
def fetch(i):
    """三处取证：PubMed、Crossref、OpenAlex。哪处没取到就写明，不当作没有问题。"""
    k, v = i.split(":", 1); e = dict(id=i, at=now(), title="", year=0, author="", abstract="", types=[], notices=[], checked=[], missed=[]); pm, doi = (v, "") if k == "pmid" else ("", v)
    if doi:
        try:
            r = get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?db=pubmed&retmode=json&term=" + urllib.parse.quote(f'"{doi}"[doi]'))["esearchresult"]["idlist"]; pm = r[0] if len(r) == 1 else ""
        except Exception: e["missed"].append("PubMed 检索")
    if pm:
        try:
            x = get(f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pubmed&retmode=xml&id={pm}", False); x = x[x.find("<PubmedArticle>"):]; g = lambda p: (re.search(p, x, re.S) or ["", ""])[1]
            if x.startswith("<Pub"):
                T = re.sub(r"<[^>]+>", "", html.unescape(g(r"<ArticleTitle[^>]*>(.*?)</ArticleTitle>"))); e.update(pmid=pm, title=T, year=int(g(r"<PubDate>.*?(\d{4})") or 0), author=g(r"<LastName>(.*?)<"), abstract=" ".join(re.sub(r"<[^>]+>", "", html.unescape(t)) for t in re.findall(r"<AbstractText.*?>(.*?)</AbstractText>", x, re.S)), types=re.findall(r"<PublicationType [^>]*>([^<]*)", x)); doi = doi or g(r'<ArticleId IdType="doi">(.*?)<')
                e["notices"] += [t for t in set(re.findall(r'RefType="(RetractionIn|ExpressionOfConcernIn|ErratumIn|CorrectedandRepublishedIn)"', x))]; e["checked"].append("PubMed")
        except Exception: e["missed"].append("PubMed")
    if doi:
        e["doi"] = doi; q = urllib.parse.quote(doi)
        try:
            m = get("https://api.crossref.org/works/" + q)
            if m:
                m = m["message"]; e["title"] = e["title"] or (m.get("title") or [""])[0]; e["year"] = e["year"] or (m.get("issued", {}).get("date-parts") or [[0]])[0][0] or 0; e["author"] = e["author"] or (m.get("author") or [{}])[0].get("family", ""); e["abstract"] = e["abstract"] or re.sub(r"<[^>]+>", " ", m.get("abstract", "")); e["types"] += [m.get("type", "")]; e["notices"] += ["Crossref " + u["type"] for u in m.get("updated-by") or []]; e["checked"].append("Crossref")
            else:
                m = get("https://api.datacite.org/dois/" + q)
                if m: a = m["data"]["attributes"]; e["title"] = e["title"] or a["titles"][0]["title"]; e["year"] = e["year"] or a.get("publicationYear") or 0; e["author"] = e["author"] or (a["creators"][0].get("familyName") or a["creators"][0]["name"].split(",")[0].split()[-1]); e["abstract"] = e["abstract"] or " ".join(d["description"] for d in a.get("descriptions", []) if d.get("description")); e["types"].append("preprint"); e["checked"].append("DataCite")
        except Exception: e["missed"].append("Crossref")
    try:
        m = get("https://api.openalex.org/works/" + ("doi:" + urllib.parse.quote(doi) if doi else "pmid:" + pm) + "?select=title,publication_year,is_retracted,abstract_inverted_index,type")
        if m:
            e["checked"].append("OpenAlex"); e["notices"] += ["OpenAlex retracted"] if m["is_retracted"] else []; e["title"] = e["title"] or m["title"] or ""; e["year"] = e["year"] or m["publication_year"]; ab = m.get("abstract_inverted_index")
            if ab and not e["abstract"]: w = sorted((p, t) for t, ps in ab.items() for p in ps); e["abstract"] = " ".join(t for _, t in w)
    except Exception: e["missed"].append("OpenAlex")
    return e
NUM = r"(?<![\w.])-?\d+(?:\.\d+)?%?"
def numbers(s): s = norm(s); s = re.sub(r"\bp\s*[<=>]\s*", "", s); return [x for x in re.findall(NUM, s) if not re.fullmatch(r"-?(?:19|20)\d\d", x)]
def has(n, text): v = n.rstrip("%"); return any(abs(abs(float(t.rstrip("%"))) - abs(float(v))) < 1e-9 for t in re.findall(NUM, text) if t.rstrip("%"))
def coherent(s):
    """比值型估计的区间在对数尺度上应大致对称，估计应落在区间内；容许末位舍入。"""
    bad = []
    for m in re.finditer(r"(?:\b(a?or|hr|rr|irr)\b|比值比|风险比)[^\d-]{0,12}(\d+\.?\d*)\s*[,(;，（ ]*(?:95% ?(?:ci|置信区间)?[:： ]*)?(\d+\.?\d*)\s*(?:-|to|至|~|～)\s*(\d+\.?\d*)", norm(s)):
        e, a, b = map(float, m.groups()[1:]); d = .5 * 10 ** -max(len(x.partition(".")[2]) for x in m.groups()[1:])
        if not a <= e <= b: bad.append(f"{e} 不在 {a}-{b} 内"); continue
        if min(e, a, b) > d: lo = math.log((e - d) / (a + d)) - math.log((b + d) / (e - d)); hi = math.log((e + d) / (a - d)) - math.log((b - d) / (e + d)); w = math.log(b / a); bad += [f"{e}（{a}-{b}）在对数尺度上不对称"] if (lo > .15 * w or hi < -.15 * w) else []
    return bad
def judge_one(c, e, root):
    """返回 [(位置, 总判, {指控: (状态, 说明)}, 限制)]"""
    O = []; nt = norm(e.get("title")); r = difflib.SequenceMatcher(None, norm(c.get("title")), nt).ratio() if c.get("title") else 0; ok = r >= .9 or (nt and (norm(c.get("title")).startswith(nt) or nt.startswith(norm(c.get("title")) or "~")))
    a = ("未洗清", "没有取到著录") if not nt else ("未洗清", "立案时没写题名，无从比对") if not c.get("title") else ("坐实", f"编号对应的是另一篇：{e['title'][:80]}") if not ok else ("坐实", f"年份不符，应为 {e['year']}") if c.get("year") and e.get("year") and abs(int(c["year"]) - int(e["year"])) > 1 else ("洗清", "、".join(e["checked"]))
    ret = [n for n in e.get("notices", []) if re.search(r"retract|withdraw", n, re.I)]; con = [n for n in e.get("notices", []) if "concern" in n.lower()]; cor = [n for n in e.get("notices", []) if n not in ret + con]; src = {"PubMed", "Crossref", "OpenAlex", "DataCite"} & set(e.get("checked", []))
    b = ("坐实", "已撤稿：" + "、".join(ret)) if ret else ("未洗清", "有关注声明：" + "、".join(con)) if con else ("洗清", "未见撤稿，查了" + "、".join(sorted(src)) + ("；有更正，须看更正内容" if cor else "")) if src - {"DataCite"} or ("DataCite" in src) else ("未洗清", "撤稿记录没有取到")
    text = norm(e.get("abstract"))
    for u in c["uses"]:
        lim = []; p = u.get("plea"); T = text
        if p and p.get("src") not in (None, "摘要"):
            f = os.path.join(root, p["src"]); T = norm(io.open(f, encoding="utf-8", errors="replace").read()) if os.path.exists(f) else ""
        else: lim.append("只看了摘要")
        if p and p.get("by", "写作会话") == "写作会话": lim.append("举证人就是写作者，还要换人复核")
        if "preprint" in e.get("types", []) or "posted-content" in e.get("types", []): lim.append("预印本，未经同行评议")
        if any("Review" in t for t in e.get("types", [])) and u.get("numbers"): lim.append("综述类文献，确认数字出自它自己的分析，否则改引原始研究")
        if cor: lim.append("有更正")
        if not p: s = ("未洗清", "还没有举证")
        elif p.get("fit") not in FIT: s = ("未洗清", "举证没有写 fit")
        elif len(p["quote"]) > 300 or len(p["quote"]) < 12: s = ("未洗清", "引文片段须在 12 到 300 字符之间")
        elif norm(p["quote"]) not in T: s = ("坐实", "举证的原话在证据里找不到")
        else: s = (FIT[p["fit"]], p.get("why", "") or p["fit"])
        N = numbers(u.get("numbers", "")); miss = [n for n in N if not has(n, T)]; n = ("不适用", "引用处没有数字") if not N else ("洗清", f"{len(N)} 个数字都在原文") if not miss else ("未洗清", "摘要里没有：" + "、".join(miss)) if T == text else ("坐实", "全文里没有：" + "、".join(miss))
        q = coherent(u.get("numbers", "")); z = ("不适用", "") if not N else ("坐实", "；".join(q)) if q else ("洗清", "区间与估计相容")
        X = dict(zip(CH, (a, b, s, n, z))); st = [v[0] for v in X.values()]; O.append((u["at"], "有罪" if "坐实" in st else "清白" if all(v in ("洗清", "不适用") for v in st) else "嫌疑未除", X, lim))
    return O
def main():
    sys.stdout.reconfigure(encoding="utf-8"); a = sys.argv[1:]
    if len(a) < 2: sys.exit(__doc__)
    c, R = a[0], os.path.abspath(a[1]); f = os.path.join(R, "center", "trial.json"); L = load(f, {}); E = os.path.join(R, "center", "evidence")
    if c in ("add", "sync", "board"):
        if c != "board": X = load(a[2])
        else:
            P = load(os.path.join(R, "board", "propositions.json")); Q = {}
            for x in P["chains"]:
                w = x.get("work") or ("pmid:" + x["ref"]); q = Q.setdefault(w, dict(id=w, title=x.get("ref_title", ""), name=x.get("refname", ""), uses=[])); q["uses"].append(dict(at=x["id"] + "L", claim=x["L"]["text"], numbers=x["L"]["original"]))
            X = list(Q.values())
        for x in X:
            assert re.match(r"(pmid:\d+|doi:10\.)", x["id"]) and x.get("uses"), x; o = L.setdefault(x["id"], dict(id=x["id"], uses=[], filed=now())); o.update({k: v for k, v in x.items() if k not in ("uses", "filed") and v}); old = {u["at"]: u for u in o["uses"]}
            for u in x["uses"]: v = old.get(u["at"]); old[u["at"]] = {**(v if v and (v["claim"], v.get("numbers")) == (u["claim"], u.get("numbers")) else {}), **u}   # 引用内容改了，旧举证作废
            now_at = {u["at"] for u in x["uses"]}; o["uses"] = [u for u in old.values() if c != "sync" or u["at"] in now_at]
        if c == "sync": keep = {x["id"] for x in X}; [L.pop(k) for k in list(L) if k not in keep]
        dump(L, f); print("在案", len(L), "篇，引用", sum(len(x["uses"]) for x in L.values()), "处"); return
    assert L, "先立案"
    if c == "collect":
        os.makedirs(E, exist_ok=True); W = [i for i in L if "--fresh" in a or not os.path.exists(os.path.join(E, FN(i) + ".json")) or load(os.path.join(E, FN(i) + ".json"))["missed"]]
        with cf.ThreadPoolExecutor(2) as ex:
            for i, e in zip(W, ex.map(fetch, W)): dump(e, os.path.join(E, FN(i) + ".json")); print(i, e["year"], e["title"][:90], "| 提示", e["notices"], "| 没取到", e["missed"])
        return
    if c == "plead":
        for p in load(a[2]):
            u = [u for u in L[p["id"]]["uses"] if p.get("at") in (None, u["at"])]; assert u, p; [x.update(plea={k: p[k] for k in ("quote", "src", "fit", "why", "by") if k in p}) for x in u]
        dump(L, f); print("已举证", sum("plea" in u for x in L.values() for u in x["uses"]), "/", sum(len(x["uses"]) for x in L.values())); return
    T = []; K = {}
    for i, x in L.items():
        e = load(os.path.join(E, FN(i) + ".json"), {})
        for at, v, X, lim in judge_one(x, e, R):
            K[v] = K.get(v, 0) + 1; T.append([i, at, v, *[f"{X[q][0]}{'：' + X[q][1] if X[q][1] else ''}" for q in CH], "；".join(lim), e.get("title", "")])
            if v != "清白": print(v, i, at, "|", "；".join(f"{q} {X[q][1]}" for q in CH if X[q][0] in ("坐实", "未洗清")))
        x["verdicts"] = {t[1]: t[2] for t in T if t[0] == i}
    write_tsv(os.path.join(R, "center", "引文判决.tsv"), ["编号", "引用处", "判决", *CH, "限制", "题名"], T); dump(L, f); print("判决", K)
    if c == "gate" and set(K) - {"清白"}: sys.exit("拒绝放行：还有引文没有洗清")
if __name__ == "__main__":
    try: main()
    except AssertionError as e: sys.exit("拒绝：" + str(e))

#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
白板驱动总入口。开源软件直接调用，闭源软件只留文件接口。
  python drivers/run.py list                         列出全部驱动、许可、调用方式和本机状态
  python drivers/run.py all <课题目录>               并行跑全部开源驱动，写 literature/drivers/*.json 和 汇总.tsv
  python drivers/run.py <驱动名…> <课题目录>         只跑指定驱动
  python drivers/run.py export <闭源名|all> <课题目录>   写出该软件能打开的文件
  python drivers/run.py import <闭源名> <导出文件> <课题目录>   读回它的结果，转成线索
环境目录默认是用户目录下的“学术板_驱动环境”，可用环境变量 BOARD_TOOLS 指定。
驱动只产出线索，不产出结论：线索进白板前要回到原文核对，见 references/drivers.md。
"""
import collections, concurrent.futures as cf, glob, hashlib, io, json, math, os, re, shutil, statistics, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); import corpus, formats as F
ENV = os.environ.get("BOARD_TOOLS") or os.path.join(os.path.expanduser("~"), "学术板_驱动环境"); T = os.path.join(HERE, "tools"); E = lambda *p: os.path.join(ENV, *p); REPO = lambda *p: E("repo", *p)
first = lambda *a: next((x for x in a if x and os.path.exists(x)), a[-1])
JAVA = first(os.environ.get("BOARD_JAVA"), r"C:\Program Files\Java\jdk-20\bin\java.exe", "java"); RS = first(os.environ.get("BOARD_RSCRIPT"), *sorted(glob.glob(r"C:\Program Files\R\R-*\bin\Rscript.exe"), reverse=True), "Rscript"); PY = first(E("py", "Scripts", "python.exe"), E("py", "bin", "python"), sys.executable); NODE = "node"
P = {}; REF = {}; D = ""; W = ""
def load(root):
    global P, D, W, REF
    P = corpus.load(root); D = os.path.join(root, "literature", "drivers"); W = os.path.join(D, "work"); os.makedirs(W, exist_ok=True); x = os.path.join(root, "literature", "outer.json"); REF = dict(json.load(io.open(x, encoding="utf-8"))["papers"] if os.path.exists(x) else {}); REF.update(P)
w = lambda *p: os.path.join(W, *p)
def sh(a, cwd=None, t=600, env=None):
    r = subprocess.run(a, capture_output=True, cwd=cwd, timeout=t, env=dict(os.environ, PYTHONIOENCODING="utf-8", **(env or {}))); o = r.stdout.decode("utf-8", "replace"); e = r.stderr.decode("utf-8", "replace")
    if r.returncode: raise RuntimeError((e or o)[-600:])
    return o.strip()
def table(f): L = [l.rstrip("\r\n").split("\t") for l in io.open(f, encoding="utf-8-sig")]; return [dict(zip(L[0], r)) for r in L[1:]]
def num(x):
    try: return float(x)
    except (TypeError, ValueError): return 0.0
def clue(kind, text, why, ids=(), score=0, terms=(), doi="", year=None):
    """terms：主题线索的关键词，合并时按它归并；ids、doi：文献线索的编号"""
    return dict(kind=kind, text=re.sub(r"\s+", " ", str(text)).strip()[:300], why=why, ids=[i for i in ids if i], score=round(float(score), 4), terms=[t for t in terms if t], doi=doi or "", year=year)
pap = lambda kind, k, why, score=0, M=None: clue(kind, (M or REF)[k]["title"], f"{(M or REF)[k]['year']}，{why}", [k], score, doi=(M or REF)[k]["doi"], year=(M or REF)[k]["year"])
def topic():
    """课题检索词：literature/topic.txt 里的正则；没有就取题名中最常见的双词"""
    f = os.path.join(os.path.dirname(D), "topic.txt")
    if os.path.exists(f): return re.compile(io.open(f, encoding="utf-8").read().strip(), re.I)
    n = collections.Counter(b for p in P.values() for b in {" ".join(x) for x in zip(*[re.findall(r"[a-z]{4,}", p["title"].lower())[i:] for i in (0, 1)])}); return re.compile("|".join(re.escape(b) for b, _ in n.most_common(1)) or "$^", re.I)
GEN = set("adult adults child children childhood adolescent adolescents adolescence youth school age aged comorbidity comorbidities comorbid prevalence treatment diagnosis psychiatry psychology medicine disease diseases disorder disorders human humans male female with and in of the medication syndrome population study symptoms association risk factors".split())
def generic(t):
    """去掉检索词和人群、疾病等泛称后什么都不剩的，不算主题"""
    return not (set(re.findall(r"[a-z][a-z'\-]+", re.sub(rf"(?:{topic().pattern})\w*", " ", t.lower()))) - GEN)
def prep():
    """公用输入：语料和格式没变就不重写；先写到临时目录再改名，几个进程同时跑也不会读到半个文件"""
    h = hashlib.sha256(); [h.update(open(f, "rb").read()) for f in (os.path.join(os.path.dirname(D), "corpus.json"), os.path.join(HERE, "formats.py"))]; o = os.path.join(os.path.dirname(D), "outer.json"); h.update(str(os.path.getsize(o)).encode() if os.path.exists(o) else b""); stamp = os.path.join(W, "prep.sha256"); N = "wos.txt scopus.csv corpus.ris doi.txt cocite.gexf cocite.cyjs cocite.json coword.json".split()
    if os.path.exists(stamp) and io.open(stamp).read() == h.hexdigest() and all(os.path.exists(os.path.join(W, n)) for n in N): return
    T_ = os.path.join(W, f"_new{os.getpid()}"); os.makedirs(T_); w = lambda n: os.path.join(T_, n); G = F.cocite(P, P); K = F.coword(P); F.wos(P, w("wos.txt"), REF); F.scopus(P, w("scopus.csv"), REF); F.ris(P, w("corpus.ris")); F.dois(P, w("doi.txt")); F.gexf(*G, w("cocite.gexf")); F.cyjs(*G, w("cocite.cyjs")); json.dump(G, io.open(w("cocite.json"), "w", encoding="utf-8"), ensure_ascii=False); json.dump(K, io.open(w("coword.json"), "w", encoding="utf-8"), ensure_ascii=False)
    [os.replace(os.path.join(T_, n), os.path.join(W, n)) for n in N]; os.rmdir(T_); io.open(stamp, "w").write(h.hexdigest())
G_ = lambda n="cocite": json.load(io.open(w(n + ".json"), encoding="utf-8")); FJ = lambda n: json.load(io.open(w(n), encoding="utf-8"))
# ---------------------------------------------------------------- 开源驱动：每个返回（统计, 线索）
def vosviewer():
    """关键词共现图，检索词和泛称先去掉，否则一个大点吸走全部连线：布局和聚类由 VOSviewer Online 自己算，节点颜色可切到平均年份"""
    N, L = G_("coword"); N = {k: v for k, v in N.items() if not generic(k)}; L = [e for e in L if e[0] in N and e[1] in N]; stem = w("vos_coword"); F.vos(N, L, stem); r = w("vos.json"); sh([sys.executable, os.path.join(T, "browser_tools.py"), "vosviewer", REPO("VOSviewer-Online", "dist", "vosviewer-online"), stem + ".json", r, os.path.join(D, "vosviewer.png")], t=120); o = json.load(io.open(r, encoding="utf-8")); assert o["canvas"] and not o["page_errors"], o
    n = collections.Counter(p["year"] for p in P.values()); return dict(nodes=len(N), edges=len(L), page_errors=0), [clue("新近主题", k, f"平均年份 {v['year']}，出现 {v['weight']} 次", score=v["year"], terms=[k]) for k, v in sorted(N.items(), key=lambda q: (-q[1]["year"], -q[1]["weight"])) if not generic(k)][:12]
def bibliometrix():
    o = w("bibliometrix"); os.makedirs(o, exist_ok=True); s = sh([RS, os.path.join(T, "bibliometrix.R"), w("wos.txt"), o, "2010,2018"], env=dict(R_LIBS=E("rlib"))); st = dict(re.findall(r"(?m)^(\w+) (\S+)[ \r]*$", s)); C = []; BY = {p["doi"].lower(): k for k, p in P.items() if p["doi"]}
    for r in table(os.path.join(o, "missing.tsv")):
        if num(r.get("missing_pct")) > 10 and r["tag"] in ("AU", "AB", "C1", "CR", "DE", "DI", "PY", "SO", "TI", "TC"):  # 只看本库确实导出的字段，通讯作者等没有导出，不算缺失
            C.append(clue("题录缺失", r.get("description"), f"缺 {r['missing_pct']}%", score=num(r["missing_pct"])))
    H = table(os.path.join(o, "historiograph.tsv")); C += [clue("库内核心", r["Title"].capitalize(), f"{r['Year']}，库内被引 {r['LCS']}，全部被引 {r['GCS']}", score=num(r["LCS"]), doi=r["DOI"], year=int(num(r["Year"])), ids=[BY.get(r["DOI"].lower())]) for r in H[:12]]; M = table(os.path.join(o, "thematic_map.tsv")); cx = statistics.median(num(r["centrality"]) for r in M); dy = statistics.median(num(r["density"]) for r in M)
    C += [clue("重要而未成熟的主题", "、".join(q), f"中心度 {num(r['centrality']):.2f}，密度 {num(r['density']):.1f}", score=num(r["centrality"]), terms=q) for r in M if num(r["centrality"]) >= cx and num(r["density"]) < dy for q in [[x for x in (re.sub(r"\s+[\d.]+$", "", y.strip()) for y in r["words"].split(" ; ")) if x and not generic(x)][:5]] if q]; return st, C
def scimat():
    B = [(1900, 2009), (2010, 2017), (2018, 2030)]; f = w("scimat_in.tsv"); io.open(f, "w", encoding="utf-8", newline="\n").write("\n".join(f"{i}\t{k}\t{p['cited']}\t{q}" for i, (a, b) in enumerate(B) for k, p in P.items() if p["year"] and a <= p["year"] <= b for q in dict.fromkeys(p["keywords"])) + "\n"); j = os.path.dirname(glob.glob(E("jar", "scimat", "*", "SciMAT*.jar"))[0])
    s = sh([JAVA, "-cp", os.pathsep.join([glob.glob(os.path.join(j, "SciMAT*.jar"))[0], os.path.join(j, "lib", "*")]), os.path.join(T, "ScimatDriver.java"), f, w("scimat.tsv"), "3", "10"]); L = [l.rstrip("\n").split("\t") for l in io.open(w("scimat.tsv"), encoding="utf-8")]; H = [r for r in L if r[0] == "theme"]; K = [r for r in L if r[0] == "link"]; last = [r for r in H if r[1] == "2"]; cx = statistics.median(num(r[4]) for r in last); dy = statistics.median(num(r[5]) for r in last); prev = {r[3] for r in K if r[1] == "1"}
    q = lambda r: [x for x in dict.fromkeys([r[3]] + r[7].strip().split("; ")) if x and not generic(x)][:6]; mk = lambda kind, why, sc: lambda r: clue(kind, "、".join(q(r)), why(r), score=sc(r), terms=q(r))
    C = [mk("重要而未成熟的主题", lambda r: f"末期中心度 {num(r[4]):.1f}，密度 {num(r[5]):.1f}，文献 {r[6]} 篇", lambda r: num(r[4]))(r) for r in sorted(last, key=lambda r: -num(r[4])) if num(r[4]) >= cx and num(r[5]) < dy and q(r)] + [mk("新出现的主题", lambda r: f"上一期没有对应主题，文献 {r[6]} 篇", lambda r: num(r[6]))(r) for r in last if r[2] not in prev and num(r[6]) >= 5 and q(r)]
    return dict(re.findall(r"(\w+)=(\S+)", s), themes=len(H), links=len(K)), C
def sci2():
    """Sci2 官网停用，桌面程序装不了；写出它的 NWB 网络文件并回读核对，突现检测由 pyBibX 的同一算法承担"""
    G = G_(); f = F.nwb(*G, os.path.join(D, "sci2_cocite.nwb")); t = io.open(f, encoding="utf-8").read().split("*"); a = len(t[1].strip().splitlines()) - 1; b = t[-1].strip().splitlines(); e = len([x for x in b[1:] if x and x[0].isdigit()]); nodes = int(re.search(r"\*Nodes (\d+)", "*" + "*".join(t))[1]); assert nodes == len(G[0]) and e == len(G[1]), (nodes, e, len(G[0]), len(G[1])); return dict(nodes=nodes, edges=e), []
def pyt(n, src, repo="", t=600): o = w(n + ".json"); sh([PY, os.path.join(T, "py_tools.py"), n, REPO(repo) if repo else ENV, src, o], t=t); return json.load(io.open(o, encoding="utf-8"))
def pybibx():
    r = pyt("pybibx", w("scopus.csv"), "pyBibX"); assert r.get("burst") and r.get("path"), {k: v for k, v in r.items() if "error" in k}
    return dict(records=r["records"], burst=len(r["burst"]), path=len(r["path"])), [clue("突现词", x["term"], f"{x['start_year']}—{x['end_year']} 年，共 {x['total_count']} 篇", score=x["burst_strength"], terms=[x["term"]]) for x in r["burst"] if x["end_year"] >= 2022 and not generic(x["term"])][:15] + [clue("主路径", x["title"], f"{x['year']}，引文主路径第 {i + 1} 站", score=len(r["path"]) - i, year=int(num(x["year"]))) for i, x in enumerate(r["path"])]
def scientopy():
    """在工作目录里跑，避免写进原仓库"""
    d = w("scientopy"); i = os.path.join(d, "dataIn"); shutil.rmtree(d, ignore_errors=True); os.makedirs(i); io.open(os.path.join(i, "scopus.csv"), "wb").write(open(w("scopus.csv"), "rb").read()); s = sh([PY, REPO("ScientoPy", "preProcess.py"), "dataIn", "--noRemDupl"], cwd=d, env=dict(MPLBACKEND="Agg", PYTHONPATH=REPO("ScientoPy"))); a = sh([PY, REPO("ScientoPy", "scientoPy.py"), "-c", "authorKeywords", "-l", "200", "--noPlot", "--startYear", "2005", "--endYear", "2025"], cwd=d, env=dict(MPLBACKEND="Agg", PYTHONPATH=REPO("ScientoPy")))
    f = [x for x in glob.glob(os.path.join(d, "results", "*.csv")) if "xtended" not in x]; assert f, a[-400:]; import csv as c; L = list(c.DictReader(io.open(max(f, key=os.path.getmtime), encoding="utf-8-sig"))); g = lambda r, n: next((r[h] for h in r if h and n in h.lower()), "")
    k = lambda r: g(r, "authorkeywords")
    return dict(topics=len(L)), [clue("上升主题", k(r), f"平均每年多 {g(r, 'agr')} 篇，近年发文占其总数 {g(r, 'pdly')}%，共 {g(r, 'total')} 篇", score=num(g(r, "agr")), terms=[k(r)]) for r in sorted(L, key=lambda r: -num(g(r, "agr"))) if num(g(r, "agr")) > 0 and not generic(k(r))][:15]
def litstudy():
    r = pyt("litstudy", w("scopus.csv")); T_ = r["topics"]; m = statistics.median(t["n"] for t in T_); return dict(docs=r["docs"], topics=len(T_)), [clue("文献偏少的主题", "、".join(t["words"][:6]), f"{t['n']} 篇（主题中位数 {m:g}）；代表：{t['top'][0]}", score=-t["n"], terms=[x.replace("_", " ") for x in t["words"][:4]]) for t in sorted(T_, key=lambda t: t["n"])[:6]]
def metaknowledge():
    """年份谱由工具算；每个峰年再从语料的参考文献里查出是哪几篇撑起来的，否则只有年份没有用"""
    r = pyt("metaknowledge", w("wos.txt")); n = collections.Counter(x for p in P.values() for x in set(p["refs"]) if x in REF); C = []
    for x in sorted(r["rpys"], key=lambda x: -x["dev"]):
        if x["year"] >= 1995 or len(C) >= 15: continue
        C += [pap("引文年份峰", k, f"该年参考文献被引 {x['count']} 次，高出五年中位数 {x['dev']:g}；本篇库内被引 {n[k]} 次", n[k]) for k in sorted((k for k in n if REF[k]["year"] == x["year"] and n[k] >= 20), key=lambda k: -n[k])[:2]]
    return {k: v for k, v in r.items() if not isinstance(v, list)}, C
def tethne():
    r = pyt("tethne", w("wos.txt"), "tethne"); return {k: v for k, v in r.items() if k != "brokers"}, [clue("桥接作者", x["author"], f"合著网中介中心性 {x['betweenness']}", score=x["betweenness"]) for x in r["brokers"]]
def gephi():
    s = sh([JAVA, "-Djava.awt.headless=true", "-cp", E("jar", "gephi-toolkit.jar"), os.path.join(T, "GephiDriver.java"), w("cocite.gexf"), w("gephi.tsv"), os.path.join(D, "gephi.svg")]); R = {r["id"]: r for r in table(w("gephi.tsv"))}; N, L = G_(); [N[k].update(cluster=int(r["cluster"]) + 1, x=num(r["x"]) / 1000, y=num(r["y"]) / 1000) for k, r in R.items()]; F.vos(N, L, w("vos_cocite")); json.dump([N, L], io.open(w("cocite_xy.json"), "w", encoding="utf-8"), ensure_ascii=False)
    return dict(re.findall(r"(\w+)=(\S+)", s[s.index("nodes="):]), clusters=len({r["cluster"] for r in R.values()})), [pap("桥接文献", k, f"共被引网中介中心性第 {i + 1}", num(r["betweenness"])) for i, (k, r) in enumerate(sorted(R.items(), key=lambda q: -num(q[1]["betweenness"]))[:20])]
def cytoscape():
    s = sh([NODE, os.path.join(T, "cytoscape.js"), E("node", "node_modules", "cytoscape"), w("cocite.cyjs"), w("cytoscape.tsv")]); R = table(w("cytoscape.tsv")); G = G_(); F.graphml(*G, os.path.join(D, "cytoscape_cocite.graphml")); n = F.read_any(os.path.join(D, "cytoscape_cocite.graphml")); assert len(n["nodes"]) == len(G[0]) and n["edges"] == len(G[1])
    return dict(re.findall(r"(\w+)=(\S+)", s)), [pap("唯一连接点", r["id"], "去掉后共被引网断开", num(r["pagerank"])) for r in sorted(R, key=lambda r: -num(r["pagerank"])) if r["cut"] == "1"][:15]
def citationchaser():
    """与 citationchaser 相同的一轮向前、向后追引。原包要 The Lens 的付费或申请制密钥，这里换成 OpenAlex"""
    root = os.path.dirname(os.path.dirname(D)); n = collections.Counter(r for p in P.values() for r in set(p["refs"]) if r not in P); top = [k for k, v in n.most_common(400)]; O = corpus.fetch(top, os.path.join(root, "literature", "outer.json")); f = w("forward.json")
    if not os.path.exists(f):
        S = sorted(P, key=lambda k: -P[k]["cited"]); S = [k for k in S if P[k]["cited"] <= 200][:120]; C = collections.Counter(); g = _citing; B = S
        with cf.ThreadPoolExecutor(4) as ex:
            for r in ex.map(g, B): C.update(r)
        json.dump(C.most_common(3000), io.open(f, "w"))
    fw = [(k, v) for k, v in json.load(io.open(f)) if k not in P]; FW = corpus.fetch([k for k, _ in fw[:60]], w("fw_meta.json")); q = topic().search
    return dict(outer_refs=len(n), fetched=len(O), forward_new=len(fw)), [pap("漏收：被多篇引用", k, f"库内 {v} 篇引用它", v, O) for k, v in n.most_common(400) if k in O and q(O[k]["title"])][:25] + [pap("漏收：引用多篇", k, f"引用种子文献中的 {v} 篇", v, FW) for k, v in fw[:60] if k in FW and q(FW[k]["title"])][:15]
def _citing(k):
    """不注册密钥只能取第一页，所以种子限定被引不超过 200 次的文献，一页取全"""
    return [corpus.short(x["id"]) for x in corpus.get(f"https://api.openalex.org/works?per-page=200&select=id&filter=cites:{k}")["results"]]
def localcitation():
    S = [p["doi"] for p in sorted(P.values(), key=lambda p: -(p["year"] or 0)) if p["doi"] and len(p["refs"]) > 20][:40]; json.dump(S, io.open(w("lcn_in.json"), "w")); sh([sys.executable, os.path.join(T, "browser_tools.py"), "localcitation", REPO("LocalCitationNetwork.github.io"), w("lcn_in.json"), w("lcn.json"), os.path.join(D, "localcitation.png")], t=200); r = FJ("lcn.json"); assert r.get("graphs") and r["cited"], {k: str(v)[:100] for k, v in r.items()}; own = {p["doi"].lower() for p in P.values() if p["doi"]}
    q = topic().search; miss = lambda L: [x for x in L if x.get("title") and q(x["title"]) and (x.get("doi") or "").lower() not in own and x["id"] not in P]; lc = lambda kind, x, why: clue(kind, x["title"], f"{x['year']}，{why}", [x["id"]], 1, doi=(x.get("doi") or "").lower(), year=x["year"]); return dict(seeds=len(S), found=r["input"], cited=len(r["cited"]), citing=len(r["citing"]), api_live=r["api_live"]), [lc("漏收：共同引用", x, "近年种子文献共同引用") for x in miss(r["cited"])] + [lc("漏收：共同被引", x, "引用多篇近年种子文献") for x in miss(r["citing"])]
def headstart():
    S = [(k, p) for k, p in sorted(P.items(), key=lambda q: -q[1]["cited"]) if len(p["abstract"]) > 200][:300]; t = lambda s: re.sub(r"\s+", " ", s); X = dict(text=[dict(id=k, content=t(p["title"] + " " + p["abstract"])) for k, p in S], metadata=[dict(id=k, title=t(p["title"]), paper_abstract=t(p["abstract"]), subject="; ".join(p["keywords"]), subject_orig="; ".join(p["keywords"]), authors="; ".join(p["authors"][:5]), year=str(p["year"]), published_in=p["journal"], url=k, readers=p["cited"], link="", oa_state=2, relevance=i + 1) for i, (k, p) in enumerate(S)])
    json.dump(X, io.open(w("headstart_in.json"), "w", encoding="utf-8"), ensure_ascii=False); s = sh([RS, os.path.join(T, "headstart.R"), REPO("Headstart", "server", "preprocessing", "other-scripts"), w("headstart_in.json"), w("headstart_out.json"), "15"], env=dict(R_LIBS=E("rlib"))); r = FJ("headstart_out.json"); A = collections.defaultdict(list); [A[x["area"]].append(x) for x in r]
    return dict(papers=len(r), areas=len(A)), [clue("主题分区", k, f"{len(v)} 篇，代表：{max(v, key=lambda x: num(x.get('readers')))['title'][:120]}", [x["id"] for x in v[:5]], len(v)) for k, v in sorted(A.items(), key=lambda q: -len(q[1]))]
OPEN = {  # 名称: (函数, 软件, 许可, 调用方式, 给白板补什么)
 "vosviewer": (vosviewer, "VOSviewer Online", "MIT", "实跑：网页版本机打开", "密度图、主题年代叠加"), "bibliometrix": (bibliometrix, "bibliometrix", "GPL-3", "实跑：R 包", "题录缺失诊断、历史引文、主题图、主题演化"), "scimat": (scimat, "SciMAT", "GPL-3", "实跑：Java 接口", "战略图：重要而未成熟的主题"), "sci2": (sci2, "Sci2", "Apache-2.0", "文件：官网停用，写出并核对 NWB", "与旧流程互通"),
 "pybibx": (pybibx, "pyBibX", "GPL-3", "实跑：Python 源码", "突现词、延迟受关注的文献、主路径"), "scientopy": (scientopy, "ScientoPy", "MIT", "实跑：命令行", "上升主题的年均增长"), "litstudy": (litstudy, "litstudy", "Apache-2.0", "实跑：Python 包", "摘要主题模型：文献偏少的主题"), "metaknowledge": (metaknowledge, "metaknowledge", "GPL-2", "实跑：Python 包", "引文年份谱：历史根源"),
 "tethne": (tethne, "Tethne", "GPL-3", "实跑：Python 源码", "合著网：桥接作者"), "gephi": (gephi, "Gephi", "GPL-3", "实跑：Java 工具包", "布局、模块、桥接文献"), "cytoscape": (cytoscape, "Cytoscape", "LGPL-2.1；js 版 MIT", "实跑：无界面 js 版；桌面版走 GraphML", "唯一连接点、孤立文献群"), "citationchaser": (citationchaser, "citationchaser", "GPL-3", "同法重写：原包要 Lens 密钥，改用 OpenAlex", "一轮向前、向后追引：漏收文献"),
 "localcitation": (localcitation, "Local Citation Network", "GPL-3", "实跑：网页版本机打开", "近年文献共同引用而未收的文献"), "headstart": (headstart, "Open Knowledge Maps", "MIT", "实跑：原仓库 R 脚本", "摘要聚类分区与自动小标题")}
# ---------------------------------------------------------------- 闭源接口：能写什么、能读什么
CLOSED = {  # 名称: (软件, 写出, 读回)
 "citespace": ("CiteSpace", "download_*.txt（WoS 全记录）", "GraphML；聚类表另存 CSV"), "vosviewer_desktop": ("VOSviewer 桌面版", "map/network 文本、JSON、RIS", "map 文本、JSON"), "citnetexplorer": ("CitNetExplorer", "WoS 全记录", "publications 表 TXT"), "crexplorer": ("CRExplorer", "WoS 全记录", "CSV"), "bibexcel": ("BibExcel", "WoS 全记录、Pajek", "Pajek .net"), "histcite": ("HistCite", "WoS 全记录", "CSV"),
 "vantagepoint": ("VantagePoint", "WoS 全记录、CSV、RIS", "CSV"), "pajek": ("Pajek", ".net", ".net"), "connectedpapers": ("Connected Papers", "DOI 清单", "BibTeX"), "litmaps": ("Litmaps", "RIS、DOI 清单", "RIS、BibTeX"), "researchrabbit": ("ResearchRabbit", "RIS、BibTeX", "RIS、BibTeX、CSV")}
def bib(f): io.open(f, "w", encoding="utf-8").write("".join("@article{%s,\n%s}\n\n" % (k, "".join(f"  {a} = {{{b}}},\n" for a, b in (("title", re.sub(r'[{}]', '', p["title"])), ("author", " and ".join(p["authors"])), ("journal", p["journal"]), ("year", p["year"]), ("doi", p["doi"])) if b)) for k, p in P.items())); return f
def export(n):
    d = os.path.join(D, "closed", n); os.makedirs(d, exist_ok=True); q = lambda f: os.path.join(d, f); N, L = json.load(io.open(w("cocite_xy.json" if os.path.exists(w("cocite_xy.json")) else "cocite.json"), encoding="utf-8")); t = CLOSED[n][1]; O = []
    if "WoS" in t: O.append(F.wos(P, q("download_1.txt" if n == "citespace" else "savedrecs.txt"), REF))
    if "map" in t: F.vos(N, L, q("board")); O += [q("board_map.txt"), q("board_network.txt"), q("board.json")]
    if "RIS" in t: O.append(F.ris(P, q("board.ris")))
    if "Pajek" in t or ".net" in t: O.append(F.pajek(N, L, q("board.net")))
    if "CSV" in t: O.append(F.scopus(P, q("board.csv"), REF))
    if "DOI" in t: O.append(F.dois(P, q("doi.txt")))
    if "BibTeX" in t: O.append(bib(q("board.bib")))
    return O
def read_back(n, f):
    """闭源结果只当线索：对不上语料的条目算漏收，聚类另存"""
    r = F.read_any(f); L = F.match(r["nodes"], P); hit = set(L); V = {v for v in L.values() if v not in (None, "")}; C = [clue("外部软件聚类", f"第 {c} 类", f"{sum(1 for v in L.values() if v == c)} 篇", [k for k, v in L.items() if v == c][:20]) for c in sorted(V, key=str) if len(V) > 1]
    C += [clue("漏收：外部软件给出", o.get("title") or o["label"], o.get("doi") or "") for k, o in zip(F.keys(r["nodes"], P), r["nodes"]) if not k and len(o.get("title") or "") > 20][:50]; return dict(nodes=len(r["nodes"]), matched=len(hit), edges=r["edges"]), C
def one(n):
    t = time.time(); S = OPEN[n]
    try: st, C = S[0](); ok = True; er = ""
    except Exception as e: st, C, ok, er = {}, [], False, f"{type(e).__name__}: {str(e)[-500:]}"
    r = dict(driver=n, tool=S[1], license=S[2], how=S[3], adds=S[4], ok=ok, error=er, seconds=round(time.time() - t, 1), stats=st, clues=C); json.dump(r, io.open(os.path.join(D, n + ".json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1); print(("通过 " if ok else "失败 ") + f"{n:15s}{r['seconds']:6.1f}s 线索 {len(C):3d} ", json.dumps(st, ensure_ascii=False)[:230] if ok else er.replace("\n", " ")[-420:], flush=True); return r
def summary():
    R = [json.load(io.open(os.path.join(D, n + ".json"), encoding="utf-8")) for n in OPEN if os.path.exists(os.path.join(D, n + ".json"))]; q = lambda s: str(s).replace("\t", " ").replace("\n", " "); io.open(os.path.join(D, "汇总.tsv"), "w", encoding="utf-8", newline="\n").write("\n".join(["软件\t许可\t调用\t补充\t通过\t秒\t线索数\t统计"] + ["\t".join(map(q, (r["tool"], r["license"], r["how"], r["adds"], r["ok"], r["seconds"], len(r["clues"]), json.dumps(r["stats"], ensure_ascii=False)))) for r in R]) + "\n")
    io.open(os.path.join(D, "线索.tsv"), "w", encoding="utf-8", newline="\n").write("\n".join(["来源\t类型\t内容\t依据\t编号\t分值"] + ["\t".join(map(q, (r["tool"], c["kind"], c["text"], c["why"], " ".join(c["ids"]), c["score"]))) for r in R for c in r["clues"]]) + "\n"); return R
if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8"); a = sys.argv[1:]
    if not a or a[0] == "list":
        for n, s in OPEN.items(): print(f"开源 {n:15s}{s[1]:26s}{s[2]:20s}{s[3]}")
        for n, s in CLOSED.items(): print(f"闭源 {n:18s}{s[0]:22s}写：{s[1]}  读：{s[2]}")
        sys.exit()
    root = os.path.abspath(a[-1]); load(root)
    if a[0] == "export":
        for n in CLOSED if a[1] == "all" else [a[1]]: print(n, [f"{os.path.basename(f)} {os.path.getsize(f) >> 10}KB" for f in export(n)])
    elif a[0] == "import":
        st, C = read_back(a[1], a[2]); json.dump(dict(driver=a[1], tool=CLOSED[a[1]][0], stats=st, clues=C), io.open(os.path.join(D, "import_" + a[1] + ".json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1); print(st, "线索", len(C))
    else:
        prep(); L = list(OPEN) if a[0] == "all" else a[:-1]
        slow = "litstudy localcitation citationchaser bibliometrix pybibx headstart tethne".split(); L.sort(key=lambda n: slow.index(n) if n in slow else 99)  # 慢的先开
        with cf.ThreadPoolExecutor(8) as ex: R = list(ex.map(one, L))
        summary(); print("通过", sum(r["ok"] for r in R), "/", len(R)); sys.exit(0 if all(r["ok"] for r in R) else 1)

#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
逐篇下载官方引文文件（RIS），服务器返回什么就原样存什么，不生成、不改写；取不到的留空并写明原因。
有 PMID 从 PubMed 取，否则按 DOI 从登记机构取；都取不到再试期刊官网和 HAL（multilang.py，中文刊多走这条）。存盘前只核对题名，对不上就不存。
默认只取文献树里的文献；加 all 取全部相关文献。可断点续跑。
用法：python download_citations.py <课题目录> [all]    输出 引文文件/单篇/*.ris 与 引文文件/下载清单.csv，并把文件名写入文献树
"""
import collections, csv, difflib, html, json, os, re, sys, threading, time, unicodedata, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from common import project, tsv, load, dump; import multilang as ml
R, C, Q = project(); O = os.path.join(R, "引文文件"); ONE = os.path.join(O, "单篇"); os.makedirs(ONE, exist_ok=True); P = {p["id"]: p for p in tsv(os.path.join(R, "literature", "papers.tsv"))}; CF = os.path.join(R, "board", "citations.json"); CD = load(CF, dict(nodes={p["id"]: 1 for p in P.values() if p["seed"]})); N = CD["nodes"]
LOG = os.path.join(R, "literature", "ris_status.json"); ST = load(LOG, {}); SITES = {**ml.SITES, **load(os.path.join(O, "journal_sites.json"), {})}
lock = threading.Lock(); nxt = [0.0]
def wait(gap):
    with lock: t = max(time.time(), nxt[0]); nxt[0] = t + gap
    time.sleep(max(0, t - time.time()))
def get(u, hdr=None, gap=.36):
    for t in range(5):
        if gap: wait(gap)
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "citation-export/1.0", **(hdr or {})}), timeout=60) as r: return r.read(), ""
        except urllib.error.HTTPError as e:
            if e.code in (400, 404, 406, 410): return None, f"HTTP {e.code}"
            m = f"HTTP {e.code}"
        except Exception as e: m = type(e).__name__
        time.sleep(3 * (t + 1))
    return None, m
norm = ml.norm          # 中文、假名、西里尔字母都要保留，否则题名变成空串，核对形同虚设
def check(b, title):
    s = b.decode("utf-8", "replace")
    if not re.search(r"^TY  - ", s, re.M): return "返回内容不是引文"
    c = [norm(x) for x in re.findall(r"^(?:T1|TI|TT|T2)  - (.*)$", s, re.M)]; t = norm(title)
    if not t or any(x and (x[:40] == t[:40] or x in t or t in x or difflib.SequenceMatcher(None, x, t).ratio() > .7) for x in c): return ""
    return "编号指向另一篇论文"
PUB = "https://api.ncbi.nlm.nih.gov/lit/ctxp/v1/pubmed/?format=ris&id="
def one(i):
    if ST.get(i, {}).get("file") and os.path.exists(os.path.join(ONE, ST[i]["file"])): return
    p = P[i]; doi = p["doi"].replace("https://doi.org/", ""); why = []
    if p["pmid"]:
        b, e = get(PUB + p["pmid"]); e = e or check(b, p["title"])
        if not e: f = f"PMID_{p['pmid']}.ris"; open(os.path.join(ONE, f), "wb").write(b); ST[i] = dict(file=f, src="PubMed", why=""); return
        why.append("PubMed：" + e)
    if doi:
        b, e = get("https://doi.org/" + urllib.parse.quote(doi, safe="/()"), {"Accept": "application/x-research-info-systems"}, .25); e = e or check(b, p["title"])
        if not e: f = "DOI_" + re.sub(r"[^\w.-]+", "_", doi)[:110] + ".ris"; open(os.path.join(ONE, f), "wb").write(b); ST[i] = dict(file=f, src="DOI 登记机构", why="；".join(why)); return
        why.append("DOI：" + e)
    f, b, src, w = ml.cite1(ml.rec(doi=doi, title=p["title"], url=p.get("url", "")), SITES)
    if f: open(os.path.join(ONE, f), "wb").write(b); ST[i] = dict(file=f, src=src, why="；".join(why)); return
    ST[i] = dict(file="", src="", why="；".join(why + [w]) if doi or p["pmid"] else w)
def report():
    dump(ST, LOG)
    with open(os.path.join(O, "下载清单.csv"), "w", encoding="utf-8-sig", newline="") as h:
        w = csv.writer(h); w.writerow(["范围", "题名", "第一作者", "年份", "PMID", "DOI", "引文文件", "下载自", "未取到的原因"])
        for i in sorted(P, key=lambda i: (i not in N, int(P[i]["level"]))): p, s = P[i], ST.get(i, {}); w.writerow(["文献树" if i in N else "其余相关文献", p["title"], p["author"], p["year"], p["pmid"], p["doi"], s.get("file", ""), s.get("src", ""), s.get("why", "") if not s.get("file") else ""])
ids = [i for i in sorted(P, key=lambda i: (i not in N, int(P[i]["level"]))) if i in N or "all" in sys.argv[2:]]; t0 = time.time()
for a in range(0, len(ids), 200):
    with ThreadPoolExecutor(5) as ex: list(ex.map(one, ids[a:a + 200]))
    report(); print(min(a + 200, len(ids)), "/", len(ids), f"{time.time()-t0:.0f}s", flush=True)
if "pos" in CD: CD["ris"] = {i: ST[i]["file"] for i in N if ST.get(i, {}).get("file")}; dump(CD, CF)
print("取到", sum(bool(ST[i]["file"]) for i in ids), "/", len(ids), "；未取到的原因", dict(collections.Counter(ST[i]["why"][:26] for i in ids if not ST[i]["file"])))

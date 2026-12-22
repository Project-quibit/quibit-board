#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
从白板的参考论文出发逐层追溯引文（OpenAlex，免费、无需账号）。
每篇取全部引文的元数据，只有相关文献继续展开。三种停止原因分开记：引文全部早于 stop_year、没有引文记录、引文中无相关文献。
请求结果缓存在 literature/works.jsonl，中断后重跑会接着取。摘要里的统计量原样摘出，不改写。
用法：python trace_citations.py <课题目录>    输出 literature/papers.tsv、literature/edges.tsv
"""
import collections, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request
from common import project, write_tsv, load, dump
R, C, P = project(); LIT = C["literature"]; D = os.path.join(R, "literature"); os.makedirs(D, exist_ok=True); STORE = os.path.join(D, "works.jsonl"); STOP = LIT.get("stop_year", 2000); MAXL = LIT.get("max_level", 99)
SUBJ, TOPIC, NOT = re.compile(LIT["subject"], re.I), re.compile(LIT["topic"], re.I), re.compile(LIT.get("not") or r"(?!)", re.I)
ASSOC = re.compile(r"comorbid|associat|risk|prevalen|cohort|co-?occur|effect|causal|trial", re.I); W = {}; calls, left = 0, 999
if os.path.exists(STORE):
    for l in open(STORE, encoding="utf-8"):
        try: x = json.loads(l); W[x["id"]] = x
        except ValueError: pass          # 上次中断留下的半行
def api(u):
    global calls, left
    for t in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "citation-trace/1.0"}), timeout=60) as r: calls += 1; left = int(r.headers.get("X-RateLimit-Remaining", left)); return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404: return None
            if e.code == 429 and t > 3: sys.exit("今日免费额度用完，已缓存，明天重跑即可接着取")
        except (OSError, ValueError): pass
        time.sleep(3 * (t + 1))
    sys.exit("网络失败，已缓存，稍后重跑")
SEL = "id,doi,ids,title,publication_year,type,primary_location,authorships,referenced_works,abstract_inverted_index,cited_by_count"
def slim(x):
    p = sorted((i, w) for w, v in (x.get("abstract_inverted_index") or {}).items() for i in v); src = (x.get("primary_location") or {}).get("source") or {}; au = x.get("authorships") or []
    return dict(id=x["id"].rsplit("/", 1)[1], doi=x.get("doi") or "", pmid=((x.get("ids") or {}).get("pmid") or "").rsplit("/", 1)[-1], title=re.sub(r"<[^>]+>", "", x.get("title") or ""), year=x.get("publication_year") or 0, type=x.get("type") or "",
                journal=src.get("display_name") or "", author=au[0]["author"]["display_name"] if au else "", refs=[r.rsplit("/", 1)[1] for r in x.get("referenced_works") or []], abstract=" ".join(w for _, w in p), cited=x.get("cited_by_count") or 0)
def save(x):
    W[x["id"]] = x
    with open(STORE, "a", encoding="utf-8") as f: f.write(json.dumps(x, ensure_ascii=False) + "\n")
def need(ids):
    ids = [i for i in dict.fromkeys(ids) if i not in W]
    for a in range(0, len(ids), 100):
        if left < 25: sys.exit("额度将尽，已缓存，明天重跑即可接着取")
        got = set(); q = ids[a:a + 100]
        for x in api("https://api.openalex.org/works?per-page=100&select=" + SEL + "&filter=openalex_id:" + "|".join(q))["results"]: s = slim(x); save(s); got.add(s["id"])
        for i in q:
            if i not in got: save(dict(id=i, doi="", pmid="", title="", year=0, type="missing", journal="", author="", refs=[], abstract="", cited=0))
def rel(x):
    ti, ab = x["title"], x["abstract"]
    return bool(ti) and not re.search(r"^(erratum|correction|retraction)|protocol", ti, re.I) and not NOT.search(ti) and bool(SUBJ.search(ti) or len(SUBJ.findall(ab)) >= 2) and bool(TOPIC.search(ti) or SUBJ.search(ti) and TOPIC.search(ab) and ASSOC.search(ti + " " + ab))
STAT = re.compile(r"[^.;]*?(?:(?:\b(?:a?ORs?|a?HRs?|a?RRs?|IRR|SMR|PRs?)\b|odds ratios?|hazard ratios?|risk ratios?|relative risks?|\brg\b|genetic correlation|\bbeta\b|β|\br|\bSMD|Hedges)[^.;\w]{0,4}(?:of |was |were |is |= ?|: ?|for [^.;]{0,40})?[^.;]{0,25}?-?\d?\.\d+|\d+(?:\.\d+)?[- ]?(?:fold|times) (?:more|higher|as|greater|increase)|(?:prevalence|rate|proportion|had|among|associat|compared)[^.;]{0,90}?\d+(?:\.\d+)?\s?%)(?:[^.;]|\.(?=\d)|;(?=\s?(?:95|P|p|CI)))*[.;]?")
stats = lambda x: [re.sub(r"\s+", " ", m.group(0)).strip()[:320] for m in STAT.finditer(x["abstract"])][:6]
SF = os.path.join(D, "seeds.json"); sd = load(SF, {}); seed = {}
for c in P["chains"]:
    k, w = c["ref"], c.get("work")
    if k in seed.values(): continue
    if not w: print("没有写 work（doi: 或 pmid:），不追溯：", k); continue
    if w not in sd:
        x = api("https://api.openalex.org/works/" + urllib.parse.quote(w, safe=":/()") + "?select=" + SEL)
        if not x: print("OpenAlex 未收录：", k, w); continue
        s = slim(x); W.get(s["id"]) or save(s); sd[w] = s["id"]; dump(sd, SF)
    seed[sd[w]] = k; print("来源", k, "|", W[sd[w]]["title"], W[sd[w]]["year"], "| 白板写作", c["refname"])
print("请逐条核对上面的题名是不是你要的论文\n"); level = {i: 0 for i in seed}; front = list(seed); edges, stop, n = set(), {}, 0
while front:
    need([r for i in front for r in W[i]["refs"]]); nxt = []
    for i in front:
        rs = [r for r in W[i]["refs"] if W[r]["title"]]; ys = [W[r]["year"] for r in rs if W[r]["year"]]; q = [r for r in rs if r != i and rel(W[r])]; edges |= {(i, r) for r in q}; end = bool(ys) and max(ys) < STOP
        stop[i] = "无引文记录" if not W[i]["refs"] else "引文全部早于截止年" if end else "引文中无相关文献" if not q else "继续"
        for r in q:
            if r in level: continue
            level[r] = n + 1
            if end or n + 1 >= MAXL: stop[r] = "上一级已到终点" if end else "达到层数上限"
            else: nxt.append(r)
    print(f"第 {n} 层展开 {len(front)} 篇，下一层 {len(nxt)} 篇；累计 {len(level)}，已取元数据 {len(W)}，剩余额度 {left}", flush=True); front = nxt; n += 1
write_tsv(os.path.join(D, "papers.tsv"), "id level seed stop year author title journal doi pmid cited n_refs type stats".split(), [[i, l, seed.get(i, ""), stop.get(i, ""), W[i]["year"], W[i]["author"], W[i]["title"], W[i]["journal"], W[i]["doi"], W[i]["pmid"], W[i]["cited"], len(W[i]["refs"]), W[i]["type"], " ‖ ".join(stats(W[i]))] for i, l in sorted(level.items(), key=lambda x: (x[1], W[x[0]]["year"]))])
write_tsv(os.path.join(D, "edges.tsv"), ["citing", "cited"], sorted(edges)); print("相关文献", len(level), "引用关系", len(edges), "停止原因", dict(collections.Counter(stop.values())), "本次请求", calls)

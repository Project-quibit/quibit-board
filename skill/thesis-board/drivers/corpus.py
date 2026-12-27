#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
统一语料：所有驱动只读这一个格式，换数据源时驱动不用改。
用法：python drivers/corpus.py <课题目录> [编号清单.txt]
编号清单缺省取 literature/ids.txt，每行一个 OpenAlex 编号（W…）。题录从 OpenAlex 取，可断点续跑。
写出 literature/corpus.json：{"papers": {编号: {title, year, authors[], affs[], journal, doi, pmid, type, volume, issue, pages, abstract, keywords[], cited, refs[]}}, "date": …}
"""
import concurrent.futures as cf, datetime, io, json, os, re, sys, time, urllib.request
F = "id,doi,ids,title,publication_year,type,authorships,primary_location,biblio,abstract_inverted_index,keywords,cited_by_count,referenced_works"
short = lambda x: (x or "").rsplit("/", 1)[-1]
def get(u, n=5):
    for i in range(n):
        try: return json.load(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "proposition-board/1.0"}), timeout=60))
        except Exception as e:
            if i == n - 1: raise RuntimeError(f"{e} {e.read()[:200] if hasattr(e, 'read') else ''}")
            time.sleep(2 * 2 ** i)
def flat(w):
    a = w.get("abstract_inverted_index") or {}; t = {p: k for k, v in a.items() for p in v}; b = w.get("biblio") or {}; s = ((w.get("primary_location") or {}).get("source") or {})
    A = w.get("authorships") or []
    return dict(title=re.sub(r"<[^>]+>|\s+", " ", w.get("title") or "").strip(), year=w.get("publication_year"), authors=[x["author"].get("display_name") or "" for x in A], affs=[(x.get("institutions") or [{}])[0].get("display_name", "") if x.get("institutions") else "" for x in A], countries=sorted({c for x in A for c in x.get("countries", [])}), journal=s.get("display_name") or "", doi=(w.get("doi") or "").replace("https://doi.org/", ""), pmid=short((w.get("ids") or {}).get("pmid")),
                type=w.get("type") or "", volume=b.get("volume") or "", issue=b.get("issue") or "", pages="-".join(x for x in (b.get("first_page"), b.get("last_page")) if x), abstract=" ".join(t[k] for k in sorted(t)), keywords=[k["display_name"] for k in w.get("keywords") or []], cited=w.get("cited_by_count") or 0, refs=[short(r) for r in w.get("referenced_works") or []])
def fetch(ids, cache):
    P = json.load(io.open(cache, encoding="utf-8"))["papers"] if os.path.exists(cache) else {}; ids = [i for i in dict.fromkeys(ids) if i not in P]; J = [ids[a:a + 100] for a in range(0, len(ids), 100)]
    one = lambda b: get(f"https://api.openalex.org/works?per-page=100&select={F}&filter=openalex_id:" + "|".join(b))["results"]
    with cf.ThreadPoolExecutor(4) as ex:
        for r in ex.map(one, J):
            for w in r: P[short(w["id"])] = flat(w)
    os.makedirs(os.path.dirname(cache), exist_ok=True); json.dump(dict(date=datetime.date.today().isoformat(), papers=P), io.open(cache, "w", encoding="utf-8"), ensure_ascii=False); return P
def load(root): return json.load(io.open(os.path.join(root, "literature", "corpus.json"), encoding="utf-8"))["papers"]
if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8"); r = os.path.abspath(sys.argv[1]); q = sys.argv[2] if len(sys.argv) > 2 else os.path.join(r, "literature", "ids.txt"); P = fetch(re.findall(r"W\d+", io.open(q, encoding="utf-8").read()), os.path.join(r, "literature", "corpus.json"))
    print("题录", len(P), "有摘要", sum(bool(p["abstract"]) for p in P.values()), "有参考文献", sum(bool(p["refs"]) for p in P.values()))

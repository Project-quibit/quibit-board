#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
给文献树里每篇文献配上所在期刊的两年篇均被引，写进 board/citations.json 的 imp、impDate。
取自 OpenAlex（免费、不用账号），只发送文献和期刊编号。算法近似影响因子，但不是 JCR 影响因子，两者常有差距。
停刊、改名的期刊数值为 0，预印本库和文库不是期刊，都记为没有数值。取不全时不写出，重跑即可。
用法：python journal_impact.py <课题目录>    在 citation_tree.py 之后运行
"""
import datetime, json, os, sys, time, urllib.error, urllib.parse, urllib.request
from common import project, load, dump
API = "https://api.openalex.org/"; S = lambda x: (x or "").rsplit("/", 1)[-1]


def get(path, ids, sel):
    out = []
    for i in range(0, len(ids), 50):
        u = API + path + "?" + urllib.parse.urlencode({"filter": "openalex:" + "|".join(ids[i:i + 50]), "select": sel, "per-page": 50})
        for t in range(4):
            try:
                with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "citation-trace/1.0"}), timeout=40) as r: out += json.load(r)["results"]
                break
            except urllib.error.HTTPError as e:
                if e.code == 429 and t == 3: sys.exit("OpenAlex 当天的免费额度用完了，没有写出；明天重跑")
                if e.code not in (429, 500, 502, 503, 504): sys.exit(f"OpenAlex 返回 {e.code}，没有写出")
            except (OSError, ValueError): pass
            time.sleep(2 * (t + 1))
        else: sys.exit("连不上 OpenAlex，没有写出")
    return out


def impact(ids, fetch=get):
    """{文献编号: 数值}，只含有可用数值的期刊文献。"""
    w = {S(x["id"]): S(((x.get("primary_location") or {}).get("source") or {}).get("id")) for x in fetch("works", ids, "id,primary_location")}
    j = {S(x["id"]): x["summary_stats"]["2yr_mean_citedness"] for x in fetch("sources", sorted({v for v in w.values() if v}), "id,type,summary_stats") if x.get("type") == "journal" and (x.get("summary_stats") or {}).get("2yr_mean_citedness")}
    return {i: round(float(j[s]), 2) for i, s in w.items() if i in ids and j.get(s, 0) > 0}


if __name__ == "__main__":
    R, _, _ = project(); f = os.path.join(R, "board", "citations.json"); D = load(f)
    if not D or not D["nodes"]: sys.exit("还没有文献树，先跑 citation_tree.py")
    D["imp"] = impact(list(D["nodes"])); D["impDate"] = str(datetime.date.today()); dump(D, f)
    v = list(D["imp"].values()); print("文献", len(D["nodes"]), "有数值", len(v), "各档", [sum(a <= x < b for x in v) for a, b in ((0, 2), (2, 4), (4, 6), (6, 10), (10, 1e9))], "\n这是 OpenAlex 的两年篇均被引，不是 JCR 影响因子。再跑 build_board.py")

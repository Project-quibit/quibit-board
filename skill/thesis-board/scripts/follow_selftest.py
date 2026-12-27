#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""从引文找文献的脚本自测：离线，几秒。用假登记机构考定位、核对、存盘和滚雪球。"""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import follow as F, multilang as M
sys.stdout.reconfigure(encoding="utf-8"); N = [0, 0]
def ok(n, c): N[c := bool(c)] += 1; c or print("失败", n)
z = lambda **k: dict(M.rec(**k), matched=False)
# 参考文献解析
r = F.line("[1] 杜小松.促进屈光不正性近视眼患儿社会功能的改善[J].中国儿童保健杂志,2010.18(4):265-266."); ok("国标格式，标点不规范", (r["title"], r["journal"], r["year"], r["vol"], r["issue"], r["page"]) == ("促进屈光不正性近视眼患儿社会功能的改善", "中国儿童保健杂志", "2010", "18", "4", "265"))
r = F.line("[3] 王小明.关注屈光不正性近视眼研究进展[J].北京大学学报:医学版,2007,39(3):217-219."); ok("刊名带冒号", r["journal"] == "北京大学学报:医学版" and r["page"] == "217")
r = F.line("Zhang L, Jin X. Functional impairment of myopia hyperactivity disorder in children. Chin J Pract Pediatr. 2007;22:872–5."); ok("温哥华格式，没有期号", (r["journal"], r["year"], r["vol"], r["issue"], r["page"]) == ("Chin J Pract Pediatr", "2007", "22", "", "872"))
ok("书目不硬拆", F.line("American Psychiatric Association. Diagnostic and statistical manual[M]. 2000.")["type"] == "未解析"); ok("行里的 DOI 和 PMID", (lambda x: (x["doi"], x["pmid"]))(F.line("某文. doi:10.1000/ab.12. PMID: 12345678")) == ("10.1000/ab.12", "12345678"))
ok("姓的写法", F.surname("Luo M") == {"luo"} and "luo" in F.surname("LUO Mei-ling") and F.surname("M Luo") == {"luo"} and "luo" in F.surname("罗美玲,谭红专") and "tan" not in F.surname("罗美玲,谭红专") and F.surname("曾小周") == {"zeng"} and "ouyang" in F.surname("欧阳明"))
nap_ = M.nap; M.nap = lambda q, size=100, page=1: (0, [])
J = [dict(name="甲刊", alias=["Chin J Jia"], issn=["1111-1111"], pat=["10.3969/j.issn.{s}.{y}.{i:02d}.{n:03d}"], freq=12, v0=2000), dict(name="乙刊", alias=[], issn=["2222-2222"], pat=["10.3969/j.issn.{s}.{y}.{i:02d}.{n:03d}"], freq=12, v0=2000), dict(name="丙刊(医学版)", alias=[], issn=["3333-3333"], pat=[], freq=12)]
ok("刊名别名", F.journal("Chin. J. Jia", J)["name"] == "甲刊" and F.journal("丙刊:医学版", J) and not F.journal("", J) and not F.journal("丁刊", J))
# 假登记机构：甲刊全年连续编页，每期 30 篇、每篇 3 页；乙刊每期从第一页编
REG = {}; NAMES = ["张丽珊", "王民洁", "李四", "赵明", "钱多", "孙立", "周强"]
def put(s, y, i, n, page, name, j, t=None): d = f"10.3969/j.issn.{s}.{y}.{i:02d}.{n:03d}"; REG[d] = json.dumps({"DOI": d, "title": t or f"第{i}期第{n}篇论文题目研究", "author": [{"given": name}], "container-title": j, "volume": str(y - 2000), "issue": f"{i:02d}", "page": str(page), "issued": {"date-parts": [[y]]}}, ensure_ascii=False).encode()
for i in range(1, 13):
    for n in range(1, 31):
        if n % 11: put("1111-1111", 2007, i, n, (i - 1) * 90 + (n - 1) * 3 + 1, NAMES[(i + n) % 7], "甲刊")          # 每 11 篇缺一个编号
        put("2222-2222", 2007, i, n, (n - 1) * 3 + 1, NAMES[(i * 3 + n) % 7], "乙刊")
CALLS = []; real = F.csl
def fake(d):
    CALLS.append(d)
    if d in REG: return REG[d]
    raise OSError("HTTP 404")
F.csl = fake; clear = lambda: (F.CACHE.clear(), F.RAW.clear(), CALLS.clear())
g = json.loads(REG["10.3969/j.issn.1111-1111.2007.08.017"]); E = dict(title="An English title only", journal="Chin J Jia", year=2007, vol=7, page=g["page"])
s, L, w = F.locate(z(authors="Zhao M", **E) if NAMES[(8 + 17) % 7] == "赵明" else z(authors={"张丽珊": "Zhang LS", "王民洁": "Wang MJ", "李四": "Li S", "钱多": "Qian D", "孙立": "Sun L", "周强": "Zhou Q"}[NAMES[(8 + 17) % 7]], **E), J); ok("只凭刊年卷页和姓，定位到第 8 期第 17 篇", s == "确认" and L[0]["doi"].endswith("2007.08.017")); ok("不逐篇硬扫", len(CALLS) < 120)
clear(); s, L, w = F.locate(z(authors="Ouyang M", **E), J); ok("作者对不上只算待核对", s == "待核对" and L and "作者" in w); ok("卷对不上不认", F.locate(z(authors="Zhao M", **dict(E, vol=9)), J)[0] == "未找到")
s, L, w = F.locate(z(title="第8期第17篇论文题目研究", journal="甲刊", year=2007, vol=7, page=g["page"]), J); ok("中文题名相符即确认", s == "确认" and w == "题名相符"); ok("题名不同不认", F.locate(z(title="完全不相干的另外一项心理测验编制", authors="欧阳明", journal="甲刊", year=2007, vol=7, page=g["page"]), J)[0] == "待核对")
s, L, w = F.locate(z(title="An English title", authors="Zhang", journal="乙刊", year=2007, vol=7, page=25), J); ok("每期从头编页的刊，只有姓相符不算确认", s != "确认"); ok("给了期号就能确认", F.locate(z(title="第5期第9篇论文题目研究", journal="乙刊", year=2007, vol=7, issue=5, page=25), J)[0] == "确认")
import re; q = z(title="An English title", authors="Zhang", journal="乙刊", year=2007, vol=7, page=25); same_ = [d for d, b in REG.items() if "2222" in d and d.endswith(".009") and "张丽珊" in b.decode()]; b0 = REG[same_[0]]; REG[same_[0]] = b0.replace("篇论文题目研究".encode(), "篇近视儿童调查".encode()); F.CACHE.clear(); F.TOPIC[0] = re.compile("近视"); s, L, w = F.locate(q, J); ok("同页同姓只有一篇合题才确认", len(same_) >= 1 and s == "确认" and L[0]["doi"] == same_[0]); F.TOPIC[0] = re.compile("论文|近视"); ok("同页同姓两篇都合题不认", len(same_) < 2 or F.locate(q, J)[0] == "待核对"); F.TOPIC[0] = None; REG[same_[0]] = b0; F.CACHE.clear()
ok("书不当期刊找", F.locate(z(title="某诊断手册第四版"), J)[0] == "不是期刊文章"); ok("没有这一页", F.locate(z(title="x", authors="Li S", journal="甲刊", year=2007, vol=7, page=9000), J)[0] == "未找到"); ok("整年没登记", F.locate(z(title="x", authors="Li S", journal="甲刊", year=1990, page=9), J)[0] == "未登记"); ok("刊没登记、信息不全分开写", F.locate(z(title="x", journal="丁刊", year=2007, page=1), J)[0] == "刊未登记" and F.locate(z(title="x", journal="甲刊"), J)[0] == "信息不全")
clear(); F.csl = lambda d: (_ for _ in ()).throw(OSError("没回应")); s, L, w = F.locate(z(title="x", authors="Li S", journal="甲刊", year=2007, page=9), J); ok("登记机构没回应不能说成没有", s == "未登记" and "没回应" in w and "重跑" in w)
def deny(d): CALLS.append(d); raise M.Refused("拒绝")
clear(); F.csl = deny
try: F.meta("10.1/x"); ok("被拒绝要停下", 0)
except M.Refused: ok("被拒绝要停下", len(CALLS) == 1)
# 存盘：原样字节；待核对的不下载
clear(); F.csl = fake; D = tempfile.mkdtemp(); j_ = M.journals; M.journals = lambda: []; JS = F.load; F.load = lambda p, d=None: J if p == F.JF else JS(p, d)
Q = [z(title="第8期第17篇论文题目研究", journal="甲刊", year=2007, vol=7, page=g["page"]), z(title="另一篇毫不相干的心理测验编制", authors="欧阳明", journal="甲刊", year=2007, vol=7, page=g["page"])]; X = F.run(Q, D)
ok("存的是登记机构原文", X[0]["file"] and open(os.path.join(D, "引文文件", X[0]["file"]), "rb").read() == REG["10.3969/j.issn.1111-1111.2007.08.017"]); ok("标明只有第一作者", "第一作者" in X[0]["src"]); ok("待核对的不下载，列出候选", not X[1]["file"] and "2007.08.017" in X[1]["cand"])
clear(); F.keep(D); ok("断点续跑不重复请求", F.run(Q[:1], D)[0]["file"] and not CALLS)
# 期刊官网文章页
P = '<meta name="dc.title" content="本文题名"/><meta name="dc.date" content="2014-09-10"/><meta name="dc.citation.volume" content="22"/><meta name="dc.citation.spage" content="958"/>&quot;reference&quot;:&quot;[1] 杜小松.促进近视障碍患儿社会功能的改善[J].中国儿童保健杂志,2010,18(4):265-266.&lt;br/&gt; [1] DU YS. Improving social function of children[J]. Chin J Child Health Care,2010,18(4):265-266.&lt;br/&gt; [2] 甲.书名[M].北京,2000.&quot; <div>赵钱雷,等. 本文题名[J]. 中国儿童保健杂志, 2014, 22(9): 958-960.</div>'
get_ = M.get; M.get = lambda *a, **k: P; me, R = F.page_refs("https://a.cn/CN/1"); ok("读官网参考文献，中英对照并一条，不收本文和书", len(R) == 1 and R[0]["title"].startswith("促进近视") and "Improving" in R[0]["alt"] and me["page"] == "958"); M.get = get_
# 滚雪球
rf = F.refs; pm = F.pubmed; F.pubmed = lambda R: None; W = {"a": [Q[0], z(title="无关的骨折研究论文", journal="甲刊", year=2007, vol=7, page=1)], "b": [Q[0]]}; F.refs = lambda x: (([dict(i) for i in W[x]]), "") if x in W else ([], ""); D2 = tempfile.mkdtemp(); L, note = F.grow(D2, ["a", "b"], "论文题目", 2, 9)
ok("按被引次数合并，不合题的不收", len(L) == 1 and L[0]["cited"] == 2 and L[0]["state"] == "确认"); ok("写追溯记录", os.path.exists(os.path.join(D2, "关联文献.tsv")) and json.load(open(os.path.join(D2, "追溯记录.json"), encoding="utf-8"))["state"] == {"确认": 1})
jj = M.J; T_ = "Prevalence of myopia/hyperactivity disorder: a systematic review and meta-analysis"; M.J = lambda *a, **k: {"message": {"items": [{"DOI": "10.1/OTHER", "title": [T_.replace("Prevalence", "Treatment")], "issued": {"date-parts": [[2015]]}, "volume": "9"}, {"DOI": "10.1/OK", "title": [T_], "issued": {"date-parts": [[2015]]}, "volume": "135", "page": "e994"}]}}
ok("按题名匹配英文文献", F.bytitle(z(title=T_.replace("systematic", "systemtic"), year=2015, vol=135)) == "10.1/ok"); ok("年份差得多不认", F.bytitle(z(title=T_, year=2009, vol=135)) == ""); ok("刊名缩写", F.kin("Pediatr Allergy Immu", "Pediatric Allergy and Immunology") and F.kin("J Epidemiol Commun H", "Journal of Epidemiology & Community Health") and not F.kin("Allergol Immunopathol", "Pediatrics") and not F.kin("", "Pediatrics")); ok("同题摘评登在别的刊，不认", F.bytitle(z(title=T_, year=2015, journal="Allergol Immunopathol")) == ""); ok("中文和太短的题名不走这条", F.bytitle(z(title="儿童近视眼患病率")) == "" == F.bytitle(z(title="myopia in adults"))); M.J = jj
c1, bt = M.cite1, F.bytitle; M.cite1 = lambda r, S: ("DOI_x.ris", b"TY", "DOI 登记机构", "") if r["doi"] == "10.1/ok" else ("", b"", "", "PubMed：题名对不上"); F.bytitle = lambda r: "10.1/ok"; o = F.fetch(dict(z(title=T_, journal="X", year=2015, vol=1, page=1), pmid="99", matched=True), tempfile.mkdtemp(), J); ok("PubMed 配错的编号不留，改按题名找到", o["pmid"] == "" and o["doi"] == "10.1/ok" and o["state"] == "确认"); M.cite1, F.bytitle = c1, bt
Y = [M.rec(title="某市城区中小学生近视障碍调查", authors="张小昌; 朱火", journal="丁刊", year=2011, vol=26, issue=31, page="4892-4894"), M.rec(title="某市城区中小学生近视障碍调查", authors="别人", journal="戊刊", year=2001, page="1-3")]; M.nap = lambda q, size=100, page=1: (2, Y); b_ = F.bytitle; F.bytitle = lambda r: ""
o = F.fetch(z(title="某市城区中小学生近视障碍调", authors="张小昌,朱火,等", journal="丁刊", year=2011, vol=26, page=4892), tempfile.mkdtemp(), J); ok("平台兜底：题名、年、首页对上才认，补全作者和止页", o["state"] == "确认" and o["authors"] == "张小昌; 朱火" and o["page"] == "4892-4894" and not o["file"] and "没有引文文件" in o["src"])
o = F.fetch(z(title="某市城区中小学生近视障碍调", journal="己刊", year=2015, page=77), tempfile.mkdtemp(), J); ok("平台只有题名像，不认", o["state"] != "确认"); M.nap = lambda *a, **k: (_ for _ in ()).throw(OSError("超时")); o = F.fetch(z(title="某市城区中小学生近视障碍调", journal="丁刊", year=2011, page=4892), tempfile.mkdtemp(), J); ok("平台没回应要写明", "平台没回应" in o["why"] and o["state"] != "确认"); M.nap = lambda q, size=100, page=1: (0, []); F.bytitle = b_
cz = F.citers; F.citers = lambda g: [z(title="第8期第17篇论文题目研究", journal="甲刊", year=2007, vol=7, page=g_), z(title="第5期第9篇论文题目研究", journal="乙刊", year=2007, vol=7, issue=5, page=25), z(title="骨折")]; g_ = g["page"]; L, note = F.grow(tempfile.mkdtemp(), ["10.1/a"], "论文题目", 1, 9, True); ok("施引文献只收合题的", len(L) == 2 and all("被引方向" in o["from"] for o in L)); W["c"] = [z(title="myopia 论文题目 one", journal="X", year=2015, vol=1, page=5, pmid="77")]; W["d"] = [z(title="myopia 论文题目 one.", journal="X", year=2015, vol=1, page=6)]; F.citers = cz; rn = F.run; F.run = lambda R, D: [dict(r, state="确认", why="", file="", src="", pmid="77") for r in R]; L, note = F.grow(tempfile.mkdtemp(), ["c", "d"], "论文题目", 1, 9); F.run = rn; ok("定位后同编号的并成一条", len(L) == 1 and L[0]["cited"] == 2)
M.nap = nap_; F.refs, F.pubmed, F.load, M.journals, F.csl = rf, pm, JS, j_, real
ok("登记表齐全", len(F.load(F.JF, [])) >= 40 and all(j["issn"] and j["pat"] and j["freq"] for j in F.load(F.JF, [])) and len(F.SURN) > 400)
print(f"从引文找文献：通过 {N[1]}/{sum(N)}"); sys.exit(N[0] > 0)

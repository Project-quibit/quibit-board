#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""多语种文献脚本自测：离线，几秒。考文字处理、去重、导出文件解析、题名核对、拒绝时不绕过。"""
import io, json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import multilang as M, review as R
sys.stdout.reconfigure(encoding="utf-8"); N = [0, 0]
def ok(n, c): N[c := bool(c)] += 1; c or print("失败", n)
z = lambda **k: dict(M.rec(**k), src=k.get("src", "甲"), query=k.get("query", 1))
# 文字
ok("全角半角与书名号", M.norm("《ＢＭＩ 儿童》：研究") == M.norm("bmi儿童研究")); ok("土耳其文 İ ı", M.norm("MİYOPİ SIKLIĞI") == M.norm("miyopi sıklığı") and M.norm("Çocukluk çağında IŞIK") == M.norm("çocukluk çağında ışık"))
ok("日文浊点不丢", M.norm("ガス") != M.norm("カス")); ok("韩文西里尔阿拉伯不被删空", all(M.norm(t) for t in ("근시와 수면", "Близорукость и сон", "نزدیک‌بینی و خواب"))); ok("法文重音", M.norm("Durée de l’éclairage") == M.norm("DUREE DE L'ECLAIRAGE"))
ok("语种代码", [M.lang(c) for c in ("chi/zho", "esl/spa", "TUR", "中文", "pt-BR", "und")] == ["zh", "es", "tr", "zh", "pt", ""]); ok("按文字判语种", [M.script(t) for t in ("近视眼", "喘息と注意", "천식", "астма", "asma")] == ["zh", "ja", "ko", "ru", ""])
# 去重
T = "儿童屈光不正性近视眼与睡眠关系的病例对照研究"; E = "Case-control study of myopia and sleep in children"
ok("不足 20 字的中文题名能并", len(M.merge([z(title=T, year=2014), z(title=T + "。", year=2015, src="乙")])[0]) == 1); ok("太短的题名不并", len(M.merge([z(title="儿童近视眼", year=2014), z(title="儿童近视眼", year=2014)])[0]) == 2)
O, m, a = M.merge([z(title=E, year=2014, issn="1008-6579", vol=22, issue=7, page="699-701"), z(title=T, year=2014, issn="10086579", vol=22, issue=7, page="699", src="乙")]); ok("中英文条目按刊卷期页并，题名留原文", len(O) == 1 and O[0]["title"] == T and E in O[0]["alt"] and O[0]["lang"] == "zh")
O, m, a = M.merge([z(title="甲病的临床观察与护理研究", year=2014, issn="1008-6579", vol=22, issue=7, page="699"), z(title="乙药治疗高血压三十例分析", year=2014, issn="1008-6579", vol=22, issue=7, page="699")]); ok("同页两篇不同题名不并，提示核对", len(O) == 2 and a)
O, m, a = M.merge([z(title=T, year=2014, doi="10.1/a"), z(title=T, year=2014, doi="10.1/b")]); ok("DOI 不同不并，提示核对", len(O) == 2 and a); O, m, a = M.merge([z(title=T, year=2014, vol=1, page=5), z(title=T, year=2014, vol=2, page=9)]); ok("题名同、卷页不同不并", len(O) == 2 and a)
ok("经译名间接并", len(M.merge([z(title=T, alt=E, year=2014), z(title=E, year=2014, src="乙")])[0]) == 1)
q = lambda **k: dict(dict(pmid="", doi="", title="", year="2014", abstract="", type="", src="x", qn=1), **k); O, m = R.dedupe([q(title=T), q(title=T, src="y", qn=2)]); ok("系统综述去重认中文短题名，检索式编号不丢", len(O) == 1 and O[0]["qs"] == {1, 2}); ok("系统综述去重认译名", len(R.dedupe([q(title=E, alt=T), q(title=T, src="y")])[0]) == 1); ok("韩文不同题名不因被删空而并", len(R.dedupe([q(title="천식 아동의 주의력결핍 과잉행동장애 유병률 연구"), q(title="청소년의 알레르기 비염과 우울증의 관련성 분석")])[0]) == 2)
# 人工导出
F = {"RIS": f"TY  - JOUR\nTI  - {T}\nTT  - {E}\nAU  - 钱兴国\nAU  - 曾小周\nPY  - 2014/07/01\nJO  - 中国儿童保健杂志\nVL  - 22\nIS  - 7\nSP  - 699\nDO  - 10.11852/ZGETBJZZ2014-22-07-10\nER  - \n\nTY  - JOUR\nTI  - 第二篇\nPY  - 2015\nER  - \n",
     "EndNote": f"%0 Journal Article\n%A 钱兴国\n%A 曾小周\n%T {T}\n%J 中国儿童保健杂志\n%D 2014\n%V 22\n%N 07\n%P 699-701\n%@ 1008-6579\n%X 目的 探讨关系。\n\n%0 Journal Article\n%T 第二篇\n%D 2015\n",
     "Refworks": f"RT Journal Article\nSR 1\nA1 钱兴国\nA1 曾小周\nT1 {T}\nJF 中国儿童保健杂志\nYR 2014\nVO 22\nIS 07\nOP 699-701\nSN 1008-6579\nDS CNKI\n\nRT Journal Article\nT1 第二篇\nYR 2015\n",
     "NoteExpress": f"{{Reference Type}}: Journal Article\n{{Title}}: {T}\n{{Author}}: 钱兴国\n{{Author}}: 曾小周\n{{Journal}}: 中国儿童保健杂志\n{{Year}}: 2014\n{{Volume}}: 22\n{{Issue}}: 7\n{{Pages}}: 699-701\n\n{{Reference Type}}: Journal Article\n{{Title}}: 第二篇\n{{Year}}: 2015\n",
     "NBIB": f"PMID- 1\nTI  - {E} and its association with\n      allergic disease\nTT  - {T}\nFAU - Qian, X\nAU  - Qian X\nAU  - Zeng X\nDP  - 2014 Jul\nLID - 10.1/x [doi]\n\nPMID- 2\nTI  - Second\nDP  - 2015\n",
     "BibTeX": f"@article{{钱兴国:699,\nauthor = {{钱兴国 and 曾小周}},\ntitle = {{{T}}},\njournal = {{中国儿童保健杂志}},\nyear = {{2014}},\nvolume = {{22}}\n}}\n@article{{b, title = {{{{Le d{{\\'e}}ficit}}}}, YEAR = {{2015}} }}\n"}
for k, s in F.items(): f, X = M.parse(s); ok("解析 " + k, f == k and len(X) == 2 and T in (X[0]["title"], X[0]["alt"]) and X[0]["year"] == "2014" and X[0]["authors"].count(";") == 1 and X[1]["year"] == "2015")
ok("NBIB 折行接上", "allergic disease" in M.parse(F["NBIB"])[1][0]["title"]); ok("BibTeX 重音还原", M.parse(F["BibTeX"])[1][1]["title"] == "Le déficit"); ok("RIS 的 DOI", M.parse(F["RIS"])[1][0]["doi"] == "10.11852/zgetbjzz2014-22-07-10")
ok("GB18030 与 UTF-16", all(T in M.decode(F["EndNote"].encode(c)) for c in ("gb18030", "utf-16", "utf-8-sig")))
try: M.parse("<html>登录</html>"); ok("网页当导出文件要拒绝", 0)
except AssertionError: ok("网页当导出文件要拒绝", 1)
D = tempfile.mkdtemp(); E_ = os.path.join(D, "exports"); os.makedirs(E_); w = lambda n, s: open(os.path.join(E_, n), "wb").write(s.encode("gb18030")); w("第3式_知网_命中9_20261227_1.txt", F["EndNote"]); w("第3式_知网_命中9_20261227_2.txt", F["Refworks"]); w("第13式_知网.txt", F["RIS"])
x = M.exports(E_, 3, "知网"); ok("按文件名认检索式、命中数、日期", len(x[0]) == 2 and x[1:] == (9, "20261227")); n, X, h = R.ask(dict(db="知网", q="x"), 3, D); ok("人工导出进检索留档，命中数取页面的", n == 9 and len(X) == 4 and "人工导出" in h)
try: R.ask(dict(db="万方", q="x"), 4, D); ok("没导出就算没查成", 0)
except OSError as e: ok("没导出就算没查成", "第4式_万方" in str(e))
ok("少导了要提示", "只有 2 条" in M.imported(os.path.join(E_, "第13式_知网.txt"), 5)[2])
# 期刊官网
ok("期刊官网语句左结合、不发且", M.jsql(["甲", "乙"]) == "(((((((甲[Title]) OR 甲[Keyword]) OR 甲[Abstract]) OR 乙[Title]) OR 乙[Keyword]) OR 乙[Abstract]) AND 1[Journal])"); ok("分组", M.groups('(甲 OR "乙 丙") AND 丁') == [["甲", "乙 丙"], ["丁"]])
try: M.groups("((甲 AND 乙) OR 丙)"); ok("嵌套写法拒绝", 0)
except AssertionError: ok("嵌套写法拒绝", 1)
A1 = '<li id="art732" class="x"><div class="j-title-1"><a href="https://a.cn/CN/Y2012/V20/I7/654" target="_blank">维汉近视障碍儿童比较</a></div><div class="j-author">武晓宁,宋敏</div><span class="j-volumn"> 中国儿童保健杂志. 2012, 20(7): 654-656. </span></li>'; A2 = '<DIV id=art18 class=x><a href="https://b.cn/CN/10.1000/j.x.22-245" class="txt_biaoti">诱导干细胞进展</a><span class="abs_zuozhe_cn">田智琛, 尹晓娟</span> <span class="abs_njq"> 遗传 &nbsp;&nbsp; 2023, 45 (<strong>1</strong>): 42-51. </span></DIV>'
x = M.jparse("共找到 <span>1</span> 条结果 " + A1); ok("新版式、没有 DOI 的旧文", x[0] == 1 and (x[1][0]["vol"], x[1][0]["issue"], x[1][0]["page"], x[1][0]["journal"], x[1][0]["authors"]) == ("20", "7", "654-656", "中国儿童保健杂志", "武晓宁; 宋敏")); x = M.jparse(A2); ok("旧版式", x[0] == 1 and x[1][0]["doi"] == "10.1000/j.x.22-245" and x[1][0]["vol"] == "45")
ok("零篇与认不出分开", M.jparse("没有找到与条件相符合相关的文章") == (0, []) and M.jparse("<html>改版了</html>") is None)
try: M.jparse("共 2 条" + A1 + '<li id="art9">坏了</li>'); ok("认不全就报错", 0)
except OSError: ok("认不全就报错", 1)
g_, a_, j_ = M.get, M.allowed, M.journals; M.journals = lambda: [dict(name="甲刊", base="https://a.cn")]; M.get = lambda *a, **k: "共 1 条" + A1; M.allowed = lambda *a: False
try: M.q_cnj("近视", 9); ok("规则不许就不查", 0)
except OSError as e: ok("规则不许就不查", "不许" in str(e))
M.allowed = lambda *a: True; ok("其余条件在本机筛", M.q_cnj("近视 AND 睡眠", 9) == (0, []) and len(M.q_cnj("近视 AND (睡眠 OR 维汉)", 9)[1]) == 1); M.get, M.allowed, M.journals = g_, a_, j_
# 国家科技期刊平台
j0 = M.J; L_ = dict(title=dict(zh=T, en=E), publication=dict(name=dict(zh="中国儿童保健杂志"), year=2014, volume="22", issue="7", page="P.699-701,3", issn="1008-6579"), abstract=dict(raw="目的 探讨睡眠。"), creators=[dict(name="钱兴国"), dict(name="曾小周")], url=dict(doi=None), identifier=dict(uniqueId="01")); U_ = []; M.J = lambda u, **k: U_.append(u) or dict(result=dict(searchResult=dict(total=1, list=[L_])))
n, X = M.q_nap("(近视 OR 屈光不正) AND 睡眠", 9); ok("国家科技期刊平台：字段、起止页、全部作者", n == 1 and (X[0]["page"], X[0]["authors"], X[0]["alt"], X[0]["vol"]) == ("699-701", "钱兴国; 曾小周", E, "22")); ok("且条件不发给平台，在本机筛", "and" not in M.urllib.parse.unquote(U_[0]).split("&q=")[1].lower().split() and M.q_nap("近视 AND 骨折", 9) == (0, []))
U_.clear(); M.J = lambda u, **k: U_.append(u) or dict(result=dict(searchResult=dict(total=5000, list=[L_] if "size=1&" in u else []))); M.q_nap("近视 AND 睡眠", 9); V_ = [M.urllib.parse.unquote(u) for u in U_ if "size=1&" not in u]; ok("命中太多时两两组合，且和或不混写", len(V_) == 9 and all(" and " in v and " or " not in v for v in V_) and "没读完" in M.q_nap.note); M.J = j0
# 引文文件
r = M.rec(title=T, doi="10.11852/zgetbjzz2014-22-07-10"); ok("题名相符才收", M.same(F["RIS"], r) == "" and M.same(F["RIS"], dict(r, title="完全无关的另一篇论文题名")) != ""); ok("网页不当引文", M.same("<html>404</html>", r) != "")
ok("只有英文题名时改核 DOI", M.same(f"TY  - JOUR\nTI  - {E}\nDO  - 10.11852/zgetbjzz2014-22-07-10\nER  - ", r) == "" and M.same(f"TY  - JOUR\nTI  - {E}\nDO  - 10.9/other\nER  - ", r) != "")
G = M.get; C = []
def fake(u, *a, **k): C.append(u); raise M.Refused("测试站 拒绝访问（HTTP 403）")
M.get = fake; f, b, s, y = M.cite1(r, {"10.11852/zgetbjzz": "https://a.cn"}); ok("被拒就留空并写原因", not f and not b and "403" in y); ok("被拒后不换花样重试", len(C) == len(set(C)) <= 3); M.get = G
ok("检索式拆分", M.split_or('("甲" OR "乙") AND (丙 OR 丁)') == ['"甲" AND 丙', '"甲" AND 丁', '"乙" AND 丙', '"乙" AND 丁'] and M.split_or("甲 AND 乙") == [])
os.environ["OPENALEX_KEY"] = "bad key\n"; ok("格式不对的密钥不用", M.openalex_key() == ""); ok("禁止抓取的库不在程序来源里", not set(M.MANUAL) & set(M.AUTO) and {"知网", "万方", "维普", "SinoMed", "KCI"} <= set(M.MANUAL)); ok("每个程序来源都有说明", [a[0] for a in M.ABOUT] == list(M.AUTO))
print(f"多语种文献：通过 {N[1]}/{sum(N)}"); sys.exit(N[0] > 0)

# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""学术板 skill 的脚本（KT-11 至 KT-13）：立体方向、期刊影响力、稿件。文献全是编的，不联网。"""

import json
import math
import os
import random
import re
import shutil
import subprocess
import sys

import pytest

pytest.importorskip("scipy")
from helpers import ROOT

SK = os.path.join(ROOT, "skill", "thesis-board")
ENV = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")


def script(name, *a, ok=True):
    r = subprocess.run([sys.executable, os.path.join(SK, "scripts", name), *map(str, a)], capture_output=True, text=True, encoding="utf-8", env=ENV)
    assert (r.returncode == 0) is ok, r.stdout + r.stderr
    return r.stdout + r.stderr


def read(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def write(p, d):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)


def view(root):
    with open(os.path.join(root, "研究白板.html"), encoding="utf-8") as f:
        return json.loads(re.search(r'<script id="db" type="application/json">(.*?)</script>', f.read(), re.S)[1])


def make(root, n=60):
    """示例课题加一棵编的三层文献树。题名都写明设计，没有 PubMed 编号，所以分类时不联网。"""
    root = str(root)
    shutil.copytree(os.path.join(SK, "assets", "example"), root)
    P = read(os.path.join(root, "board", "propositions.json"))
    ids = [c["id"] for c in P["chains"] + P["cross"]]
    write(os.path.join(root, "board", "counts.json"), {i: {"topic": 90, "method": 30, "aspect": 5} for i in ids})
    rnd, refs = random.Random(3), list(dict.fromkeys(c["ref"] for c in P["chains"]))
    W = [(f"W{i}", 0, s) for i, s in enumerate(refs)]
    edges = []
    for i in range(len(refs), n):
        up = rnd.choice([w for w in W if w[1] < 3])
        W.append((f"W{i}", up[1] + 1, ""))
        edges.append((up[0], f"W{i}"))
    lit = os.path.join(root, "literature")
    os.makedirs(lit)
    with open(os.path.join(lit, "papers.tsv"), "w", encoding="utf-8") as f, open(os.path.join(lit, "works.jsonl"), "w", encoding="utf-8") as g:
        f.write("id level seed stop year author title journal doi pmid cited n_refs type stats".replace(" ", "\t") + "\n")
        for w, l, s in W:
            t = f"Sleep and myopia: a {rnd.choice(['cohort', 'cross-sectional survey', 'randomized trial'])} {w}"
            f.write("\t".join(map(str, [w, l, s, "无引文记录" if l == 3 else "继续", 2005 + l, "Ann Lee", t, "J", f"https://doi.org/10.1/{w}", "", 3, 9, "article", ""])) + "\n")
            g.write(json.dumps(dict(id=w, title=t, abstract="", pmid="", type="article")) + "\n")
    with open(os.path.join(lit, "edges.tsv"), "w", encoding="utf-8") as f:
        f.write("citing\tcited\n" + "".join(f"{a}\t{b}\n" for a, b in edges))
    script("citation_tree.py", root)
    return root


def add_impact(root):
    f = os.path.join(root, "board", "citations.json")
    D = read(f)
    D["imp"] = {i: [1.2, 3.4, 5.6, 8.8, 31.6][k % 5] for k, i in enumerate(sorted(D["nodes"])) if k % 7}
    D["impDate"] = "2026-12-24"
    write(f, D)
    return D["imp"]


def add_papers(root, **kw):
    os.makedirs(os.path.join(root, "稿件"), exist_ok=True)
    open(os.path.join(root, "稿件", "K.docx"), "w").close()
    f = os.path.join(root, "board", "config.json")
    C = read(f)
    C["papers"] = [{"id": "K", "label": "时长", "title": "睡眠时长<b>", "chain": "A1", "note": "一句说明", "files": [["正文", "稿件/K.docx"]],
                    "refs": ["doi:10.1/W0", "doi:10.1/W9", "DOI:10.1/w20", "pmid:999"], **kw}, {"id": "N2", "label": "跨组", "title": "二", "chain": "X1"}]
    write(f, C)


def test_directions_impact_papers(tmp_path):
    root = make(tmp_path / "课题")
    imp = add_impact(root)
    add_papers(root)
    script("build_board.py", root)
    d = view(root)
    chains = {k[:-1] for k in d["nodes"] if k[0] != "R"}
    for s in ("sphere", "fan"):
        assert set(d["dirs"][s]) == chains
        assert all(abs(math.hypot(*v) - 1) < 1e-3 for v in d["dirs"][s].values())
        assert len({tuple(v) for v in d["dirs"][s].values()}) == len(chains)
    K = d["meta"]["papers"][0]
    assert K["n"] == 4 and K["ids"] == ["W0", "W20", "W9"] and d["meta"]["papers"][1]["n"] == 0
    dirs = d["dirs"]
    script("citation_tree.py", root)                                 # 重排文献树不丢影响力，方向不跳
    script("build_board.py", root)
    d = view(root)
    assert d["citations"]["imp"] == imp and d["citations"]["impDate"] == "2026-12-24" and d["dirs"] == dirs


def test_bad_papers_are_refused(tmp_path):
    root = make(tmp_path / "课题", 12)
    for kw in (dict(id="N2"), dict(id="<b>"), dict(chain="Z9"), dict(title=""), dict(refs=["26031352"]), dict(files=[["x", "../x"]]), dict(files=[["x", "稿件/没有.docx"]])):
        add_papers(root, **kw)
        assert "稿件" in script("build_board.py", root, ok=False)
        assert not os.path.exists(os.path.join(root, "研究白板.html"))


def test_impact_keeps_only_journals_with_a_value():
    sys.path.insert(0, os.path.join(SK, "scripts"))
    try:
        from journal_impact import impact
    finally:
        sys.path.pop(0)
    U = "https://openalex.org/"
    asked = []

    def fake(path, ids, sel):
        asked.append((path, sorted(ids)))
        if path == "works":
            return [{"id": U + w, "primary_location": {"source": {"id": U + s}} if s else None} for w, s in (("W1", "S1"), ("W2", "S2"), ("W3", "S3"), ("W4", ""))]
        return [{"id": U + s, "type": t, "summary_stats": {"2yr_mean_citedness": v}} for s, t, v in (("S1", "journal", 3.456), ("S2", "repository", 9), ("S3", "journal", 0))]
    assert impact(["W1", "W2", "W3", "W4", "W5"], fake) == {"W1": 3.46}
    assert asked[1] == ("sources", ["S1", "S2", "S3"])


@pytest.mark.skipif(sys.platform != "win32" and not shutil.which("google-chrome") and not shutil.which("chromium"), reason="没有浏览器")
def test_page_in_browser(tmp_path):
    root = make(tmp_path / "课题")
    add_impact(root)
    add_papers(root)
    script("build_board.py", root)
    out = script("render_check.py", root, os.environ.get("PB_SHOTS") or tmp_path / "shots")
    assert "失败" not in out and all(x in out for x in ("通过 立体命题图", "通过 立体文献树", "通过 按年份排", "通过 前后几跳", "通过 稿件按钮")), out
    # 旧白板没有方向、影响力和稿件，也要能打开
    f = os.path.join(root, "研究白板.html")
    with open(f, encoding="utf-8") as h:
        t = h.read()
    d = view(root)
    del d["dirs"], d["citations"]["imp"], d["citations"]["impDate"], d["meta"]["papers"]
    raw = json.dumps(d, ensure_ascii=False).replace("</", "<\\/")
    t = re.sub(r'(<script id="db" type="application/json">).*?(</script>)', lambda m: m[1] + raw + m[2], t, flags=re.S)
    probe = """let r_=[];try{r_.push($('swap').hidden);$('tree').click();r_.push($('swap').hidden,byType);$('types').click();$('swap').click();treePick(TK[0]);treeReset();$('tree').click();r_.push(__v3.state().on3,treeOn,$('swap').hidden)}catch(e){r_=['错误 '+e.message]}document.documentElement.innerHTML='<body><pre id=o></pre></body>';document.getElementById('o').textContent=JSON.stringify(r_);"""
    i = t.rindex("</script>")
    with open(f, "w", encoding="utf-8") as h:
        h.write(t[:i] + "\n" + probe + t[i:])
    exe = next((p for p in (os.environ.get("BROWSER_EXE"), r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe", shutil.which("google-chrome"), shutil.which("chromium")) if p and os.path.exists(p)), None)
    o = subprocess.run([exe, "--headless=new", "--disable-gpu", f"--user-data-dir={tmp_path / 'u'}", "--virtual-time-budget=5000", "--dump-dom", "file:///" + f.replace("\\", "/")], capture_output=True, timeout=100).stdout.decode("utf-8", "replace")
    assert json.loads(re.search(r"<pre[^>]*>(.*?)</pre>", o, re.S)[1]) == [True, False, True, False, False, True]

"""学术板 skill 的研究流程（KT-17）：自测脚本逐个跑，都不联网；循环示例整套跑通；说明里提到的文件都在。"""
import glob, os, re, shutil, subprocess, sys

import pytest

SK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skill", "thesis-board")
SELF = sorted(glob.glob(os.path.join(SK, "scripts", "*_selftest.py"))) + [os.path.join(SK, "drivers", "selftest.py")]


def run(*a, cwd=None, ok=True):
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1", EVOLVE_CHILD="1")   # 不在自测里再套跑一遍全部自测
    r = subprocess.run([sys.executable, *map(str, a)], capture_output=True, text=True, encoding="utf-8", env=env, cwd=cwd, timeout=100)
    assert (r.returncode == 0) is ok, (r.stdout + r.stderr)[-3000:]
    return r.stdout + r.stderr


def text(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


@pytest.mark.parametrize("p", SELF, ids=lambda p: os.path.basename(p))
def test_selftest(p, tmp_path):
    out = run(p, cwd=tmp_path)
    a, b = re.findall(r"通过 (\d+)/(\d+)", out)[-1]
    assert a == b and "失败" not in out


def test_tool_change_must_pass_exams(tmp_path):
    """改坏的脚本换不进去，改对的能换。在副本里做，只留一份考题。"""
    d = tmp_path / "skill"
    shutil.copytree(SK, d, ignore=shutil.ignore_patterns("__pycache__", "_versions", "drivers"))
    for f in glob.glob(str(d / "scripts" / "*_selftest.py")):
        if "suite" not in f:
            os.remove(f)
    cur, new = d / "scripts" / "conflict.py", tmp_path / "new.py"
    s = text(cur)
    new.write_text(s.replace("if p >= .05:", "if False:"), encoding="utf-8")
    assert "不替换" in run(d / "scripts" / "evolve.py", "tool", "conflict.py", new, "--why", "试错", ok=False) and text(cur) == s
    new.write_text(s + "# 只加一行注释\n", encoding="utf-8")
    assert "已替换" in run(d / "scripts" / "evolve.py", "tool", "conflict.py", new, "--why", "试换") and text(cur) != s
    run(d / "scripts" / "evolve.py", "back", "conflict.py")
    assert text(cur) == s


def test_loop_example(tmp_path):
    ex, loop = os.path.join(SK, "assets", "循环示例"), os.path.join(SK, "scripts", "loop.py")
    for d in ("board", "方案", "results"):
        os.makedirs(tmp_path / d)
    md = shutil.copy(os.path.join(ex, "第1轮_A1.md"), tmp_path / "方案")
    run(os.path.join(ex, "造数据.py"), tmp_path / "data")
    run(loop, "init", tmp_path, "--rounds", 6, "--spend", "递减")
    run(loop, "add", tmp_path, os.path.join(ex, "候选.json"))
    run(loop, "lock", tmp_path, md)
    for q in "甲乙":
        run(os.path.join(ex, q + "_analyze.py"), md, tmp_path / "data", tmp_path / "results" / f"A1_{q}.tsv")
    assert run(loop, "judge", tmp_path, "A1").startswith("支持")


def test_docs_point_to_real_files():
    docs = [os.path.join(SK, "SKILL.md"), *glob.glob(os.path.join(SK, "references", "*.md"))]
    for p in docs:
        for f in re.findall(r"(?:scripts|drivers|assets|references)/[\w./-]+\.(?:py|md|tsv|json|html)", text(p)):
            if "合并线索" not in f:
                assert os.path.exists(os.path.join(SK, f)), (os.path.basename(p), f)
    s = text(docs[0])
    assert re.search(r"\nname: 学术板\s", s) and len(re.search(r"\ndescription: (.*)", s)[1]) <= 1024
    for f in glob.glob(os.path.join(SK, "references", "*.md")):      # 每份说明都能从 SKILL.md 或另一份说明找到
        assert any(os.path.basename(f) in text(p) for p in docs if p != f), f


def test_no_local_paths_or_old_name():
    for p in glob.glob(os.path.join(SK, "**", "*"), recursive=True):
        if os.path.isfile(p) and p.endswith((".py", ".md", ".html", ".json", ".R", ".js", ".java", ".tsv")):
            assert not re.search(r"[D-Z]:[/\\](?:research|project)|C:[/\\]Users|开题学术板", text(p)), p

# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""PB-95 / PBS-37：上传到服务器的代码只做静态分析，服务器端代码里不能出现运行代码的调用。"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BAD_MODULES = {"subprocess", "runpy", "importlib", "pickle", "marshal", "ctypes", "code", "codeop", "shelve"}
BAD_CALLS = {"exec", "eval", "compile", "__import__", "execfile"}
BAD_OS = {"system", "popen", "execv", "execve", "execl", "execle", "execlp", "execlpe", "execvp", "execvpe",
          "spawnl", "spawnle", "spawnlp", "spawnlpe", "spawnv", "spawnve", "spawnvp", "spawnvpe", "startfile",
          "posix_spawn", "posix_spawnp"}
CLIENT_ONLY = {"probe.py"}   # pb probe 在操作员本机跑本机工作树里的脚本


def server_files():
    yield from sorted((ROOT / "pbserver").glob("*.py"))
    yield from (p for p in sorted((ROOT / "pbcore").glob("*.py")) if p.name not in CLIENT_ONLY)


def offences(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out += [a.name for a in n.names if a.name.split(".")[0] in BAD_MODULES or a.name == "pbcore.probe"]
        elif isinstance(n, ast.ImportFrom):
            mod = n.module or ""
            if mod.split(".")[0] in BAD_MODULES or mod == "pbcore.probe" or (mod == "pbcore" and any(a.name == "probe" for a in n.names)):
                out.append(mod)
            if mod == "os":
                out += [f"os.{a.name}" for a in n.names if a.name in BAD_OS]
        elif isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Name) and f.id in BAD_CALLS:
                out.append(f.id)
            if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "os" and f.attr in BAD_OS:
                out.append(f"os.{f.attr}")
    return [f"{path.relative_to(ROOT).as_posix()}:{x}" for x in out]


def test_server_never_runs_uploaded_code():
    bad = [x for p in server_files() for x in offences(p)]
    assert not bad, bad


def test_guard_catches_examples(tmp_path):
    p = tmp_path / "x.py"
    p.write_text("import subprocess\nfrom os import system\neval('1')\nimport os\nos.popen('x')\nfrom pbcore import probe\n",
                 encoding="utf-8")
    global ROOT
    old, ROOT = ROOT, tmp_path
    try:
        got = offences(p)
    finally:
        ROOT = old
    assert sorted(got) == sorted(["x.py:subprocess", "x.py:os.system", "x.py:pbcore", "x.py:eval", "x.py:os.popen"]), got

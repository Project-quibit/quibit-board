# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""PB-94 / PBD-33：待推送检查只读本机。"""

import json
import os
import subprocess

from pb import pushhint


def g(cwd, *a):
    subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a],
                   check=True, capture_output=True)


def make(tmp_path):
    bare = tmp_path / "remote.git"
    g(tmp_path, "init", "-q", "--bare", str(bare))
    w = tmp_path / "w"
    g(tmp_path, "init", "-q", "-b", "main", str(w))
    (w / "a.txt").write_text("1\n")
    g(w, "add", "a.txt")
    g(w, "commit", "-qm", "one")
    g(w, "remote", "add", "origin", "https://huggingface.co/datasets/x/y")
    g(w, "remote", "set-url", "origin", str(bare))
    return w, bare


def test_kinds():
    assert pushhint.kind_of("https://huggingface.co/datasets/a/b") == "huggingface"
    assert pushhint.kind_of("git@github.com:a/b.git") == "github"
    assert pushhint.kind_of("hf:datasets/a/b") == "huggingface"
    assert pushhint.kind_of("/srv/x.git") == "other"


def test_ahead_dirty_and_clean(tmp_path):
    w, bare = make(tmp_path)
    pb_dir = w / ".git" / "pb"
    pb_dir.mkdir()
    r = pushhint.check(str(w), str(pb_dir))
    assert r["remotes"][0]["unpushed"] == 1 and r["pending"]     # 没设上游：还没推过
    g(w, "push", "-q", "-u", "origin", "main")
    r = pushhint.check(str(w), str(pb_dir))
    assert not r["pending"] and r["line"] == "待推送：都已推送"
    (w / "a.txt").write_text("2\n")
    g(w, "commit", "-qam", "two")
    (w / "b.txt").write_text("x")
    r = pushhint.check(str(w), str(pb_dir))
    assert r["remotes"][0]["ahead"] == 1 and r["dirty"] == 1
    assert "领先 origin" in r["line"] and "1 个文件没提交" in r["line"]


def test_upstream_local_changes(tmp_path):
    w, _ = make(tmp_path)
    pb_dir = w / ".git" / "pb"
    pb_dir.mkdir()
    d = w / "assets"
    d.mkdir()
    f = d / "m.bin"
    f.write_bytes(b"abc")
    st = f.stat()
    man = {"site": {"into": "", "files": {}},
           "hf:datasets/o/n": {"into": "assets", "files": {"m.bin": ["x", "x", st.st_size, st.st_mtime_ns]}}}
    (pb_dir / "upstream.json").write_text(json.dumps(man), encoding="utf-8")
    r = pushhint.check(str(w), str(pb_dir))
    assert [u["changed"] for u in r["upstreams"]] == [0]
    f.write_bytes(b"abcd")
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))
    r = pushhint.check(str(w), str(pb_dir))
    assert r["upstreams"][0]["changed"] == 1 and r["upstreams"][0]["kind"] == "huggingface"
    assert "上游 hf:datasets/o/n 本地改了 1 个文件" in r["line"]


def test_no_remote(tmp_path):
    w = tmp_path / "w"
    g(tmp_path, "init", "-q", str(w))
    r = pushhint.check(str(w), str(w / ".git" / "pb"))
    assert r["line"] == "待推送：本仓没有配置远程" and not r["pending"]

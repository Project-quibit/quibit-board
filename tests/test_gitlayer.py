# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

import hashlib
import os
import subprocess

import pytest

from pbcore import cbor, objects as O
from pb import stepcap
from pb.chain import Chain
from pb.gitlayer import Git, blob_id


def sh(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          check=True, stdout=subprocess.PIPE).stdout.decode()


def mkrepo(path):
    path.mkdir(parents=True, exist_ok=True)
    sh(path, "init", "-q", "-b", "main")
    (path / "a.txt").write_text("one\ntwo\nthree\n", encoding="utf-8")
    (path / "src").mkdir()
    (path / "src" / "m.py").write_text("print(1)\n", encoding="utf-8")
    (path / ".gitignore").write_text("*.log\n", encoding="utf-8")
    sh(path, "add", "-A")
    sh(path, "commit", "-q", "-m", "init")
    return path


def user_state(repo):
    idx = os.path.join(repo, ".git", "index")
    return {
        "head": sh(repo, "rev-parse", "HEAD").strip(),
        "branch": sh(repo, "symbolic-ref", "HEAD").strip(),
        "index": hashlib.sha256(open(idx, "rb").read()).hexdigest(),
        "staged": sh(repo, "diff", "--cached", "--name-only"),
        "refs": sh(repo, "for-each-ref", "--format=%(refname)", "refs/heads", "refs/tags"),
    }


def test_blob_id_matches_git(tmp_path):
    repo = mkrepo(tmp_path / "r")
    g = Git(str(repo))
    oid = g.write_blob(b"hello\n")
    assert oid == blob_id(b"hello\n")
    assert sh(repo, "cat-file", "-p", oid) == "hello\n"
    assert g.hash_file("a.txt") == sh(repo, "hash-object", "a.txt").strip()
    g.close()


def test_line_counts():
    assert stepcap.line_counts(b"a\nb\nc\n", b"a\nB\nc\nd\n") == {"add": 1, "del": 0, "mod": 1, "bin": False}
    assert stepcap.line_counts(None, b"x\ny\n")["add"] == 2
    assert stepcap.line_counts(b"x\n", None)["del"] == 1
    assert stepcap.line_counts(b"\0bin", b"\0bin2")["bin"]


def test_shadow_chain_outbox_notes_and_user_state(tmp_path):
    repo = mkrepo(tmp_path / "r")
    before = user_state(repo)
    priv = O.Ed25519PrivateKey.generate()
    pub = O.pub_bytes(priv)
    mid = O.machine_id_from_pub(pub)
    g = Git(str(repo))
    ch = Chain(g, "reg1", mid, priv)
    assert ch.mseq == 0 and ch.outbox() == []

    # 第一步：改 a.txt、新增 src/n.py
    (repo / "a.txt").write_text("one\nTWO\nthree\nfour\n", encoding="utf-8")
    (repo / "src" / "n.py").write_text("x = 1\n", encoding="utf-8")
    files, entries, patches = stepcap.capture_files(g, ch.snap, ["a.txt", "src/n.py", "../evil", "/abs"],
                                                    with_patch=True)
    assert [f["path"] for f in files] == ["a.txt", "src/n.py"]
    a = files[0]
    assert a["op"] == "M" and a["mod"] == 1 and a["add"] == 1 and len(a["before"]) == 20
    assert files[1]["op"] == "A"
    ch.stage(entries)
    st = O.encode_step(stepcap.make_step("edit", "改 a，C:\\Users\\x\\a.txt", files, lane_seq=1))
    patch = stepcap.pack_patch(patches)
    e1, extra = ch.build([st], base_seq=0, patch=patch)
    assert extra is None and e1.mseq == 1
    cb = O.check_bundle(e1.meta_b, e1.sig, e1.steps, pub, patch=e1.patch)
    assert "Users" not in cb.step_objs[0]["intent"]
    assert set(stepcap.unpack_patch(e1.patch)) == {"a.txt", "src/n.py"}
    assert cb.meta["wip"] == sh(repo, "rev-parse", e1.commit + "^{tree}").strip()
    assert sh(repo, "show", f"{e1.commit}:a.txt").replace("\r\n", "\n").startswith("one\nTWO")
    # blob ID 与 git add 一致（经过 autocrlf 等过滤）
    assert a["after"].hex() == sh(repo, "hash-object", "a.txt").strip()

    # 发件箱恢复：新开一个 Chain 对象（模拟重启）
    ch2 = Chain(g, "reg1", mid, priv)
    assert ch2.mseq == 1 and ch2.prev == e1.bid
    ob = ch2.outbox()
    assert [x.mseq for x in ob] == [1] and ob[0].steps == e1.steps and ob[0].patch == e1.patch
    ch2.mark_acked(e1.commit)
    assert ch2.outbox() == []

    # 再来两批，然后限流退回第 3 批
    for i in (2, 3):
        (repo / "a.txt").write_text(f"v{i}\n", encoding="utf-8")
        files, entries, _ = stepcap.capture_files(g, ch2.snap, ["a.txt"])
        ch2.stage(entries)
        ch2.build([O.encode_step(stepcap.make_step("edit", f"第{i}步", files, lane_seq=i))], base_seq=0)
    assert [x.mseq for x in ch2.outbox()] == [2, 3]
    back = ch2.rewind(3)
    assert len(back) == 1 and ch2.mseq == 2
    e3, _ = ch2.build(back, base_seq=5)
    assert e3.mseq == 3 and cbor.loads(e3.meta_b)["base_seq"] == 5
    with pytest.raises(Exception):
        ch2.rewind(1)  # 已确认的不能改写

    # 未声明改动的全量扫描：排除正在声明的路径，遵守 .gitignore
    (repo / "src" / "m.py").write_text("print(2)\n", encoding="utf-8")
    (repo / "held.txt").write_text("wip\n", encoding="utf-8")
    (repo / "x.log").write_text("ignored\n", encoding="utf-8")
    e4, extra = ch2.build([], base_seq=5, scan_exclude=["held.txt"], undeclared_lane_seq=1)
    so = cbor.loads(extra)
    assert so["intent"] == "未声明改动" and [f["path"] for f in so["files"]] == ["src/m.py"]
    assert e4.mseq == 4

    # 用户自己的真实提交 → notes 挂批区间
    after = user_state(repo)
    assert after == before  # 影子操作全程没碰 HEAD、分支、用户 index
    sh(repo, "add", "a.txt")
    sh(repo, "commit", "-q", "-m", "user commit")
    head, links, last = ch2.link_commits(before["head"], 0)
    assert head == sh(repo, "rev-parse", "HEAD").strip()
    assert len(links) == 1 and links[0]["mseq_from"] == 1 and links[0]["mseq_to"] == 4 and last == 4
    assert g.notes_show(head) == f"pb reg1 {mid} mseq 1..4"
    assert links[0]["files"] == 1
    # 影子 ref 都在 refs/pb 下，用户分支没有多出来
    assert sh(repo, "for-each-ref", "--format=%(refname)", "refs/heads") == "refs/heads/main\n"
    g.close()


def _chain(repo):
    g = Git(str(repo))
    return g, Chain(g, "r1", "m1", O.Ed25519PrivateKey.generate())


def test_external_git_ops_not_counted_as_edits(tmp_path):
    """PBG-33-1：切分支带来的工作区变化对齐到新 HEAD，不算本人编辑；本人另外的改动照常算。"""
    repo = mkrepo(tmp_path / "r")
    sh(repo, "checkout", "-q", "-b", "feat")
    (repo / "a.txt").write_text("one\nTWO\nthree\n", encoding="utf-8")
    (repo / "new.py").write_text("x = 1\n", encoding="utf-8")
    sh(repo, "add", "-A"); sh(repo, "commit", "-q", "-m", "feat")
    sh(repo, "checkout", "-q", "main")
    g, ch = _chain(repo)
    old = g.head()
    sh(repo, "checkout", "-q", "feat")
    (repo / "src" / "m.py").write_text("print(2)\n", encoding="utf-8")   # 本人的改动
    op = ch.follow_head(old, g.head())
    assert op["op"] == "ff" and op["branch"] == "feat"
    e, extra = ch.build([], 0, scan_exclude=[])
    paths = {f["path"] for f in cbor.loads(extra)["files"]}
    assert paths == {"src/m.py"}
    # reset 回去：非快进的回退
    old = g.head()
    sh(repo, "checkout", "-q", "main")
    assert ch.follow_head(old, g.head())["op"] == "back"
    g.close()


def test_crlf_rename_mode_and_secret(tmp_path):
    repo = mkrepo(tmp_path / "r")
    sh(repo, "config", "core.autocrlf", "true")
    g, ch = _chain(repo)
    # PBG-33-2：只换了换行符，按 git 看到的内容没变，不出步
    (repo / "a.txt").write_bytes(b"one\r\ntwo\r\nthree\r\n")
    fl, _, _ = stepcap.capture_files(g, ch.snap, ["a.txt"])
    assert fl == []
    (repo / "a.txt").write_bytes(b"one\r\ntwo!\r\nthree\r\n")
    fl, _, _ = stepcap.capture_files(g, ch.snap, ["a.txt"])
    assert fl[0]["hunks"] == [[1, 2, 1, 2]]
    # PBG-33-4：改名按相似度识别
    os.rename(repo / "src" / "m.py", repo / "src" / "main.py")
    t1 = ch.tree
    g.shadow_add_all(ch.index, [])
    t2 = g.shadow_write_tree(ch.index)
    fl = stepcap.undeclared_files(g, t1, t2, ch.snap)
    r = [f for f in fl if f["op"] == "R"]
    assert r and r[0]["path"] == "src/main.py" and r[0]["from"] == "src/m.py"
    # PBG-33-9：补丁里有密钥就扣下
    from pb import secretscan
    out, flagged = secretscan.scrub_patches({"cfg.py": "+TOKEN = 'ghp_" + "a" * 36 + "'\n", "ok.py": "+x = 1\n",
                                             "deploy/.env": "+A=1\n"})
    assert set(flagged) == {"cfg.py", "deploy/.env"} and list(out) == ["ok.py"]
    g.close()


def test_codeowners_default_area():
    from pb import codeowners
    text = "# 注释\n*.js @web\n/src/net/ @alice @bob\ndocs/* @alice\n/build/ @ci\n"
    assert codeowners.owned_globs(text, {"@Alice"}) == ["src/net/**", "docs/*"]
    assert codeowners.owned_globs(text, {"@web"}) == ["**/*.js"]
    assert codeowners.owned_globs(text, {"@nobody"}) == []

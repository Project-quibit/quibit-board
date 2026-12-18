# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""PB-84：新覆盖旧，旧版留备份提交，可回滚。用本地仓模拟上游。"""

import os
import time

import pytest

from pb import upstream as U
from test_gitlayer import mkrepo, sh

NAME = "gh:o/res"


def make_upstream(tmp_path):
    up = tmp_path / "up"
    up.mkdir()
    sh(up, "init", "-q", "-b", "main")
    (up / "a.txt").write_text("A1\n", encoding="utf-8")
    (up / "d").mkdir()
    (up / "d" / "b.txt").write_text("B1\n", encoding="utf-8")
    (up / "gone.txt").write_text("G\n", encoding="utf-8")
    sh(up, "add", "-A"); sh(up, "commit", "-q", "-m", "1")
    return up


def factory(up, home):
    def f(canon, url):
        ad = U.GitAdapter(canon, url)
        ad.dir = home / "cache.git"
        ad.url = str(up)
        return ad
    return f


def commit(up, msg):
    sh(up, "add", "-A"); sh(up, "commit", "-q", "-m", msg)


def test_newer_wins_backup_and_rollback(tmp_path):
    up = make_upstream(tmp_path)
    repo = mkrepo(tmp_path / "proj")
    os.makedirs(repo / ".git" / "pb", exist_ok=True)
    f = factory(up, tmp_path)
    head0 = sh(repo, "rev-parse", "HEAD").strip()

    # 第一次：全部新增
    r = U.Sync(str(repo), NAME, "res", adapter_factory=f).sync()
    assert r["counts"]["add"] == 3 and (repo / "res" / "d" / "b.txt").read_text() == "B1\n"
    ref = U.Sync(str(repo), NAME, adapter_factory=f).ref
    b1 = sh(repo, "rev-parse", ref).strip()

    # 本地改 a，上游改 b、删 gone、加 c：b 覆盖、gone 删、c 加、a 本地较新保留
    time.sleep(1.1)
    (repo / "res" / "a.txt").write_text("A-local\n", encoding="utf-8")
    (up / "d" / "b.txt").write_text("B2\n", encoding="utf-8")
    (up / "gone.txt").unlink()
    (up / "c.txt").write_text("C\n", encoding="utf-8")
    commit(up, "2")
    s = U.Sync(str(repo), NAME, adapter_factory=f)
    p = s.plan()["_all"]
    assert p["overwrite"] == ["d/b.txt"] and p["add"] == ["c.txt"] and p["delete"] == ["gone.txt"]
    assert p["local_newer"] == ["a.txt"]
    r = U.Sync(str(repo), NAME, adapter_factory=f).sync()
    assert (repo / "res" / "d" / "b.txt").read_text() == "B2\n" and not (repo / "res" / "gone.txt").exists()
    assert (repo / "res" / "a.txt").read_text() == "A-local\n"
    b2 = r["backup"]
    assert sh(repo, "rev-parse", f"{b2}^").strip() == b1                    # 备份按父提交串起来
    assert sh(repo, "show", f"{b2}:res/d/b.txt").replace("\r\n", "\n") == "B1\n"                  # 旧版留着
    assert sh(repo, "rev-parse", "HEAD").strip() == head0                    # 不动用户的 HEAD

    # 两边都改：比时间，上游更新的赢
    (repo / "res" / "c.txt").write_text("C-local\n", encoding="utf-8")
    old = time.time() - 3600
    os.utime(repo / "res" / "c.txt", (old, old))
    (up / "c.txt").write_text("C2\n", encoding="utf-8")
    commit(up, "3")
    r = U.Sync(str(repo), NAME, adapter_factory=f).sync()
    assert (repo / "res" / "c.txt").read_text() == "C2\n"
    assert sh(repo, "show", f"{r['backup']}:res/c.txt").replace("\r\n", "\n") == "C-local\n"

    # 回滚到第二次同步前：b 回到 B1、gone 回来、c 删掉（它是那次新增的）
    rb = U.Sync(str(repo), NAME, adapter_factory=f).rollback(b2[:10])
    assert (repo / "res" / "d" / "b.txt").read_text() == "B1\n"
    assert (repo / "res" / "gone.txt").read_text() == "G\n" and not (repo / "res" / "c.txt").exists()
    # 回滚本身也有备份，可以再滚回来
    U.Sync(str(repo), NAME, adapter_factory=f).rollback()
    assert (repo / "res" / "d" / "b.txt").read_text() == "B2\n" and (repo / "res" / "c.txt").read_text() == "C2\n"
    assert not (repo / "res" / "gone.txt").exists()


def test_rejects_paths(tmp_path):
    repo = mkrepo(tmp_path / "proj")
    os.makedirs(repo / ".git" / "pb", exist_ok=True)
    for into in ("..", ".git", ".pb/x", str(tmp_path)):
        with pytest.raises(U.UpstreamError):
            U.Sync(str(repo), NAME, into)
    with pytest.raises(U.UpstreamError):
        U.Sync(str(repo), NAME)          # 第一次要 --into
    assert not U._safe_rel("../x") and not U._safe_rel(".git/config") and U._safe_rel("a/b.txt")
    assert U.run(str(repo), "status", "https://evil.com/a/b", "x")["ok"] is False


@pytest.mark.skipif(os.name != "nt", reason="目录连接只在 Windows")
def test_junction_and_hardlink_blocked(tmp_path):
    """PB-84-8：路径经过目录连接或是硬链接的文件，只读不写。"""
    import subprocess
    up = make_upstream(tmp_path)
    repo = mkrepo(tmp_path / "proj")
    os.makedirs(repo / ".git" / "pb", exist_ok=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (repo / "res").mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(repo / "res" / "d"), str(outside)], check=True,
                   stdout=subprocess.DEVNULL)
    (repo / "res" / "a.txt").write_text("old\n", encoding="utf-8")
    os.link(repo / "res" / "a.txt", tmp_path / "twin.txt")
    old = time.time() - 3600
    os.utime(repo / "res" / "a.txt", (old, old))
    f = factory(up, tmp_path)
    r = U.Sync(str(repo), NAME, "res", adapter_factory=f).sync()
    assert sorted(r["_all"]["blocked"] if "_all" in r else r["files"]["blocked"]) == ["a.txt", "d/b.txt"]
    assert not any(outside.iterdir())                                  # 没写到连接另一头
    assert (repo / "res" / "a.txt").read_text() == "old\n"             # 硬链接没被换掉
    assert (repo / "res" / "gone.txt").read_text() == "G\n"            # 普通文件照常
    # PB-84-9：操作员同意后穿过目录连接写到另一头，硬链接仍不写
    r = U.Sync(str(repo), NAME, "res", adapter_factory=f, follow_links=True).sync()
    assert r["counts"]["blocked"] == 1 and (outside / "b.txt").exists()
    assert (repo / "res" / "a.txt").read_text() == "old\n"

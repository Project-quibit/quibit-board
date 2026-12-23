# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work
"""PB-115：合并 PR、rebase、squash 删分支之后，sync_manage action=git 更新大屏的 git 树。"""
import os
import subprocess

from test_chat import http, trio  # noqa: F401
from test_sync_modes import until


def test_task_batch(trio):  # noqa: F811
    """PBS-59、PBC-22：发布带批次名，发布者和成员能改，别人不能。"""
    srv, (a, b, _) = trio
    row = lambda t: next(x for x in http(srv, "")["tasks"] if x["id"] == t)
    for t in ("B1", "B2"):
        r = a.call("task", action="publish", task=t, title=t, batch="登录改版"); assert r["ok"], r
    assert a.call("task", action="publish", task="B3", title="漏了批次")["ok"]
    assert [row(t)["batch"] for t in ("B1", "B2", "B3")] == ["登录改版", "登录改版", ""]
    assert b.call("task", action="batch", task="B3", batch="捣乱")["error"] == "not_participant"
    assert a.call("task", action="batch", task="B3", batch="登录改版")["ok"] and row("B3")["batch"] == "登录改版"
    assert b.call("task", action="claim", task="B2")["ok"] and b.call("task", action="batch", task="B2", batch="")["ok"]
    assert row("B2")["batch"] == "" and b.call("task", action="get", task="B1")["batch"] == "登录改版"
    assert {x["task"]: x["batch"] for x in b.call("task", action="list")["tasks"]} == {"B1": "登录改版", "B2": "", "B3": "登录改版"}
    assert a.call("task", action="batch", task="B1", batch="长" * 99)["batch"] == "长" * 39 + "…"


def test_refresh_after_rebase_merge_squash(trio, tmp_path):  # noqa: F811
    srv, (a, _, _) = trio
    env = dict(os.environ, GIT_AUTHOR_NAME="甲", GIT_AUTHOR_EMAIL="a@example.com", GIT_COMMITTER_NAME="甲", GIT_COMMITTER_EMAIL="a@example.com")

    def git(*args, cwd=a.repo):
        return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True).stdout.decode("utf-8").strip()

    def commit(name, cwd=a.repo):
        with open(os.path.join(cwd, name), "w") as f:
            f.write(name)
        git("add", name, cwd=cwd); git("commit", "-qm", name, cwd=cwd)
        return git("rev-parse", "HEAD", cwd=cwd)

    snap = lambda: {c["id"]: c for c in http(srv, "")["commits"]}
    refresh = lambda: a.call("sync", action="git")
    linked = lambda c: until(lambda: a.call("sync", action="status")["ok"] and c in snap(), what=c)
    if not git("rev-list", "-n1", "--all"):
        commit("base.txt")
    main = git("rev-parse", "--abbrev-ref", "HEAD")
    hub, other = str(tmp_path / "hub.git"), str(tmp_path / "other")
    git("init", "-q", "--bare", hub); git("remote", "add", "origin", hub); git("push", "-q", "origin", main)
    git("clone", "-q", "-b", main, hub, other)

    # rebase：两个提交都换了号，新的两个都要有，旧的两个收起来
    git("checkout", "-qb", "feat"); old = [commit("f1.txt"), commit("f2.txt")]; linked(old[1])
    assert refresh()["ok"]; until(lambda: set(old) <= set(snap()))
    m1 = commit("m1.txt", other); git("push", "-q", "origin", main, cwd=other)
    git("fetch", "-q", "--prune"); git("rebase", "-q", f"origin/{main}")
    new = git("rev-list", "-n2", "HEAD").split()
    assert not set(new) & set(old)
    r = refresh(); assert r["ok"] and r["git"][0]["gone"] == 2 and r["git"][0]["main"] == m1[:10], r
    until(lambda: set(new) | {m1} <= set(snap()) and not set(old) & set(snap()))

    # GitHub 上合并 PR：本机还停在 feat，也能看到合并提交和它的两个父提交
    git("push", "-q", "origin", "feat"); git("fetch", "-q", cwd=other)
    git("merge", "-q", "--no-ff", "-m", "Merge PR", "origin/feat", cwd=other); merged = git("rev-parse", "HEAD", cwd=other)
    git("push", "-q", "origin", main, cwd=other); git("fetch", "-q", "--prune")
    assert refresh()["ok"]; until(lambda: merged in snap())
    assert snap()[merged]["parents"] == [m1, new[0]] and set(new) <= set(snap())

    # squash 合并后删分支：原提交不在任何分支上了，收起；内容在新提交里
    git("checkout", "-q", "-B", "sq", f"origin/{main}"); s1 = commit("s1.txt"); linked(s1)
    git("push", "-q", "origin", "sq"); git("fetch", "-q", cwd=other)
    git("merge", "-q", "--squash", "origin/sq", cwd=other); git("commit", "-qm", "squash", cwd=other); sq = git("rev-parse", "HEAD", cwd=other)
    git("push", "-q", "origin", main, cwd=other); git("push", "-q", "origin", "--delete", "sq"); git("fetch", "-q", "--prune")
    git("checkout", "-q", "-B", main, f"origin/{main}")
    assert refresh()["ok"]; until(lambda: sq in snap())
    assert s1 in snap(), "本地分支还在，先不收"
    git("branch", "-qD", "sq"); assert refresh()["git"][0]["gone"] == 1; until(lambda: s1 not in snap())
    assert refresh()["git"][0]["gone"] == 0 and merged in snap()

    srv.stop()                                                      # 夹具全文件共用：这一项放最后
    until(lambda: refresh().get("error") == "offline", what="断线")

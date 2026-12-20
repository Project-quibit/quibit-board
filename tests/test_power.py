# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""启用和禁用整个客户端（PB-108、PBD-37）：停守护进程、命令和工具拒绝、高级 skill 收起再放回。"""

import json
import os
import shutil
import subprocess
import sys
import time

from helpers import ROOT, Server, TEST_CFG
from test_gitlayer import mkrepo
from pb.ipc import Client, ClientDisabled, spawn_daemon


def pb(env, repo, *args, code=0):
    r = subprocess.run([sys.executable, "-m", "pb", "--repo", repo, "--json", *args], cwd=ROOT, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    assert r.returncode == code, (args, r.stdout, r.stderr.decode("utf-8", "replace"))
    return json.loads(r.stdout.decode("utf-8"))


def test_off_stops_everything_and_on_restores(tmp_path, monkeypatch):
    srv = Server(tmp_path / "srv", cfg=TEST_CFG)
    srv.start()
    try:
        home, user = str(tmp_path / "home"), str(tmp_path / "user")             # 用户目录也换掉，别动本机真的 skill
        for k, v in (("PB_HOME", home), ("USERPROFILE", user), ("HOME", user)):
            monkeypatch.setenv(k, v)
        env = dict(os.environ, PYTHONPATH=ROOT, PYTHONIOENCODING="utf-8")
        repo = str(mkrepo(tmp_path / "repo"))
        pb(env, repo, "init", "--server", srv.url, "--region", "team-a", "--name", "m1")
        sk = os.path.join(repo, ".claude", "skills")
        shutil.copytree(os.path.join(ROOT, "skill", "quibit-board"), os.path.join(sk, "quibit-board"))
        shutil.copytree(os.path.join(ROOT, "skill", "git-collab"), os.path.join(sk, "git-collab"))
        other = tmp_path / "other" / "quibit-board"                        # 同名但不是我们的：不碰
        other.mkdir(parents=True)
        (other / "SKILL.md").write_text("---\nname: quibit-board\n---\nsomething else\n", encoding="utf-8")
        into = str(tmp_path / "global-skills")

        proc = spawn_daemon(repo, env=env, log_path=os.path.join(home, "daemon.log"))
        c = Client(repo, autostart=False, timeout=30)
        end = time.time() + 15
        while True:
            try:
                c.connect()
                break
            except Exception:
                assert time.time() < end
                time.sleep(0.05)
        assert c.call("status")["ok"]
        c.close()

        r = pb(env, repo, "off")
        assert r["ok"] and r["stopped"] == 1 and r["skills"] == [os.path.join(sk, "quibit-board")]
        proc.wait(timeout=10)                                                  # 守护进程退出
        assert not os.path.exists(os.path.join(sk, "quibit-board")) and os.path.isdir(os.path.join(sk, "git-collab"))
        assert (other / "SKILL.md").exists()
        assert pb(env, repo, "power")["enabled"] is False
        assert pb(env, repo, "off")["already"]
        assert pb(env, repo, "status", code=1)["error"] == "client_disabled"   # 命令一律拒绝
        try:
            Client(repo, timeout=3).connect()
            raise AssertionError("禁用后不该拉起守护进程")
        except ClientDisabled:
            pass
        subprocess.run([sys.executable, "-m", "pb", "--repo", repo, "daemon"], cwd=ROOT, env=env, timeout=20, check=True)
        assert not os.path.exists(os.path.join(repo, ".git", "pb", "daemon.json"))

        p = subprocess.Popen([sys.executable, "-m", "pb", "--repo", repo, "mcp"], cwd=ROOT, env=env,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        p.stdin.write((json.dumps({"jsonrpc": "2.0", "id": 0, "method": "tools/list"}) + "\n").encode())
        p.stdin.flush()
        assert json.loads(p.stdout.readline())["result"]["tools"] == []                   # 禁用时不列工具
        p.stdin.write((json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                   "params": {"name": "status", "arguments": {}}}) + "\n").encode())
        p.stdin.flush()
        body = json.loads(json.loads(p.stdout.readline())["result"]["content"][0]["text"])
        p.stdin.close()
        p.wait(timeout=10)
        assert body["error"] == "client_disabled" and "pb on" in body["message"]

        r = pb(env, repo, "on", "--into", into)
        assert r["was_off"] and r["skills"] == [os.path.join(sk, "quibit-board")] and r["into"]["ok"]
        assert os.path.isfile(os.path.join(sk, "quibit-board", "SKILL.md")) and os.path.isfile(os.path.join(into, "quibit-board", "SKILL.md"))
        assert pb(env, repo, "power")["enabled"] is True

        # PB-109-1：工具跟着高级功能显隐，开关一变就通知客户端重新取清单
        from helpers import enable_features
        q = subprocess.Popen([sys.executable, "-m", "pb", "--repo", repo, "mcp"], cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE)

        def rpc(i, method):
            q.stdin.write((json.dumps({"jsonrpc": "2.0", "id": i, "method": method}) + "\n").encode())
            q.stdin.flush()
            return json.loads(q.stdout.readline())
        few = [t["name"] for t in rpc(1, "tools/list")["result"]["tools"]]
        assert "intent_declare" in few and "sync_pull" not in few and "tunnel_manage" not in few and len(few) == 10, few
        enable_features(os.path.join(repo, ".git", "pb"), ["sync"])
        assert rpc(2, "ping")["result"] == {}
        assert json.loads(q.stdout.readline())["method"] == "notifications/tools/list_changed"
        more = [t["name"] for t in rpc(3, "tools/list")["result"]["tools"]]
        assert {"sync_pull", "sync_manage", "smoke_report", "smoke_list"} <= set(more) and "task_update" not in more
        q.stdin.close()
        q.wait(timeout=10)
        assert pb(env, repo, "status")["ok"]                                    # 又能用了，守护进程按需拉起

        # 再禁用：--into 记下的目录也会收起；期间重新装过就保留新的
        r = pb(env, repo, "off")
        assert sorted(r["skills"]) == sorted([os.path.join(sk, "quibit-board"), os.path.join(into, "quibit-board")])
        shutil.copytree(os.path.join(ROOT, "skill", "quibit-board"), os.path.join(into, "quibit-board"))
        r = pb(env, repo, "on")
        assert r["skills"] == [os.path.join(sk, "quibit-board")] and len(r["kept_aside"]) == 1
        pb(env, repo, "stop")
    finally:
        srv.stop()

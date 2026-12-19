# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""PB-80 / PBS-29 浏览器配对的设备范围，PBL-20 双仓项目接入。"""

import json
import os
import subprocess
import sys
import time

import pytest

from pbcore import objects as O, proto
from pbserver.store import Store, StoreError
from pb.ipc import Client, spawn_daemon

from helpers import ROOT, Server, TEST_CFG, enable_features
from test_gitlayer import mkrepo, sh


def payload(priv, region, request="ab" * 16):
    sig = O.sign(priv, f"quibit-pair-v1:{region}:{request}".encode())
    return f"{request}.{O.pub_bytes(priv).hex()}.{sig.hex()}"


def test_pair_scope(tmp_path):
    st = Store(str(tmp_path / "s.db"), proto.server_config({}), signer=lambda b: b"S" * 64)
    st.region_create("r1", "org", "free")
    st.region_create("r2", "org2", "free")
    st.member_add("org", "acc")
    st.member_add("org2", "acc")
    st.member_add("org", "other")
    k = O.Ed25519PrivateKey.generate()
    mid = st.pair("acc", "r1", payload(k, "r1"))["machine"]
    assert st.scope(mid) == "r1" and st.device(mid)["account_id"] == "acc"
    assert st.pair("acc", "r1", payload(k, "r1"))["machine"] == mid      # 重试幂等
    with pytest.raises(StoreError):
        st.pair("acc", "r2", payload(k, "r2"))                          # 一把钥匙只绑一个区域
    with pytest.raises(StoreError):
        st.pair("other", "r1", payload(k, "r1"))                        # 不能抢别人的设备
    with pytest.raises(StoreError):
        st.pair("acc", "r3", payload(O.Ed25519PrivateKey.generate(), "r3"))   # 不是成员
    bad = payload(O.Ed25519PrivateKey.generate(), "r1").split(".")
    bad[2] = "00" * 64
    with pytest.raises(StoreError):
        st.pair("acc", "r1", ".".join(bad))                             # 签名不对
    st.close()


def test_dual_repo_project(tmp_path):
    region = "team-d"
    srv = Server(tmp_path / "srv", cfg=TEST_CFG)
    st = Store(srv.db, proto.server_config(TEST_CFG))
    st.region_create(region, "org", "free")
    st.member_add("org", "acc")
    st.close()
    proj = tmp_path / "proj"
    mkrepo(proj / "code")
    mkrepo(proj / "docs")
    (proj / "stray.txt").write_text("not in either repo\n", encoding="utf-8")
    env = dict(os.environ, PB_HOME=str(tmp_path / "home"), PYTHONPATH=ROOT)
    out = subprocess.run([sys.executable, "-m", "pb", "--repo", str(proj), "--json", "init", "--server", srv.url,
                          "--region", region, "--name", "d"], cwd=ROOT, env=env, check=True,
                         stdout=subprocess.PIPE).stdout
    info = json.loads(out)
    from pb.gitlayer import Git
    _g = Git(str(proj)); enable_features(_g.pb_dir); _g.close()
    st = Store(srv.db, proto.server_config(TEST_CFG))
    st.enroll(bytes.fromhex(info["pubkey"]), "acc", "d")
    st.close()
    heads = {n: sh(proj / n, "rev-parse", "HEAD").strip() for n in ("code", "docs")}
    srv.start()
    proc = spawn_daemon(str(proj), env=env, log_path=str(tmp_path / "d.log"))
    try:
        c = Client(str(proj), autostart=False, timeout=60)
        end = time.time() + 20
        while True:
            try:
                c = c.connect(); break
            except Exception:
                if time.time() > end: raise
                time.sleep(0.1)
        end = time.time() + 20
        while c.call("status")["state"] != "online":
            assert time.time() < end
            time.sleep(0.1)
        (proj / "code" / "src" / "m.py").write_text("print(2)\n", encoding="utf-8")
        (proj / "docs" / "a.txt").write_text("one\nTWO\nthree\n", encoding="utf-8")
        (proj / "stray.txt").write_text("changed\n", encoding="utf-8")
        c.call("declare", lane="t", intent="双仓", files=["code/src/m.py", "docs/a.txt"])
        r = c.call("commit", lane="t", intent="双仓", files=["code/src/m.py", "docs/a.txt", "stray.txt"])
        assert r.get("ok", True), r
        assert c.call("sync_wait", timeout=30)["ok"]
        st = Store(srv.db, proto.server_config(TEST_CFG))
        rows = st.rows_since(region, 0, 1000)
        st.close()
        paths = {f["path"] for row in rows for s in row["steps"] for f in O.cbor.loads(bytes(s)).get("files", [])}
        assert {"code/src/m.py", "docs/a.txt"} <= paths, paths
        assert "stray.txt" not in paths and not any(p.startswith(("a.txt", "src/")) for p in paths), paths
        # 两个真实仓库的 HEAD、index 不被改动
        assert {n: sh(proj / n, "rev-parse", "HEAD").strip() for n in ("code", "docs")} == heads
        assert "m.py" in sh(proj / "code", "status", "--porcelain")
        # PB-87：首次导入已有文件（含一张图，只劝阻），然后从网站读回核对
        from pb.upstream import seed, Sync
        (proj / "code" / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 64)
        old_home = os.environ.get("PB_HOME")
        os.environ["PB_HOME"] = env["PB_HOME"]
        try:
            r = seed(str(proj), ["code/a.txt", "docs/src/m.py", "code/logo.png", "../evil", "stray.txt"])
            assert r["ok"] and r["files"] == 3 and r["art_files"] == ["code/logo.png"] and "封禁" in r["art_warning"], r
            st = Store(srv.db, proto.server_config(TEST_CFG))
            rows = st.rows_since(region, 0, 1000)
            st.close()
            seeded = {f["path"]: f["op"] for row in rows for s_ in row["steps"] for f in O.cbor.loads(bytes(s_)).get("files", [])
                      if "首次导入" in O.cbor.loads(bytes(s_)).get("intent", "")}
            assert seeded == {"code/a.txt": "A", "docs/src/m.py": "A", "code/logo.png": "A"}, seeded
            # PBD-30：两个仓库的往期历史都上报了，带父提交和说明
            st = Store(srv.db, proto.server_config(TEST_CFG))
            snap = st.board_snapshot(region, set()); st.close()
            repos = {c["repo"] for c in snap["commits"] if c.get("subject")}
            assert {"code", "docs"} <= repos, snap["commits"]
            plan = Sync(str(proj), "site").plan()
            assert plan["counts"]["overwrite"] == 0 and plan["counts"]["add"] == 0, plan
            assert {"code/a.txt", "docs/src/m.py", "code/src/m.py", "docs/a.txt"} <= set(plan["_all"]["same"]), plan["_all"]
            assert "code/logo.png" in plan["meta_only"]            # 二进制只有元数据
            # 网站上的内容比本地新时，读回覆盖并留备份
            (proj / "docs" / "src" / "m.py").unlink()
            r2 = Sync(str(proj), "site").sync()
            assert r2["counts"]["add"] == 1 and (proj / "docs" / "src" / "m.py").read_text() == "print(1)\n".replace("\n", os.linesep) or \
                (proj / "docs" / "src" / "m.py").read_bytes().replace(b"\r\n", b"\n") == b"print(1)\n"
        finally:
            os.environ.pop("PB_HOME") if old_home is None else os.environ.__setitem__("PB_HOME", old_home)
        # PB-83-5：设备通道登记公开仓（不联网：用不支持的网址验证路径和报错）
        from pb.upstream import link_public
        old_home = os.environ.get("PB_HOME")
        os.environ["PB_HOME"] = env["PB_HOME"]   # 和 init 用同一把设备钥匙
        try:
            r = link_public(str(proj), "https://evil.com/a/b")
        finally:
            os.environ.pop("PB_HOME") if old_home is None else os.environ.__setitem__("PB_HOME", old_home)
        assert r == {"ok": False, "error": "public repo: unsupported"}, r
        c.call("shutdown")
        proc.wait(10)
    finally:
        if proc.poll() is None:
            proc.kill()
        srv.stop()

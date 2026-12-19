# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""PB-91 高级功能逐项开关、PB-92 订阅更新。"""

import hashlib
import io
import json
import os
import threading
import urllib.parse
import urllib.request
import zipfile

from pb import features as F
from pb import mcp, update as U


def test_default_off_and_deps(tmp_path):
    d = str(tmp_path)
    F.save(d, {"on": {}, "log": []})
    assert F.summary(F.load(d))["count"] == 0
    r = F.enable(d, "tasks", "test")
    assert r["error"] == "deps_off" and r["deps"] == ["sync"]          # 依赖要逐项开
    assert F.enable(d, "cards", "test")["error"] == "design_stage"     # 设计阶段不接受开启
    r = F.enable(d, "sync", "test")
    assert r["enabled"] == ["sync", "secretscan"]                      # 密钥扫描随步同步默认开启
    assert F.enable(d, "tasks", "test")["ok"]
    r = F.disable(d, "sync")
    assert set(r["disabled"]) == {"sync", "secretscan", "tasks"} and "tasks" in r["cascaded"]
    assert F.summary(F.load(d))["on"] == []


def test_secretscan_stays_off_after_operator_disables(tmp_path):
    d = str(tmp_path)
    F.save(d, {"on": {}, "log": []})
    F.enable(d, "sync", "test")
    F.disable(d, "secretscan")
    F.disable(d, "sync")
    F.save(d, F.load(d))
    assert F.enable(d, "sync", "test")["enabled"] == ["sync", "secretscan"]   # 关掉步同步后重开，恢复默认


def test_migration_and_version_reconfirm(tmp_path):
    d = str(tmp_path)
    json.dump({"server": "ws://x", "region": "r"}, open(os.path.join(d, "config.json"), "w"))
    s = F.summary(F.load(d))
    assert set(s["on"]) == set(F.MIGRATED) and s["migrated"]
    st = F.load(d)
    st["on"]["sync"]["ver"] = 0                                        # 数据范围变了：旧确认失效
    F.save(d, st)
    s = F.summary(F.load(d))
    assert "sync" not in s["on"] and "tasks" not in s["on"] and s["reconfirm"] == ["sync"]


def test_tty_refuses_non_interactive(tmp_path):
    d = str(tmp_path)
    F.save(d, {"on": {}, "log": []})
    assert F.confirm_tty(d, "sync")["error"] == "need_confirm"


def test_browser_confirm(tmp_path):
    d = str(tmp_path)
    F.save(d, {"on": {}, "log": []})
    box = {}
    got = threading.Event()
    th = threading.Thread(target=lambda: box.update(F.serve_confirm(
        d, "sync", timeout=20, open_browser=False, on_url=lambda u: (box.__setitem__("url", u), got.set()))))
    th.start()
    assert got.wait(5)
    page = urllib.request.urlopen(box["url"]).read().decode()
    assert "步同步" in page and "怎么关闭" in page
    tok = page.split('name="t" value="')[1].split('"')[0]
    bad = urllib.parse.urlencode({"t": "x", "a": "yes"}).encode()
    try:
        urllib.request.urlopen(box["url"], bad)
        raise AssertionError("bad token accepted")
    except urllib.error.HTTPError as e:
        assert e.code == 403
    urllib.request.urlopen(box["url"], urllib.parse.urlencode({"t": tok, "a": "yes"}).encode()).read()
    th.join(5)
    assert box["ok"] and F.is_on(F.load(d), "sync")
    assert F.load(d)["on"]["sync"]["via"] == "browser"


def test_mcp_has_no_enable(tmp_path):
    names = {t["name"]: t for t in mcp.TOOLS}
    assert names["feature_manage"]["inputSchema"]["properties"]["action"]["enum"] == ["list", "request", "enable", "disable"]
    assert names["client_update"]["inputSchema"]["properties"]["action"]["enum"] == ["status", "check", "apply", "auto_on", "auto_off", "rollback"]


def _zip(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, v in files.items():
            z.writestr(n, v)
    b.seek(0)
    return zipfile.ZipFile(b)


def test_update_skill_apply_conflict_rollback(tmp_path, monkeypatch):
    monkeypatch.setenv("PB_HOME", str(tmp_path / "home"))
    into = tmp_path / "skills"
    v = {"n": 1}

    def fetch(version):
        return {"version": f"0.6.{v['n']}"}, _zip({
            "skill/project-manual/SKILL.md": f"manual {v['n']}",
            "skill/git-collab/SKILL.md": f"git {v['n']}",
            "skill/quibit-board/SKILL.md": "board",
            "pb/cli.py": "x"})
    r = U.apply("skill", into=str(into), fetch=fetch)
    assert r["ok"] and len(r["written"]) == 2 and not r["conflicts"]
    assert not (into / "quibit-board").exists()                          # 高级 skill 是另一类
    (into / "git-collab" / "SKILL.md").write_text("local edit")          # 项目本地改过
    v["n"] = 2
    r = U.apply("skill", into=str(into), fetch=fetch)
    assert r["conflicts"] == [str(into / "git-collab" / "SKILL.md")]
    assert (into / "git-collab" / "SKILL.md").read_text() == "local edit"
    assert (into / "project-manual" / "SKILL.md").read_text() == "manual 2"
    rb = U.rollback()
    assert rb["ok"] and (into / "project-manual" / "SKILL.md").read_text() == "manual 1"
    assert U.apply("skill", fetch=fetch)["error"] == "need_into"


def test_update_view_and_reminder_once(tmp_path, monkeypatch):
    monkeypatch.setenv("PB_HOME", str(tmp_path / "home"))
    d = U.load()
    d["latest"] = {"version": "9.0.0", "date": "2027-01-01", "security": True, "notes": ""}
    d["last_check"] = 1e18
    d["auto"] = False                                                    # 自动更新关着才逐次提醒（PB-104）
    U.save(d)
    v = U.check()
    assert v["newer"] and v["security"]
    assert "9.0.0" in U.reminder_once(v)
    assert U.reminder_once(v) is None                                    # 同一版本只提醒一次
    assert U.status_line()["latest"] == "9.0.0"
    assert U.subscribe("client", False)["subs"]["client"] == "off"


def test_agent_enable_pb101(tmp_path):
    d = str(tmp_path)
    F.save(d, {"on": {}, "log": []})
    r = F.need_confirm("sync")
    assert r["error"] == "need_confirm" and "sync" in r["proposal"]
    assert F.confirm_agent(d, "sync")["ok"]
    s = F.load(d)
    assert F.is_on(s, "sync") and s["on"]["sync"]["via"] == "agent"
    assert F.confirm_agent(d, "tasks")["ok"]          # 依赖已开，可以逐项开
    assert F.confirm_agent(d, "rules")["error"] == "design_stage"

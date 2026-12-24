# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""开题板（KT、PBC-16、PBS-50）：主动开启、手动提交和刷新、不覆盖、分享、超额计费。"""

import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

from helpers import ROOT, Server
from pb import features as F, mcp, thesis as C
from pb.localstore import load_or_create_key
from pbcore import objects as O, proto, thesis as T
from pbserver import member, thesis as S
from pbserver.store import Store

EX = os.path.join(ROOT, "skill", "thesis-board", "assets", "example", "board")
VIEW = {"nodes": {"A1L": {"text": "</script><script>alert(1)</script>"}}, "compact": {}, "meta": {"title": "x"}, "geo": {}}


def build(root, view=VIEW):
    """代替 build_board.py：只要网页里有显示数据。"""
    time.sleep(0.02)
    raw = json.dumps(view, ensure_ascii=False).replace("</", "<\\/")
    with open(os.path.join(root, C.HTML), "w", encoding="utf-8") as f:
        f.write(f'<title>x</title><script id="db" type="application/json">{raw}</script><script>1</script>')


def project(root):
    shutil.copytree(EX, os.path.join(root, "board"))
    os.makedirs(os.path.join(root, "results"))
    for p, t in (("results/a.tsv", "x\ty\n1\t2\n"), ("results/raw.parquet", "raw"), ("data.csv", "raw"), ("board/notes.txt", "n")):
        with open(os.path.join(root, p), "w", encoding="utf-8") as f:
            f.write(t)
    build(root)
    return str(root)


class Dev:
    """一台设备：自己的密钥目录和仓库。"""

    def __init__(self, base, name, srv, region="r"):
        self.home, self.repo = str(base / f"{name}-home"), str(base / f"{name}-repo")
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        self.pb = os.path.join(self.repo, ".git", "pb")
        os.makedirs(self.pb)
        with open(os.path.join(self.pb, "config.json"), "w") as f:
            json.dump({"server": srv.url, "region": region}, f)
        F.save(self.pb, {"on": {}, "log": []})
        self.pub = O.pub_bytes(load_or_create_key(self.home))

    def __call__(self, action, dir="", **kw):
        os.environ["PB_HOME"] = self.home
        return C.run(self.repo, self.pb, action, dir, **kw)

    def on(self, store="server"):
        assert C.enable(self.pb, "no", store, None, True)["ok"]


@pytest.fixture
def pair(tmp_path, monkeypatch):
    monkeypatch.setenv("PB_HOME", str(tmp_path / "none"))
    srv = Server(tmp_path / "srv")
    a, b, c = (Dev(tmp_path, n, srv) for n in "abc")
    st = Store(srv.db, proto.server_config(None))
    st.region_create("r", "org", "free")
    st.region_create("other", "org2", "free")
    st.member_add("org", "alice"), st.member_add("org", "bob"), st.member_add("org2", "eve")
    for d, acc in ((a, "alice"), (b, "bob"), (c, "eve")):
        st.enroll(d.pub, acc, acc)
    st.close()
    srv.start()
    try:
        yield srv, a, b, c
    finally:
        srv.stop()


def web(srv, what, **q):
    req = urllib.request.Request(f"http://127.0.0.1:{srv.port}/local/thesis/{what}?" + urllib.parse.urlencode(q), headers={"X-PB-Local": "1"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code


def test_enable_must_answer_both_questions(tmp_path):
    d = str(tmp_path / "pb")
    F.save(d, {"on": {}, "log": []})
    assert C.run(str(tmp_path), d, "push")["error"] == "feature_off"
    for r in (F.enable(d, "thesis", "x"), F.confirm_agent(d, "thesis"), F.confirm_tty(d, "thesis"), F.serve_confirm(d, "thesis", open_browser=False)):
        assert r["error"] == "need_setup" and [q["name"] for q in r["questions"]] == ["skill", "store"]   # 通用入口绕不过去
    assert [q["name"] for q in C.enable(d, "no", None, None, True)["questions"]] == ["store"]
    assert C.enable(d, "yes", "local", None, True)["error"] == "need_setup"                             # 要说明装到哪里
    assert C.enable(d, "no", "local")["error"] == "need_setup" and not F.is_on(F.load(d), "thesis")       # 没答应不开
    r = C.enable(d, "yes", "local", str(tmp_path / "skills"), True)
    assert r["ok"] and os.path.isfile(tmp_path / "skills" / "thesis-board" / "SKILL.md") and F.is_on(F.load(d), "thesis")
    assert C.run(str(tmp_path), d, "push")["error"] == "local_only"                                      # 只在本机：不联网
    assert "thesis" not in F.MIGRATED


def test_enable_in_terminal_asks_each(tmp_path):
    d = str(tmp_path)
    F.save(d, {"on": {}, "log": []})
    said = iter(["n", "9", "2", "y"])
    r = C.enable_tty(d, None, None, None, asker=lambda q: next(said))
    assert r["ok"] and r["store"] == "local" and "skill" not in r


def test_mcp_tool_hidden_until_enabled(tmp_path, monkeypatch):
    monkeypatch.setenv("PB_HOME", str(tmp_path / "home"))
    repo = str(tmp_path / "repo")
    subprocess.run(["git", "init", "-q", repo], check=True)
    pb = os.path.join(repo, ".git", "pb")
    F.save(pb, {"on": {}, "log": []})
    names = lambda: {t["name"] for t in mcp.visible(pb)}
    assert "thesis_manage" not in names()
    r = mcp._local_tool("feature_manage", {"action": "enable", "name": "thesis", "confirmed": True}, repo)
    assert r["error"] == "need_setup"
    r = mcp._local_tool("feature_manage", {"action": "enable", "name": "thesis", "confirmed": True, "skill": "no", "store": "local"}, repo)
    assert r["ok"] and "thesis_manage" in names()


def test_whitelist():
    for p in ("board/config.json", "results/结果 1.tsv", "方案/a1.md", "literature/papers.tsv"):
        assert T.allowed(p)
    for p in ("board/x.json", "results/../a.tsv", "results/a/b.tsv", "results\\a.tsv", "/results/a.tsv", "results/con.tsv", "results/a.exe",
              "results/a.tsv\n", "data/a.csv", "results/.a.tsv", "results/a:b.tsv", None):
        assert not T.allowed(p), p


def test_push_pull_conflict_share_delete(pair, tmp_path):
    srv, a, b, c = pair
    a.on(), b.on(), c.on()
    pa = project(tmp_path / "pa")
    r = a("push", pa)
    assert r["error"] == "need_confirm"
    assert {x["path"] for x in r["files"]} == {"board/config.json", "board/propositions.json", "results/a.tsv", C.HTML + "（只取显示数据）"}   # 原始数据不在内
    r = a("push", pa, confirmed=True)
    assert r["ok"] and r["version"] == 1 and r["sent_files"] == 4, r
    bid = r["board"]
    assert a("push", pa)["unchanged"]

    pb = str(tmp_path / "pb")
    os.makedirs(pb)
    assert b("pull", pb)["error"] == "no_board"
    r = b("pull", pb, board=bid)
    assert r["ok"] and sorted(os.listdir(pb)) == ["board", "results"]                       # 不会收到别人的网页代码
    assert c("pull", str(tmp_path / "pc"), board=bid)["error"] == "no_access"

    # 乙改结果表并提交；甲改命题和同一张表：不能盖掉乙的，刷新后乙的另存
    edit = lambda root, p, t: open(os.path.join(root, *p.split("/")), "w", encoding="utf-8").write(t)
    edit(pb, "results/a.tsv", "bob")
    build(pb)
    r = b("push", pb)
    assert r["ok"] and r["version"] == 2 and r["sent_files"] == 1
    assert a("status")["boards"][0]["version"] == 1                                          # 不刷新就不变
    edit(pa, "results/a.tsv", "alice")
    build(pa)
    assert a("push", pa)["error"] == "stale"
    r = a("pull", pa)
    assert r["conflicts"] == [{"path": "results/a.tsv", "theirs": "results/a.tsv.theirs-v2"}]
    assert open(os.path.join(pa, "results", "a.tsv"), encoding="utf-8").read() == "alice"
    assert open(os.path.join(pa, "results", "a.tsv.theirs-v2"), encoding="utf-8").read() == "bob"
    r = a("push", pa)
    assert r["ok"] and r["version"] == 3
    r = b("pull", pb)
    assert r["updated"] == ["results/a.tsv"] and open(os.path.join(r["backup"], "results", "a.tsv"), encoding="utf-8").read() == "bob"

    # 网页：成员能看，外人不能；分享链接谁都能看，取消后立即失效
    n = "n" * 20
    page = web(srv, "page", nonce=n, account="bob", region="r", board=bid)
    assert f'<script nonce="{n}">' in page and "<script>alert(1)" not in page and page.count("<script") == 2
    assert web(srv, "page", nonce=n, account="eve", region="r", board=bid) == 404
    assert b("share", pb)["error"] == "need_confirm"
    assert "稿件题名" in b("share", pb)["change"]                      # KT-13-4
    tok = b("share", pb, confirmed=True)["share_url"].rsplit("/", 1)[1]
    assert "第 '+3+' 版" in web(srv, "page", nonce=n, share=tok)
    assert [x["board"] for x in json.loads(web(srv, "list", account="alice"))["boards"]] == [bid]
    assert json.loads(web(srv, "list", account="eve"))["boards"] == []
    assert b("unshare", pb)["share"] is None and web(srv, "page", nonce=n, share=tok) == 404

    assert b("delete", pb, confirmed=True)["error"] == "not_owner"
    assert a("delete", pa, confirmed=True)["used"] == 0
    assert b("pull", pb)["error"] == "not_found"


def test_rejects_stale_view_and_secrets(pair, tmp_path):
    _, a, *_ = pair
    a.on()
    p = project(tmp_path / "p")
    t = time.time() + 5
    os.utime(os.path.join(p, "board", "propositions.json"), (t, t))
    assert a("push", p, confirmed=True)["error"] == "stale_view"
    os.utime(os.path.join(p, C.HTML), (t + 1, t + 1))
    with open(os.path.join(p, "results", "a.tsv"), "w") as f:
        f.write("k\nAKIAABCDEFGHIJKLMNOP\n")
    assert a("push", p, confirmed=True)["files"] == {"results/a.tsv": ["aws_access_key"]}


def test_push_without_funds_says_what_to_pay(pair, tmp_path):
    """客户端收到的提示：要扣多少、现有多少、怎么贡献；贡献并答应后才收。免费额度按团队合计。"""
    srv, a, b, _ = pair
    a.on(), b.on()
    import glob
    import sqlite3

    def sql(path, q):
        d = sqlite3.connect(path, timeout=10)
        n = d.execute(q).rowcount
        d.commit(), d.close()
        return n
    pa, pb = project(tmp_path / "pa"), project(tmp_path / "pb")
    with open(os.path.join(pb, "results", "b.tsv"), "w") as f:
        f.write("b" * 777)
    with open(os.path.join(pa, "results", "c.tsv"), "w") as f:
        f.write("c" * 500)
    assert b("push", pb, confirmed=True)["ok"]
    team = [x for x in glob.glob(str(tmp_path / "srv" / "**" / "team.db"), recursive=True)
            if sqlite3.connect(x).execute("SELECT 1 FROM regions WHERE id='r'").fetchone()]
    assert sql(team[0], f"UPDATE thesis_blob SET size={T.FREE} WHERE size=777") == 1   # 当作乙已经占满，不真传 99 MB
    r = a("push", pa, confirmed=True, paid=True)                  # 甲再交：团队合计超出
    assert r["error"] == "insufficient_funds" and r["fund"] == 0 and r["points"] == 32
    assert "要扣积分" in r["message"] and "pb team fund org" in r["agent_message"]
    assert [x["title"] for x in a("list")["boards"]] and len(a("list")["boards"]) == 1
    sql(srv.db, "UPDATE policy SET fund=40 WHERE org='org'")
    assert a("push", pa, confirmed=True)["error"] == "need_paid"
    assert a("push", pa, confirmed=True, paid=True)["ok"]


def store_with(tmp_path):
    st = Store(str(tmp_path / "s.db"), proto.server_config(None))
    st.region_create("r", "org", "free")
    st.member_add("org", "x")
    return st


def put(st, files, **kw):
    """直接调用存储层：files 是 {路径: 内容}。"""
    import hashlib
    ms = [[p, hashlib.sha256(b).hexdigest(), len(b)] for p, b in files.items()]
    m = dict({"files": ms, "title": "t"}, **kw)
    need = S.begin(st, "r", "x", m)["need"]
    for (p, h, n), b in zip(ms, files.values()):
        if h in need:
            f = S.tmp(st, "r")
            open(f, "wb").write(b)
            S.keep(st, "r", f, h)
    return S.commit(st, "r", "x", m)


BASE = {T.VIEW: json.dumps(VIEW).encode(), "board/config.json": b"{}", "board/propositions.json": b"{}"}


def test_price_is_per_gb_month_and_unused_part_carries_over():
    gb, mb = 10**9, 10**6
    assert T.charge(T.FREE) == (0, None)
    assert T.charge(T.FREE + 100 * mb) == (32, 300)                  # 只超 100 MB：交一次管 10 个月
    assert T.charge(T.FREE + gb) == (32, 30) and T.charge(T.FREE + 2 * gb + 500 * mb) == (96, 36)
    assert T.charge(T.FREE + 100 * mb, T.UNIT // 2) == (0, 150)       # 还剩一半：不用再交


def test_over_free_quota_needs_team_fund_and_consent(tmp_path, monkeypatch):
    st = store_with(tmp_path)
    monkeypatch.setattr(T, "FREE", 1000)
    monkeypatch.setattr(T, "UNIT", 1000 * T.MONTH)                   # 把 1 GB 当 1000 字节，便于核对
    r = put(st, BASE)
    small, day, t0 = r["used"], 86400, time.time()
    assert r["ok"] and r["points"] == 0 and small == len(BASE[T.VIEW]) + 2   # 两个相同的文件只算一次
    big = dict(BASE, **{"results/a.tsv": b"z" * (1100 - small)})     # 超 100 字节
    with pytest.raises(S.Refuse) as e:
        put(st, big, board=r["board"], base=1)
    x = e.value.res
    assert x["error"] == "insufficient_funds" and (x["points"], x["days"], x["fund"]) == (32, 300, 0)
    member.profile(st.db, "x")
    st.db.execute("UPDATE profiles SET balance=500 WHERE account='x'")
    with pytest.raises(S.Refuse) as e:                               # 钱在个人钱包里不算，要先贡献进资金池
        put(st, big, board=r["board"], base=1, paid=True)
    assert e.value.res["error"] == "insufficient_funds"
    st.db.execute("UPDATE policy SET fund=40 WHERE org='org'")
    with pytest.raises(S.Refuse) as e:
        put(st, big, board=r["board"], base=1)
    assert e.value.res["error"] == "need_paid"
    fund = lambda: st.db.execute("SELECT fund FROM policy WHERE org='org'").fetchone()[0]
    assert fund() == 40                                              # 没答应、没收，就不扣
    r = put(st, big, board=r["board"], base=1, paid=True)
    assert r["used"] == 1100 and r["points"] == 32 and fund() == 8
    assert S.listing(st, "r", "x")["days_left"] in (299, 300)

    # 再多存一点，剩的还够 30 天：不问也不扣
    r = put(st, dict(big, **{"results/b.tsv": b"y" * 100}), board=r["board"], base=2)
    assert r["ok"] and r["points"] == 0 and fund() == 8 and S.listing(st, "r", "x")["days_left"] in (149, 150)
    bill = lambda settle, days: member.transact(st.db, S.bill, st.db, "org", settle, t0 + days * day)
    assert bill(True, 149)["points"] == 0 and fund() == 8            # 没用完，不收
    assert bill(True, 151)["error"] == "insufficient_funds" and fund() == 8
    assert S.page(st, "n" * 20, account="x", region="r", bid=r["board"])     # 付不起也照样能看
    st.db.execute("UPDATE policy SET fund=70 WHERE org='org'")
    assert bill(False, 151)["points"] == 32 and fund() == 70         # 默认只预览
    assert bill(True, 151)["settled"] and fund() == 38
    assert not bill(True, 152)["settled"] and bill(True, 300)["points"] == 0 and fund() == 38   # 续一次又管 150 天
    assert bill(False, 302)["points"] == 32
    st.close()


def test_unfinished_uploads_are_capped(tmp_path, monkeypatch):
    st = store_with(tmp_path)
    monkeypatch.setattr(S, "MAX_PENDING", 100)
    with pytest.raises(ValueError, match="pending_full"):
        put(st, dict(BASE, **{"results/a.tsv": b"z" * 101}))
    st.close()


def test_versions_cleanup_and_account_delete(tmp_path):
    st = store_with(tmp_path)
    r = put(st, BASE)
    for i in range(1, T.KEEP + 3):
        r = put(st, dict(BASE, **{"results/a.tsv": b"%d" % i}), board=r["board"], base=i)
    t, sb = st._t("r"), st.sandbox("org")
    assert t.execute("SELECT COUNT(*) FROM thesis_ver").fetchone()[0] == T.KEEP
    assert len(os.listdir(sb.path("thesis"))) == t.execute("SELECT COUNT(*) FROM thesis_blob").fetchone()[0] == T.KEEP + 2
    with pytest.raises(ValueError, match="bad_view"):
        put(st, dict(BASE, **{T.VIEW: b"[]"}))
    tok = S.share(st, "r", r["board"], True)["share"]
    st.account_delete("x")
    assert S.page(st, "n" * 20, token=tok) is None and os.listdir(sb.path("thesis")) == [] and S.used(st, "org") == 0
    st.close()


def test_update_installed_skill(tmp_path):   # KT-14
    repo, pb = tmp_path / "repo", str(tmp_path / "pb")
    os.makedirs(repo), os.makedirs(pb)
    F.save(pb, {"on": {}, "log": []})
    go = lambda dir="", yes=False: C.run(str(repo), pb, "skill", dir, confirmed=yes)
    into = str(repo / "skills")
    assert C.enable(pb, "yes", "local", into, True)["ok"]
    assert go()["message"] == "已经是最新的"
    d = repo / "skills" / "thesis-board"
    (d / "SKILL.md").write_text((d / "SKILL.md").read_text(encoding="utf-8") + "\n我加的一行\n", encoding="utf-8")
    (d / "my.md").write_text("我的", encoding="utf-8")
    (d / "scripts" / "view3d.py").unlink()
    r = go()
    assert r["error"] == "need_confirm" and r["files"] == {"add": ["scripts/view3d.py"], "change": ["SKILL.md"], "remove": ["my.md"]}
    assert (d / "my.md").exists()                                    # 没答应就不动
    r = go("skills", True)
    assert r["ok"] and not (d / "my.md").exists() and (d / "scripts" / "view3d.py").exists() and "我加的" not in (d / "SKILL.md").read_text(encoding="utf-8")
    with open(os.path.join(r["backup"], "my.md"), encoding="utf-8") as f:
        assert f.read() == "我的"
    assert not (repo / "skills" / "thesis-board.pbnew").exists()
    other = repo / "other" / "thesis-board"
    other.mkdir(parents=True)
    (other / "SKILL.md").write_text("---\nname: 别的\n---\n", encoding="utf-8")
    assert go("other", True)["error"] == "not_skill" and go("nothing", True)["error"] == "no_skill"

def test_skill_comes_from_the_packed_copy(tmp_path, monkeypatch):   # BH-85
    root = tmp_path / "client"
    old = root / "skill" / "thesis-board"
    old.mkdir(parents=True)
    (old / "SKILL.md").write_text("---\nname: 开题学术板\n---\n旧", encoding="utf-8")
    (root / "pb").mkdir()
    monkeypatch.setattr(C, "ROOT", str(root))
    assert C._skill(str(tmp_path / "a"))["ok"] and "旧" in (tmp_path / "a" / "thesis-board" / "SKILL.md").read_text(encoding="utf-8")
    import zipfile
    with zipfile.ZipFile(root / "pb" / "thesis_skill.zip", "w") as z:
        z.writestr("thesis-board/SKILL.md", "---\nname: 开题学术板\n---\n新")
    pb = str(tmp_path / "pb")
    os.makedirs(pb)
    F.save(pb, {"on": {"thesis": 1}, "log": []})
    assert C.update_skill(str(tmp_path), pb, "a", True)["ok"]
    assert "新" in (tmp_path / "a" / "thesis-board" / "SKILL.md").read_text(encoding="utf-8")

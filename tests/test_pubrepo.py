# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""PB-83：公开仓关联。"""

import pytest

from pbcore import proto
from pbserver import pubrepo
from pbserver.store import Store, StoreError


@pytest.mark.parametrize("text,name,api", [
    ("https://huggingface.co/datasets/TNP-update/game-resources", "hf:datasets/TNP-update/game-resources",
     "https://huggingface.co/api/datasets/TNP-update/game-resources"),
    ("https://huggingface.co/datasets/TNP-update/game-resources/tree/main/x", "hf:datasets/TNP-update/game-resources", None),
    ("hf:datasets/a/b", "hf:datasets/a/b", None),
    ("https://huggingface.co/org/model", "hf:models/org/model", "https://huggingface.co/api/models/org/model"),
    ("https://github.com/o/r.git", "gh:o/r", "https://api.github.com/repos/o/r"),
    ("gh:o/r", "gh:o/r", None),
    ("https://gitlab.com/g/sub/p", "gl:g/sub/p", "https://gitlab.com/api/v4/projects/g%2Fsub%2Fp"),
])
def test_parse(text, name, api):
    n, web, apis, _ = pubrepo.parse(text)
    assert n == name and web.startswith("https://")
    if api:
        assert apis == [api]


@pytest.mark.parametrize("bad", ["", "https://evil.com/a/b", "hf:datasets/../x", "https://huggingface.co/datasets/a",
                                 "gh:a", "file:///etc/passwd", "https://github.com/a/b?x=http://evil"])
def test_parse_rejects(bad):
    with pytest.raises(pubrepo.PubRepoError):
        pubrepo.parse(bad)


def test_check_and_store(tmp_path):
    docs = {"https://huggingface.co/api/datasets/a/b": {"private": False, "gated": False, "sha": "abc", "lastModified": "2026"},
            "https://huggingface.co/api/datasets/a/p": {"private": True},
            "https://huggingface.co/api/datasets/a/g": {"private": False, "gated": "manual"}}
    f = docs.__getitem__
    info = pubrepo.check("hf:datasets/a/b", fetch=f)
    assert info == {"name": "hf:datasets/a/b", "url": "https://huggingface.co/datasets/a/b", "head": "abc", "updated": "2026"}
    for x in ("hf:datasets/a/p", "hf:datasets/a/g"):
        with pytest.raises(pubrepo.PubRepoError):
            pubrepo.check(x, fetch=f)
    with pytest.raises(pubrepo.PubRepoError):
        pubrepo._fetch("https://evil.com/x")
    st = Store(str(tmp_path / "s.db"), proto.server_config({}), signer=lambda b: b"S" * 64)
    org = st.team_create("acc", "t")["org"]
    with pytest.raises(StoreError):
        st.team_link_pub(org, "stranger", info)
    assert st.team_link_pub(org, "acc", info)["state"] == "linked"
    st.team_link_pub(org, "acc", dict(info, head="def"))          # 再关联一次 = 刷新
    links = st.team_info(org)["links"]
    assert len(links) == 1 and links[0]["head"] == "def" and links[0]["url"].endswith("/a/b")
    st.close()


@pytest.mark.skipif("not config.getoption('--net', default=False)")
def test_real_hf():
    assert pubrepo.check("https://huggingface.co/datasets/TNP-update/game-resources")["head"]


def test_random_initial_look(tmp_path):
    """PB-85：注册即有随机形象，大屏快照带上它；以前没形象的账号重开时补上，选过的不动。"""
    from pbcore import objects as O
    db = str(tmp_path / "s.db")
    st = Store(db, proto.server_config({}), signer=lambda b: b"S" * 64)
    looks = set()
    for i in range(6):
        st.enroll(O.pub_bytes(O.Ed25519PrivateKey.generate()), f"a{i}", "m")
        r = st.db.execute("SELECT hue,style FROM profiles WHERE account=?", (f"a{i}",)).fetchone()
        assert r["hue"] is not None and 0 <= r["hue"] < 360 and 0 <= r["style"] < 8
        looks.add((r["hue"], r["style"]))
    assert len(looks) > 1
    st.db.execute("UPDATE profiles SET hue=NULL WHERE account='a0'")
    st.db.execute("UPDATE profiles SET hue=42, style=3 WHERE account='a1'")
    st.close()
    st = Store(db, proto.server_config({}), signer=lambda b: b"S" * 64)
    assert st.db.execute("SELECT hue FROM profiles WHERE account='a0'").fetchone()[0] is not None
    assert tuple(st.db.execute("SELECT hue,style FROM profiles WHERE account='a1'").fetchone()) == (42, 3)
    st.close()


def test_cli_team_repo_flag_keeps_project_dir():
    """回归：pb --repo <项目> team link --repo owner/x 时，两个 --repo 各管各的。"""
    import pb.cli as cli
    import argparse
    seen = {}
    orig = cli.argparse.ArgumentParser.parse_args
    def grab(self, argv=None, ns=None):
        a = orig(self, argv, ns); seen.update(vars(a)); raise SystemExit(0)
    cli.argparse.ArgumentParser.parse_args = grab
    try:
        try:
            cli.main(["--repo", "PROJ", "team", "link", "t1", "--repo", "o/x"])
        except SystemExit:
            pass
    finally:
        cli.argparse.ArgumentParser.parse_args = orig
    assert seen["repo"] == "PROJ" and seen["gh_repo"] == "o/x"

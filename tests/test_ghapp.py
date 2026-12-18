# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""PBS-26-5：GitHub App 安装核对，用假的 GitHub 响应。"""
import base64, json

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from pbcore import proto
from pbserver import ghapp
from pbserver.store import Store, StoreError

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PEM = KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def test_jwt_signed_and_short_lived():
    t = ghapp.app_jwt("123", PEM, now=1000)
    h, b, sig = t.split(".")
    pad = lambda x: base64.urlsafe_b64decode(x + "=" * (-len(x) % 4))
    body = json.loads(pad(b))
    assert body == {"iat": 940, "exp": 1540, "iss": "123"}
    KEY.public_key().verify(pad(sig), f"{h}.{b}".encode(), padding.PKCS1v15(), hashes.SHA256())


def fake(acct_login, acct_type, repo_ok=True):
    seen = []
    def call(method, path, token, body=None):
        seen.append((method, path, body))
        if path.endswith("/access_tokens"):
            return (201 if repo_ok else 422), {"token": "x"}
        return 200, {"account": {"login": acct_login, "type": acct_type}}
    return call, seen


def test_verify_org_and_repo():
    cfg = lambda: ("1", PEM)
    call, _ = fake("My-Org", "Organization")
    assert ghapp.verify(5, "org", "my-org", call=call, cfg=cfg)["account"] == "My-Org"
    with pytest.raises(ghapp.GhError):
        ghapp.verify(5, "org", "other", call=call, cfg=cfg)
    call, _ = fake("alice", "User")
    with pytest.raises(ghapp.GhError):
        ghapp.verify(5, "org", "alice", call=call, cfg=cfg)          # 个人账号不能当组织
    call, seen = fake("alice", "User")
    ghapp.verify(5, "repo", "alice/proj", call=call, cfg=cfg)
    assert seen[-1][2] == {"repositories": ["proj"], "permissions": {"metadata": "read"}}
    call, _ = fake("alice", "User", repo_ok=False)
    with pytest.raises(ghapp.GhError):
        ghapp.verify(5, "repo", "alice/proj", call=call, cfg=cfg)
    call, _ = fake("bob", "User")
    with pytest.raises(ghapp.GhError):
        ghapp.verify(5, "repo", "alice/proj", call=call, cfg=cfg)


def test_link_state_and_bind(tmp_path):
    st = Store(str(tmp_path / "s.db"), proto.server_config(None))
    a = st.team_create("a@x.com", "A")["org"]; b = st.team_create("b@x.com", "B")["org"]
    s1 = st.team_link(a, "a@x.com", "org", "my-org")["link_state"]
    with pytest.raises(StoreError):
        st.link_by_state(s1, "b@x.com")                              # 非成员
    ln = st.link_by_state(s1, "a@x.com")
    assert st.link_bind(ln["org"], ln["kind"], ln["name"], 77, "my-org", "a@x.com")["state"] == "linked"
    assert st.team_info(a)["links"][0]["state"] == "linked"
    with pytest.raises(StoreError):
        st.link_by_state(s1, "a@x.com")                              # 用过作废
    s2 = st.team_link(b, "b@x.com", "org", "my-org")["link_state"]
    ln = st.link_by_state(s2, "b@x.com")
    with pytest.raises(StoreError):
        st.link_bind(ln["org"], ln["kind"], ln["name"], 77, "my-org", "b@x.com")   # 一个安装只绑一个团队
    s3 = st.team_link(b, "b@x.com", "repo", "bob/p")["link_state"]
    st.db.execute("UPDATE team_links SET created_at=created_at-4000")
    with pytest.raises(StoreError):
        st.link_by_state(s3, "b@x.com")                              # 超过 1 小时
    s4 = st.team_link(b, "b@x.com", "org", "late-org")["link_state"]
    assert st.link_by_state("", "b@x.com")["name"] == "late-org"     # 没带 state：取本人最近一条
    with pytest.raises(StoreError):
        st.link_by_state("", "c@x.com")
    st.close()


def test_discover_and_bind_many(tmp_path):   # WEB-50-1
    cfg = lambda: ("1", PEM)
    def call_user(method, path, token, body=None):
        if path.endswith("/access_tokens"):
            return 201, {"token": "t"}
        if path.startswith("/installation/repositories"):
            return 200, {"repositories": [{"full_name": "alice/a"}, {"full_name": "alice/b"}]}
        return 200, {"account": {"login": "alice", "type": "User"}}
    d = ghapp.discover(9, call=call_user, cfg=cfg)
    assert d["targets"] == [("repo", "alice/a"), ("repo", "alice/b")]
    call_org, _ = fake("Org1", "Organization")
    assert ghapp.discover(9, call=call_org, cfg=cfg)["targets"] == [("org", "Org1")]
    st = Store(str(tmp_path / "s.db"), proto.server_config(None))
    t = st.team_create("a@x.com", "A")["org"]
    s1 = st.team_link(t, "a@x.com", "any", "")["link_state"]
    assert st.team_info(t)["links"] == []                            # 占位行不显示
    ln = st.link_by_state(s1, "a@x.com"); assert ln["kind"] == "any"
    r = st.link_bind_many(t, d["targets"], 9, "alice", "a@x.com")
    assert [(x["name"], x["state"]) for x in st.team_info(t)["links"]] == [("alice/a", "linked"), ("alice/b", "linked")]
    assert r["name"] == "alice/a, alice/b"
    st.close()

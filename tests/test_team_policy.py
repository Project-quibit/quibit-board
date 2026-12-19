"""PB-100 / PB-101：客户端调整组织策略，没答应不提交。"""
from pb import web

TEAM = {"org": "t0123456789ab", "name": "演示", "admin": True, "mode": "site", "fund": 100,
        "people": [{"id": "d1", "name": "alice"}, {"id": "d2", "name": "bob"}]}


def _fake(monkeypatch, team=TEAM):
    sent = []

    def post(op, sess=None, **data):
        sent.append((op, data))
        if op == "state":
            return 200, {"state": {"teams": [dict(team)]}}
        return 200, {"state": {"teams": [dict(team)]}}
    monkeypatch.setattr(web, "post", post)
    monkeypatch.setattr(web, "_load", lambda: {"email": "a@example.com", "sid": "x", "csrf": "y"})
    return sent


def test_show(monkeypatch):
    _fake(monkeypatch)
    r = web.team_policy("show", "t0123456789ab")
    assert r["ok"] and r["team"]["mode"] == "site" and r["locked_self_host"] is False


def test_mode_needs_confirm_then_sends(monkeypatch):
    sent = _fake(monkeypatch)
    r = web.team_policy("mode", "演示", "self_host")
    assert r["error"] == "need_confirm" and "仅自主持协作" in r["change"]
    assert [o for o, _ in sent] == ["state"]
    r = web.team_policy("mode", "演示", "self_host", confirmed=True)
    assert r["ok"] and sent[-1] == ("mode", {"org": "t0123456789ab", "value": "self_host"})


def test_kick_maps_name_and_admin_only(monkeypatch):
    sent = _fake(monkeypatch)
    assert web.team_policy("kick", "演示", "bob", confirmed=True)["ok"]
    assert sent[-1] == ("kick", {"org": "t0123456789ab", "value": "d2"})
    assert web.team_policy("kick", "演示", "carol", confirmed=True)["error"] == "bad_target"
    _fake(monkeypatch, dict(TEAM, admin=False))
    assert web.team_policy("mode", "演示", "github", confirmed=True)["error"] == "admin_only"


def test_fund_maps_to_contribute(monkeypatch):
    sent = _fake(monkeypatch)
    assert web.team_policy("fund", "演示", "abc")["error"] == "bad_amount"
    assert web.team_policy("fund", "演示", "30", confirmed=True)["ok"]
    assert sent[-1][0] == "contribute"

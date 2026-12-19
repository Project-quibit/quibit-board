"""PB-98 / PB-99：本机开关、端口清单、EasyTier 配置。"""
import pytest

from pb import features, tunnel


@pytest.fixture
def pb_dir(tmp_path):
    d = str(tmp_path)
    features.save(d, {"on": {}, "log": []})
    return d


def _on(d):
    assert features.enable(d, "sync", "agent")["ok"]
    assert features.enable(d, "p2p", "agent")["ok"]


def test_p2p_registry_and_off_reply(pb_dir):
    f = features.REGISTRY["p2p"]
    assert f["deps"] == ["sync"] and "暴露真实 IP" in f["what"] and f["ask_only"]
    assert features.check_enable(features.load(pb_dir), "p2p")["error"] == "deps_off"
    r = tunnel.server(pb_dir, True)
    assert r["error"] == "feature_off" and "主动要求" in r["message"]


def test_server_switch_and_lock(pb_dir):
    _on(pb_dir)
    assert tunnel.server(pb_dir, True)["server_off"] is True
    assert tunnel.server(pb_dir, False, locked=True)["error"] == "self_host_locked"
    assert tunnel.status(pb_dir)["server_off"] is True
    assert tunnel.server(pb_dir, False)["server_off"] is False


def test_expose_needs_confirm_and_expires(pb_dir):
    _on(pb_dir)
    r = tunnel.expose(pb_dir, 8080, to=["devB"])
    assert r["error"] == "need_confirm" and "8080" in r["change"] and "devB" in r["change"]
    assert tunnel.status(pb_dir)["expose"] == []
    r = tunnel.expose(pb_dir, 8080, to=["devB"], ttl=3600, confirmed=True, now=1000)
    assert r["ok"] and r["expose"][0]["until"] == 4600
    assert tunnel.status(pb_dir, now=2000)["expose"] and not tunnel.status(pb_dir, now=5000)["expose"]
    assert tunnel.expose(pb_dir, 70000, confirmed=True)["error"] == "bad_port"
    assert tunnel.unexpose(pb_dir, "p8080")["ok"]


def test_args_no_tun_whitelist_and_roles(pb_dir):
    _on(pb_dir)
    tunnel.expose(pb_dir, 8080, confirmed=True, now=1000)
    tunnel.expose(pb_dir, 9000, udp=True, confirmed=True, now=1000)
    tunnel.open_(pb_dir, "devB:5900", 15900)
    d = tunnel.load(pb_dir)
    a = tunnel.args("netabc", "dx", "10.144.0.2", "member", d, {"devB": "10.144.0.3"}, 45110, 41000, now=2000)
    j = " ".join(a)
    assert "--no-tun true" in j and "--no-listener" in j and "--disable-p2p true" in j and "s3cret" not in j
    assert "--tcp-whitelist 45110 8080 --udp-whitelist 9000" in j
    assert "--port-forward tcp://127.0.0.1:15900/10.144.0.3:5900" in j and "stun.cloudflare.com:3478" in j
    h = tunnel.args("netabc", "dx", "10.144.0.2", "host", d, {}, 45110, 41000, now=2000)
    assert "--need-p2p" in h and "--disable-p2p" not in h
    s = " ".join(tunnel.signal_args())
    assert "--relay-network-whitelist --relay-all-peer-rpc true" in s and "--stun-servers --stun-servers-v6" in s


def test_vip_unique():
    taken = set()
    for i in range(300):
        ip = tunnel.vip("dev%d" % i, taken)
        assert ip not in taken and ip.startswith("10.144.") and not ip.endswith((".0", ".255"))
        taken.add(ip)


def test_install_checks_hash(tmp_path):
    assert tunnel.install(str(tmp_path), fetch=lambda u: b"not a zip")["error"] in ("hash_mismatch", "platform_unsupported")


def test_binary_missing(tmp_path):
    assert tunnel.binary(str(tmp_path))["error"] == "easytier_missing"

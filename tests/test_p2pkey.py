"""PBT-2-1：网络密钥端到端加密。"""
from pbcore import objects as O
from pb import p2pkey


def test_wrap_roundtrip_and_signature(tmp_path):
    a, b = str(tmp_path / "a"), str(tmp_path / "b")
    ka, kb = O.Ed25519PrivateKey.generate(), O.Ed25519PrivateKey.generate()
    xb, sb = p2pkey.xpub_signed(b, kb)
    net = p2pkey.new_network()
    devs = [{"machine": "B", "pub": O.pub_bytes(kb), "xpub": xb, "xsig": sb},
            {"machine": "evil", "pub": O.pub_bytes(kb), "xpub": p2pkey.xpub_signed(a, ka)[0], "xsig": sb}]   # 服务器换了公钥
    w = p2pkey.wraps_for(net, devs)
    assert [x["dev"] for x in w] == ["B"] and len(w[0]["ct"]) <= 512
    assert p2pkey.unwrap(b, w[0]["ct"]) == net
    assert p2pkey.xpub_signed(b, kb)[0] == xb   # 密钥持久化

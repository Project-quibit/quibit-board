# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work
"""PBT-2-1：互联网络密钥由设备生成，用每台设备的 X25519 公钥分别加密，服务器只存密文。

- 每台设备一把 X25519 密钥（.git/pb/p2p_x25519.key），公钥用设备 Ed25519 私钥签名后经 p2p.state 报给服务器，
  别的设备核对签名后才给它加密，服务器换不了公钥。
- 密文 = 临时公钥(32) ‖ nonce(12) ‖ AES-GCM(HKDF(ECDH), {network, secret})。
"""
from __future__ import annotations

import json
import os
import secrets

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from pbcore import objects as O

CTX = b"pb-p2p-key-v1"
XPUB_CTX = b"pb-p2p-xpub-v1"


def _raw(k) -> bytes:
    return k.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def load_x25519(pb_dir: str) -> X25519PrivateKey:
    p = os.path.join(pb_dir, "p2p_x25519.key")
    try:
        with open(p, "rb") as f:
            return X25519PrivateKey.from_private_bytes(f.read())
    except (OSError, ValueError):
        k = X25519PrivateKey.generate()
        os.makedirs(pb_dir, exist_ok=True)
        with open(p, "wb") as f:
            f.write(k.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()))
        return k


def xpub_signed(pb_dir: str, priv) -> tuple[bytes, bytes]:
    xp = _raw(load_x25519(pb_dir).public_key())
    return xp, O.sign(priv, XPUB_CTX + xp)


def xpub_ok(ed_pub: bytes, xpub: bytes, sig: bytes) -> bool:
    return bool(xpub) and len(xpub) == 32 and O.verify(ed_pub, sig, XPUB_CTX + xpub)


def new_network() -> dict:
    return {"network": "pb" + secrets.token_hex(8), "secret": secrets.token_urlsafe(32)}


def _kdf(shared: bytes, eph: bytes, to: bytes) -> bytes:
    return HKDF(hashes.SHA256(), 32, salt=eph + to, info=CTX).derive(shared)


def wrap(net: dict, xpub: bytes) -> bytes:
    eph = X25519PrivateKey.generate()
    ep = _raw(eph.public_key())
    key = _kdf(eph.exchange(X25519PublicKey.from_public_bytes(xpub)), ep, xpub)
    nonce = secrets.token_bytes(12)
    body = json.dumps({"network": net["network"], "secret": net["secret"]}).encode()
    return ep + nonce + AESGCM(key).encrypt(nonce, body, CTX)


def unwrap(pb_dir: str, ct: bytes) -> dict:
    me = load_x25519(pb_dir)
    ep, nonce, body = ct[:32], ct[32:44], ct[44:]
    key = _kdf(me.exchange(X25519PublicKey.from_public_bytes(ep)), ep, _raw(me.public_key()))
    return json.loads(AESGCM(key).decrypt(nonce, body, CTX))


def wraps_for(net: dict, devices: list) -> list:
    """devices：[{machine, pub, xpub, xsig}]，只给签名核对通过的设备加密。"""
    return [{"dev": d["machine"], "ct": wrap(net, d["xpub"])} for d in devices
            if d.get("xpub") and xpub_ok(d["pub"], d["xpub"], d.get("xsig") or b"")]

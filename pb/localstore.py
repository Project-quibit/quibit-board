# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 白板协作服务 https://quibit.work

"""本地文件（PBD-11）：配置、状态、设备密钥、待发步、区域日志。只用 JSON 和长度前缀 CBOR（PBA-2-2）。"""

from __future__ import annotations

import json
import os
import struct

from pbcore import cbor, objects as O

CONFIG_DEFAULTS = {
    "server": "",
    "region": "",
    "name": "",
    "tier": "free",
    "window": 0.0,  # 只能把服务器下发的窗口调大（PBD-5-1）
    "offline_flush": 30.0,
    "scan_interval": 60.0,
    "backoff_min": 1.0,
    "backoff_max": 60.0,
    "ping_interval": 25.0,
    "declare_timeout": 1.0,
    "owner_ids": [],         # PBG-33-17：CODEOWNERS 里代表本人的写法（如 @login），另外自动加上 git 的 user.email
    "area_cooldown": 600.0,  # PB-50-3：服务器的值为准，这里只用于离线时
    "area_always": ["设计手册/**", "design/**"],  # PB-41：手册是所有工作区的共同部分
}


def pb_home() -> str:
    return os.environ.get("PB_HOME") or os.path.join(os.path.expanduser("~"), ".pb")


def load_or_create_key(home: str | None = None):
    home = home or pb_home()
    os.makedirs(home, exist_ok=True)
    path = os.path.join(home, "device.key")
    if os.path.exists(path):
        with open(path, "rb") as f:
            return O.priv_from_bytes(f.read())
    priv = O.Ed25519PrivateKey.generate()
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(O.priv_bytes(priv))
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)
    return priv


def write_json(path: str, obj) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def read_json(path: str, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def load_config(pb_dir: str) -> dict:
    cfg = dict(CONFIG_DEFAULTS)
    cfg.update(read_json(os.path.join(pb_dir, "config.json"), {}) or {})
    return cfg


class RecordFile:
    """长度前缀（4 字节大端）CBOR 记录文件。"""

    def __init__(self, path: str):
        self.path = path

    def read_all(self) -> list:
        out = []
        try:
            with open(self.path, "rb") as f:
                data = f.read()
        except OSError:
            return out
        i = 0
        while i + 4 <= len(data):
            n = struct.unpack(">I", data[i:i + 4])[0]
            if i + 4 + n > len(data):
                break  # 末尾半条记录（写到一半断电）：丢弃
            try:
                out.append(cbor.loads(data[i + 4:i + 4 + n], canonical=False))
            except cbor.CBORError:
                break
            i += 4 + n
        return out

    @staticmethod
    def _enc(rec) -> bytes:
        b = cbor.dumps(rec, allow_float=True)
        return struct.pack(">I", len(b)) + b

    def append(self, rec) -> None:
        with open(self.path, "ab") as f:
            f.write(self._enc(rec))
            f.flush()

    def rewrite(self, recs: list) -> None:
        tmp = self.path + ".tmp"
        with open(tmp, "wb") as f:
            for r in recs:
                f.write(self._enc(r))
        os.replace(tmp, self.path)

# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work
"""PB-98 / PB-99 / PBT：互联模式的本机状态、端口清单和 EasyTier 配置。

这里只管本机状态和生成配置；EasyTier 进程由守护进程按 PBT-1-2 拉起。
找不到锁定版本的 easytier-core 时按 PBT-5-3 退回：没关闭与服务器数据交换的设备直连协调服务，关了的只在本机记步。
"""
from __future__ import annotations

import hashlib
import os
import platform
import re
import time

from . import features
from .localstore import read_json, write_json

SIGNAL_URL = "wss://p2p.quibit.work"          # PBT-1-3：服务端信令节点（经 Cloudflare 隧道）
STUN = ["stun.cloudflare.com:3478"]           # PBT-2-3
DEFAULT_TTL = 24 * 3600                        # PBT-3：expose 默认 24 小时到期
EXE = "easytier-core.exe" if os.name == "nt" else "easytier-core"
VERSION = "2.6.4"   # 锁定版本（PBT-1-1），来自 EasyTier 官方 GitHub Releases
RELEASE = "https://github.com/EasyTier/EasyTier/releases/download/v{v}/easytier-{p}-v{v}.zip"
ZIP_SHA256 = {      # 官方发布页给出的压缩包 SHA-256；下载后逐字节核对
    "windows-x86_64": "27af91e270e554709b048bd32327fefd2dfce5062ae1e8701af7550c6f525f84",
    "linux-x86_64": "61b659eaedba658fa66fe47d17e1426cdd77e5d02fa15fed447bb4357c09dfd6",
    "linux-aarch64": "f533ec25a7ea714e09f645615012200278058525795cc3bb690ff011aec1a70f",
    "macos-aarch64": "4be1882d1aa36d31c1d6ba0596f2cf8a097e371f8da124212324b2e0f8df7e4b",
    "macos-x86_64": "89fc28a6e6995259d76ce3f11775220e8a21c760e94df91a6a9db30a69b6982e",
}
KEEP = ("easytier-core", "easytier-core.exe", "easytier-cli", "easytier-cli.exe", "Packet.dll")   # 只留无网卡模式要用的
NAME_RE = re.compile(r"[A-Za-z0-9_.-]{1,32}")
IP_WARNING = "启用后你会向你的协作者暴露真实 IP"   # PB-99-1：给 agent 看的说明只写这一句


def _path(pb_dir: str) -> str:
    return os.path.join(pb_dir, "p2p.json")


def load(pb_dir: str) -> dict:
    d = read_json(_path(pb_dir), None) or {}
    d.setdefault("server_off", False)
    d.setdefault("expose", [])
    d.setdefault("open", [])
    d.setdefault("host", None)
    d.setdefault("peers", {})          # dev -> {name, server_off, direct}
    return d


def save(pb_dir: str, d: dict) -> None:
    os.makedirs(pb_dir, exist_ok=True)
    write_json(_path(pb_dir), d)


def _need_p2p(pb_dir: str):
    if not features.is_on(features.load(pb_dir), "p2p"):
        return features.off_reply("p2p")
    return None


def _prune(d: dict, now: float) -> None:
    d["expose"] = [e for e in d["expose"] if e.get("until", 0) > now]


def plat() -> str:
    m = platform.machine().lower()
    m = {"amd64": "x86_64", "x64": "x86_64", "arm64": "aarch64"}.get(m, m)
    return {"darwin": "macos"}.get(platform.system().lower(), platform.system().lower()) + "-" + m


def bin_dir(home: str | None = None) -> str:
    return os.path.join(home or os.path.join(os.path.expanduser("~"), ".pb"), "bin", f"easytier-{VERSION}", plat())


def binary(base: str | None = None) -> dict:
    """PBT-1-1：找本机装好的锁定版本 easytier-core，核对安装时记下的 SHA-256。"""
    base = base or bin_dir()
    p = os.path.join(base, EXE)
    man = read_json(os.path.join(base, "manifest.json"), None)
    if not os.path.isfile(p) or not man:
        return {"ok": False, "error": "easytier_missing", "platform": plat(),
                "message": "本机还没装点对点组件，操作员答应后执行 pb tunnel install"}
    for name, h in man.get("files", {}).items():
        with open(os.path.join(base, name), "rb") as f:
            if hashlib.sha256(f.read()).hexdigest() != h:
                return {"ok": False, "error": "easytier_unverified", "file": name}
    return {"ok": True, "path": p, "cli": os.path.join(base, "easytier-cli" + (".exe" if os.name == "nt" else "")),
            "version": man.get("version")}


def install(home: str | None = None, fetch=None) -> dict:
    """下载锁定版本的官方压缩包，核对 SHA-256 后只解出需要的文件。fetch(url) -> bytes 供测试替换。"""
    import io
    import zipfile
    p = plat()
    want = ZIP_SHA256.get(p)
    if not want:
        return {"ok": False, "error": "platform_unsupported", "platform": p}
    url = RELEASE.format(v=VERSION, p=p)
    if fetch is None:
        import urllib.request
        def fetch(u):
            with urllib.request.urlopen(u, timeout=120) as r:
                return r.read(80 << 20)
    data = fetch(url)
    if hashlib.sha256(data).hexdigest() != want:
        return {"ok": False, "error": "hash_mismatch", "url": url}
    base = bin_dir(home)
    os.makedirs(base, exist_ok=True)
    files = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            name = info.filename.rsplit("/", 1)[-1]
            if name in KEEP and not info.is_dir():
                blob = z.read(info)
                with open(os.path.join(base, name), "wb") as f:
                    f.write(blob)
                if not name.endswith(".dll"):
                    os.chmod(os.path.join(base, name), 0o755)
                files[name] = hashlib.sha256(blob).hexdigest()
    if EXE not in files:
        return {"ok": False, "error": "bad_archive"}
    write_json(os.path.join(base, "manifest.json"), {"version": VERSION, "url": url, "zip_sha256": want, "files": files})
    return {"ok": True, "version": VERSION, "path": base, "files": sorted(files)}


# ---------------------------------------------------------------- 开关（PB-99-2）

def server(pb_dir: str, off: bool, locked: bool = False) -> dict:
    """关闭 / 打开与服务器数据交换；不需要确认。组织锁定在仅自主持协作时不能打开。"""
    r = _need_p2p(pb_dir)
    if r:
        return r
    if not off and locked:
        return {"ok": False, "error": "self_host_locked",
                "agent_message": "组织管理员选了「仅自主持协作」，不能打开与服务器数据交换。"}
    d = load(pb_dir)
    d["server_off"] = bool(off)
    d["changed_at"] = time.time()
    save(pb_dir, d)
    msg = ("已关闭与服务器数据交换：你不会被选为协作主持者，数据先交给主持；"
           "全员都关时，服务器不再提供手册备份、git 服务和实时大屏。") if off else "已打开与服务器数据交换。"
    return {"ok": True, "server_off": bool(off), "message": msg}


# ---------------------------------------------------------------- 端口（PB-98）

def expose(pb_dir: str, port: int, name: str = "", udp: bool = False, to: list | None = None,
           ttl: int = DEFAULT_TTL, confirmed: bool = False, via: str = "agent", now: float | None = None) -> dict:
    r = _need_p2p(pb_dir)
    if r:
        return r
    if not isinstance(port, int) or not 1 <= port <= 65535:
        return {"ok": False, "error": "bad_port"}
    name = name or f"p{port}"
    if not NAME_RE.fullmatch(name):
        return {"ok": False, "error": "bad_name"}
    ttl = max(60, min(int(ttl), 7 * 24 * 3600))
    who = "、".join(to) if to else "本板全部协作设备"
    change = f"把本机 {'UDP' if udp else 'TCP'} 端口 {port}（{name}）开放给 {who}，{round(ttl / 3600, 1)} 小时后自动撤回。"
    if not confirmed:   # PB-101：agent 讲给操作员听，答应后带 --yes / confirmed=true
        return {"ok": False, "error": "need_confirm", "change": change,
                "agent_message": "把 change 讲给操作员听；操作员答应后再带 --yes（MCP：confirmed=true）执行。"}
    now = time.time() if now is None else now
    d = load(pb_dir)
    _prune(d, now)
    d["expose"] = [e for e in d["expose"] if e["name"] != name]
    d["expose"].append({"name": name, "port": port, "proto": "udp" if udp else "tcp", "to": list(to or []),
                        "until": now + ttl, "confirmed_at": now, "via": via})
    save(pb_dir, d)
    return {"ok": True, "done": change, "expose": d["expose"]}


def unexpose(pb_dir: str, name: str) -> dict:
    d = load(pb_dir)
    n = len(d["expose"])
    d["expose"] = [e for e in d["expose"] if e["name"] != name]
    save(pb_dir, d)
    return {"ok": n != len(d["expose"]), **({} if n != len(d["expose"]) else {"error": "no_such_expose"})}


def open_(pb_dir: str, target: str, local: int = 0) -> dict:
    r = _need_p2p(pb_dir)
    if r:
        return r
    d = load(pb_dir)
    local = local or _free_port()
    d["open"] = [o for o in d["open"] if o["target"] != target]
    d["open"].append({"target": target, "local": local})
    save(pb_dir, d)
    return {"ok": True, "addr": f"127.0.0.1:{local}"}


def close(pb_dir: str, target: str) -> dict:
    d = load(pb_dir)
    n = len(d["open"])
    d["open"] = [o for o in d["open"] if o["target"] != target]
    save(pb_dir, d)
    return {"ok": n != len(d["open"])}


def status(pb_dir: str, now: float | None = None) -> dict:
    d = load(pb_dir)
    _prune(d, time.time() if now is None else now)
    on = features.is_on(features.load(pb_dir), "p2p")
    b = binary() if on else {"ok": False, "error": "p2p_off"}
    return {"ok": True, "p2p": on, "server_off": d["server_off"], "host": d["host"], "role": d.get("role"), "peers": d["peers"],
            "expose": d["expose"], "open": d["open"], "tunnel": "ready" if b["ok"] else b["error"]}


def _free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ---------------------------------------------------------------- 启动参数（PBT-2-3，2026-12-20 05:10 按 2.6.4 实测改为命令行参数）

def vip(dev: str, taken: set | None = None) -> str:
    """组内虚拟 IP：由设备 ID 定出，10.144.x.y；撞了顺延。"""
    n = int(hashlib.sha256(dev.encode()).hexdigest()[:8], 16) % 65000 + 2
    taken = taken or set()
    while n % 256 in (0, 255) or f"10.144.{n // 256}.{n % 256}" in taken:
        n = n + 1 if n < 65280 else 2
    return f"10.144.{n // 256}.{n % 256}"


def args(network: str, alias: str, ip: str, role: str, d: dict, peers_ip: dict, host_port: int, rpc: int,
         signal_url: str = SIGNAL_URL, now: float | None = None) -> list:
    """生成 easytier-core 参数（不含密钥；密钥经环境变量 ET_NETWORK_SECRET 传，不出现在进程命令行）。

    role：host 主持（need-p2p，组员都来和它打洞）；member 组员（disable-p2p，只和主持打洞，组员之间经主持中转）。
    """
    now = time.time() if now is None else now
    exp = [e for e in d.get("expose", []) if e.get("until", 0) > now]
    tcp = sorted({str(host_port)} | {str(e["port"]) for e in exp if e["proto"] == "tcp"})
    udp = sorted({str(e["port"]) for e in exp if e["proto"] == "udp"})
    a = ["--instance-name", network, "--network-name", network, "--hostname", alias, "--ipv4", ip,
         "--no-tun", "true", "--no-listener", "--bind-device", "false", "--peers", signal_url,
         "--disable-ipv6", "true", "--stun-servers", *STUN, "--stun-servers-v6",
         "--encryption-algorithm", "aes-gcm", "--rpc-portal", f"127.0.0.1:{rpc}",
         "--tcp-whitelist", *tcp, "--udp-whitelist", *udp,
         "--need-p2p" if role == "host" else "--disable-p2p", "true"]
    for o in d.get("open", []):
        dev, _, port = o["target"].partition(":")
        if peers_ip.get(dev) and port.isdigit():
            a += ["--port-forward", f"tcp://127.0.0.1:{o['local']}/{peers_ip[dev]}:{port}"]
    return a


def signal_args(listen: str = "ws://127.0.0.1:11010", rpc: int = 15888) -> list:
    """PBT-1-3：服务端信令节点。只听本机 ws（经 Cloudflare 隧道对外），不转数据、不打洞、不做 STUN、不通告 IPv6。"""
    return ["--instance-name", "pbsignal", "--network-name", "pbsignal", "--hostname", "signal", "--listeners", listen,
            "--no-tun", "true", "--bind-device", "false", "--relay-network-whitelist", "--relay-all-peer-rpc", "true",
            "--disable-p2p", "true", "--disable-udp-hole-punching", "true", "--disable-sym-hole-punching", "true",
            "--stun-servers", "--stun-servers-v6", "--disable-ipv6", "true", "--rpc-portal", f"127.0.0.1:{rpc}"]

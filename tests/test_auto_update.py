# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""客户端自动更新（PB-104、PBD-35）：验签、试加载、空闲时替换、重启、回滚。发布源用本机假服务。"""

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from pb import update as U
from pb.ipc import Client
from pbcore import objects as O

from helpers import ROOT
from test_gitlayer import mkrepo

KEY = O.Ed25519PrivateKey.generate()


def pack(root, version, edit=None, drop=()):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for top in ("pb", "pbcore", "pbserver"):
            for f in sorted(os.listdir(os.path.join(root, top))):
                n = f"{top}/{f}"
                if f.endswith(".py") and n not in drop:
                    s = open(os.path.join(root, top, f), encoding="utf-8").read()
                    if n == "pb/__init__.py":
                        s = s.replace(f'"{U.__version__}"', f'"{version}"')
                    z.writestr(n, (edit or {}).get(n, s))
    return b.getvalue()


def release(version, data, sig=True):
    h = hashlib.sha256(data).hexdigest()
    return {"version": version, "sha256": h, "notes": "说明", "sig": O.sign(KEY, U.sign_text(version, h)).hex() if sig else None}


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PB_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("PB_UPDATE_CHECK", "1")
    monkeypatch.setattr(U, "RELEASE_PK", O.pub_bytes(KEY).hex())
    root = tmp_path / "client"
    for d in U.CLIENT_DIRS:
        shutil.copytree(os.path.join(ROOT, d), root / d, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setattr(U, "client_root", lambda: str(root))
    d = U.load()
    d["latest"], d["last_check"] = {"version": "0.98", "date": "", "notes": "", "security": False}, time.time()
    d["auto"] = True                                           # 默认关（PB-104-1），这些用例测开着时的行为
    U.save(d)
    return str(root)


def test_default_is_off(tmp_path, monkeypatch):
    monkeypatch.setenv("PB_HOME", str(tmp_path / "new"))
    monkeypatch.setattr(U, "client_root", lambda: str(tmp_path))
    assert U.load()["auto"] is False and not U.auto_on()
    d = U.load()
    d["latest"], d["last_check"] = {"version": "0.98", "date": "", "notes": "", "security": False}, time.time()
    U.save(d)
    assert "操作员要求时" in U.status_line()["text"] and "0.98" in U.reminder_once(U.check())   # 新版仍会提醒
    (tmp_path / "new" / "update.json").write_text(json.dumps({"auto": True}))
    assert U.auto_on()                                         # 以前装的机器保持原来的设置


def test_switch(home):
    assert U.auto_on()
    assert "自动安装" in U.status_line()["text"] and U.reminder_once(U.check()) is None
    assert U.set_auto(False)["auto"] is False and not U.auto_on()
    assert "操作员要求时" in U.status_line()["text"] and "0.98" in U.reminder_once(U.check())   # 关掉后回到只提醒
    U.set_auto(True)
    os.mkdir(os.path.join(home, ".git"))                       # 从 git 克隆运行：不自动更新
    assert not U.auto_on() and "git pull" in U.reminder_once({**U.check(), "latest": "0.99"})


def test_unsubscribed_stays_off(tmp_path, monkeypatch):
    monkeypatch.setenv("PB_HOME", str(tmp_path / "h2"))
    os.makedirs(tmp_path / "h2")
    (tmp_path / "h2" / "update.json").write_text(json.dumps({"subs": {"client": "off", "skill": "notify", "advanced": "notify"}}))
    assert U.load()["auto"] is False


def test_bad_packages_are_refused(home):
    good = pack(home, "0.98")
    before = open(os.path.join(home, "pb", "cli.py"), "rb").read()
    other = O.sign(O.Ed25519PrivateKey.generate(), U.sign_text("0.98", hashlib.sha256(good).hexdigest())).hex()
    cases = [
        ((release("0.98", good, sig=False), good), "没有签名"),
        (({**release("0.98", good), "sig": other}, good), "签名不对"),
        (({**release("0.97", good), "version": "0.98"}, good), "签名不对"),          # 旧签名不能挪给别的版本号
        ((release("0.98", good), good + b"x"), "签名不对"),
    ]
    bad = pack(home, "0.98", {"pb/cli.py": "import no_such_mod_x\n"})
    cases.append(((release("0.98", bad), bad), "缺少依赖 no_such_mod_x"))
    wrong = pack(home, "0.985")
    cases.append(((release("0.98", wrong), wrong), "不一致"))
    for ret, why in cases:
        r = U.stage(fetch=lambda v, ret=ret: ret)
        assert not r["ok"] and why in r["message"], (why, r)
    assert U.stage(fetch=lambda v: cases[-1][0])["new"] is False                       # 同一原因只提醒一次
    assert "没装上" in U.status_line()["text"]
    assert U.swap()["error"] == "nothing"
    assert open(os.path.join(home, "pb", "cli.py"), "rb").read() == before
    evil = io.BytesIO()
    with zipfile.ZipFile(evil, "w") as z:
        z.writestr("pb/../../out.py", "x")
    with pytest.raises(ValueError):
        U.plan(zipfile.ZipFile(evil), "client", None)


def test_stage_swap_rollback_skip(home, monkeypatch):
    z = pack(home, "0.98")
    assert U.stage(fetch=lambda v: (release("0.98", z), z))["staged"] == "0.98"
    p = U.load()["staged"]["path"]
    keep = open(p, "rb").read()
    open(p, "ab").write(b"tampered")                           # 存着的包被改过：不装
    assert not U.swap()["ok"] and U.disk_version() == U.__version__
    assert U.stage(fetch=lambda v: (release("0.98", z), z))["staged"] == "0.98" and open(p, "rb").read() == keep
    n = {"i": 0}
    real = U._put

    def flaky(dst, data):
        n["i"] += 1
        if n["i"] == 1 and dst.endswith(".py"):
            raise OSError(28, "磁盘满")
        real(dst, data)
    monkeypatch.setattr(U, "_put", flaky)
    r = U.swap()
    assert r["error"] == "write_failed" and U.disk_version() == U.__version__          # 写坏就还原
    monkeypatch.setattr(U, "_put", real)
    U.stage(fetch=lambda v: (release("0.98", z), z))
    assert U.swap()["ok"] and U.disk_version() == "0.98"
    assert U.rollback()["ok"] and U.disk_version() == U.__version__
    assert U.stage(fetch=lambda v: (release("0.98", z), z))["staged"] is None          # 回退过的不再自动装
    assert "操作员要求时" in U.status_line()["text"]
    d = U.load()
    d["latest"]["version"] = "0.99"
    U.save(d)
    z2 = pack(home, "0.99")
    assert U.stage(fetch=lambda v: (release("0.99", z2), z2))["staged"] == "0.99"     # 更新的版本照常


def test_repair_missing_dir(home):
    """BH-82：0.5.x 升上来缺 pbserver，用同一版的包补齐；齐了就不再取。"""
    cur = U.__version__
    z = pack(home, cur)
    d = U.load()
    d["latest"]["version"] = cur
    U.save(d)
    get = lambda v: (release(cur, z), z)
    assert U.stage(fetch=get)["staged"] is None and not U.incomplete()
    shutil.rmtree(os.path.join(home, "pbserver"))
    assert U.incomplete() == ["pbserver"] and U.due()
    U.set_auto(False)
    assert "pbserver" in U.welcome({})
    U.set_auto(True)
    seen = {}
    d = U.load()
    d.pop("auto_told")
    U.save(d)
    assert "自动更新开着" in U.welcome(seen) and "自动更新开着" in U.welcome(seen)      # 没送到就还会再说
    assert U.stage(fetch=get)["staged"] == cur and U.swap()["ok"]
    assert "自动更新开着" in U.welcome(seen)
    U.welcomed(seen)
    assert U.welcome(seen) is None
    assert not U.incomplete() and not U.due() and "just" not in U.load()


def test_daemon_updates_itself_when_idle(tmp_path):
    """真进程：守护进程从假发布源下载 0.98，声明中不动，空闲后换上并重启，第一个 agent 收到说明。"""
    root = tmp_path / "client"
    for d in U.CLIENT_DIRS:
        shutil.copytree(os.path.join(ROOT, d), root / d, ignore=shutil.ignore_patterns("__pycache__"))
    box = {}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            b = box["zip"] if self.path.endswith(".zip") else json.dumps(box["rel"]).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
    web = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{web.server_port}"
    up = root / "pb" / "update.py"
    s = up.read_text(encoding="utf-8")
    s = s.replace(f'API = "{U.API}"', f'API = "{base}"').replace(U.RELEASE_PK, O.pub_bytes(KEY).hex())
    assert base in s
    up.write_text(s, encoding="utf-8")
    z = box["zip"] = pack(str(root), "0.98")
    r = release("0.98", z)
    box["rel"] = {"tag_name": "v0.98", "published_at": "2027-01-01T00:00:00Z",
                  "body": f"新功能\n客户端包 SHA-256：{r['sha256']}\n客户端包签名：{r['sig']}\n",
                  "assets": [{"name": "c.zip", "browser_download_url": base + "/c.zip", "size": len(z)}]}
    repo = str(mkrepo(tmp_path / "repo"))
    env = dict(os.environ, PB_HOME=str(tmp_path / "home"), PYTHONPATH=str(root), PB_UPDATE_CHECK="1")
    subprocess.run([sys.executable, "-m", "pb", "--repo", repo, "--json", "init", "--server", "ws://127.0.0.1:9",
                    "--region", "r", "--name", "m"], cwd=root, env=env, check=True, stdout=subprocess.DEVNULL)
    subprocess.run([sys.executable, "-m", "pb", "--repo", repo, "update", "auto", "on"], cwd=root, env=env, check=True, stdout=subprocess.DEVNULL)
    cp = os.path.join(repo, ".git", "pb", "config.json")
    cfg = json.load(open(cp, encoding="utf-8"))
    cfg.update(update_tick=0.3, update_quiet=1.0)
    json.dump(cfg, open(cp, "w", encoding="utf-8"))
    log = open(tmp_path / "d.log", "ab")
    proc = subprocess.Popen([sys.executable, "-m", "pb", "--repo", repo, "daemon"], cwd=root, env=env,
                            stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    c = Client(repo, autostart=False, timeout=30)

    def until(f, t=40):
        end = time.time() + t
        while time.time() < end:
            try:
                v = f()
            except Exception:
                v = None
            if v:
                return v
            time.sleep(0.1)
        raise AssertionError("timeout\n" + open(tmp_path / "d.log", encoding="utf-8", errors="replace").read()[-2000:])
    try:
        pid = until(lambda: c.call("ping")["pid"])
        assert c.call("declare", lane="a", intent="改一个文件", files=["x.txt"])["ok"]   # 声明着：先不换
        home = tmp_path / "home" / "update.json"
        until(lambda: json.loads(home.read_text(encoding="utf-8")).get("staged"))
        time.sleep(2.5)
        assert c.call("ping")["pid"] == pid and '"0.98"' not in (root / "pb" / "__init__.py").read_text(encoding="utf-8")
        open(os.path.join(repo, "x.txt"), "w").write("1\n")
        assert c.call("commit", lane="a", intent="改一个文件", files=["x.txt"])["ok"]
        pid2 = until(lambda: (lambda p: p if p != pid else None)(c.call("ping")["pid"]))
        assert pid2 != pid and proc.wait(10) == 0
        assert '"0.98"' in (root / "pb" / "__init__.py").read_text(encoding="utf-8")
        st = c.call("status", lane="b")
        assert any("客户端已自动更新" in m["text"] and "0.98" in m["text"] for m in st["inbox"]), st["inbox"]
        assert st["update"] is None
        c.call("shutdown")
    finally:
        web.shutdown()
        proc.poll() is None and proc.kill()
        log.close()

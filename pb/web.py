# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""登录官网与团队管理（PB-69）：和网页同一套 Cookie 会话，只用标准库。"""

from __future__ import annotations

import json
import os
import re
import socket
import time
import urllib.error
import urllib.request

from .localstore import load_or_create_key, pb_home

UA = "quibit-pb/0.2"
LOGIN_WAIT = 600


def site() -> str:
    return (os.environ.get("PB_SITE") or "https://quibit.work").rstrip("/")


def _path() -> str:
    return os.path.join(pb_home(), "web.json")


def _load() -> dict:
    try:
        with open(_path(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) and d.get("site") == site() else {}
    except (OSError, ValueError):
        return {}


def _save(d: dict) -> None:
    os.makedirs(pb_home(), exist_ok=True)
    p = _path()
    tmp = p + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(dict(d, site=site()), f)
    os.replace(tmp, p)
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass


def _cookie_from(headers) -> str | None:
    for v in headers.get_all("Set-Cookie") or []:
        m = re.match(r"\s*qsid=([^;]*)", v)
        if m:
            return m.group(1) or None
    return None


def _fresh_session() -> dict:
    req = urllib.request.Request(site() + "/", headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=15) as r:
        html = r.read().decode("utf-8", "replace")
        sid = _cookie_from(r.headers)
    m = re.search(r'<meta name="csrf" content="([^"]+)"', html)
    if not sid or not m:
        raise RuntimeError("网站没有返回会话")
    return {"sid": sid, "csrf": m.group(1)}


def post(op: str, sess: dict | None = None, **data) -> tuple[int, dict]:
    sess = sess or _load()
    if not sess.get("sid"):
        return 401, {}
    body = json.dumps(dict(data, op=op)).encode()
    req = urllib.request.Request(site() + "/", data=body, method="POST", headers={
        "User-Agent": UA, "Content-Type": "application/json", "X-CSRF-Token": sess["csrf"],
        "Cookie": "qsid=" + sess["sid"]})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, {}
    except (urllib.error.URLError, OSError, ValueError):
        return 0, {}


# ---------------------------------------------------------------- 登录

def login_start(email: str) -> dict:
    sess = _fresh_session()
    st, r = post("mail.challenge", sess, email=email)
    if st != 200 or "code" not in r:
        return {"ok": False, "error": {400: "bad_email", 429: "too_many"}.get(st, "unavailable")}
    _save(dict(sess, pending=email, deadline=time.time() + min(LOGIN_WAIT, r.get("ttl") or LOGIN_WAIT)))
    return {"ok": True, "state": "pending", "send_from": email, "send_to": r["to"], "subject": r["code"],
            "agent_message": f"请操作员用 {email} 给 {r['to']} 发一封邮件，主题写 {r['code']}，正文随意。"
                             "只在操作员本人发起登录时发送。发完后调用 poll。"}


def login_poll(device_name: str = "") -> dict:
    sess = _load()
    if not sess.get("pending"):
        return {"ok": bool(sess.get("email")), "state": "ok" if sess.get("email") else "none", "email": sess.get("email")}
    st, r = post("mail.poll", sess)
    status = r.get("status") if st == 200 else ("none" if st in (401, 403) else "unavailable")
    if status == "ok":
        email = sess.pop("pending")
        sess.pop("deadline", None)
        sess["email"] = (r.get("state") or {}).get("account", {}).get("label") or email
        _save(sess)
        enr = enroll_this_device(device_name)
        return {"ok": True, "state": "ok", "email": sess["email"], "device": enr}
    if status == "pending" and time.time() < sess.get("deadline", 0):
        return {"ok": False, "state": "pending"}
    if status in ("expired", "locked", "none") or time.time() >= sess.get("deadline", 0):
        sess.pop("pending", None)
        _save(sess)
        return {"ok": False, "state": status if status != "pending" else "expired"}
    return {"ok": False, "state": status}


def login_wait(email: str, device_name: str = "", say=print) -> dict:
    r = login_start(email)
    if not r.get("ok"):
        return r
    say(f"请用 {email} 给 {r['send_to']} 发一封邮件，主题：{r['subject']}（正文随意）。等待来信，Ctrl+C 取消……")
    while True:
        time.sleep(3)
        p = login_poll(device_name)
        if p["state"] != "pending":
            return p


def logout() -> dict:
    sess = _load()
    if sess.get("sid"):
        post("logout", sess)
    try:
        os.remove(_path())
    except OSError:
        pass
    return {"ok": True}


def whoami() -> dict:
    sess = _load()
    if not sess.get("email"):
        return {"ok": False, "error": "not_logged_in"}
    st, r = post("state", sess)
    if st == 401:
        return {"ok": False, "error": "session_expired"}
    return {"ok": st == 200, "email": sess["email"], "teams": (r.get("state") or {}).get("teams")}


def enroll_this_device(name: str = "") -> dict:
    from pbcore import objects as O

    priv = load_or_create_key()
    pub = O.pub_bytes(priv).hex()
    st, r = post("device.enroll", arg=pub, name=(name or socket.gethostname() or "device")[:40])
    return {"ok": st == 200 and "machine" in r, "machine": r.get("machine"), "error": r.get("error")}


# ---------------------------------------------------------------- 团队

def _need() -> dict | None:
    if not _load().get("email"):
        return {"ok": False, "error": "not_logged_in", "agent_message": "还没登录官网：先运行 pb login <邮箱>（MCP：web_login start）。"}
    return None


def _res(st: int, r: dict, keep=()) -> dict:
    if st == 401:
        return {"ok": False, "error": "session_expired", "agent_message": "官网登录已失效，请重新 pb login。"}
    if st == 429:
        return {"ok": False, "error": "too_many"}
    if st != 200:
        return {"ok": False, "error": "unavailable" if st in (0, 503) else f"http_{st}"}
    if "error" in r:
        return {"ok": False, "error": r["error"]}
    out = {"ok": True}
    for k in keep:
        if k in r:
            out[k] = r[k]
    if "state" in r and isinstance(r["state"], dict):
        out["teams"] = r["state"].get("teams")
    return out


def team(action: str, arg: str = "", kind: str = "", name: str = "") -> dict:
    e = _need()
    if e:
        return e
    if action == "list":
        st, r = post("state")
        return _res(st, {"state": r.get("state") or {}} if st == 200 else r)
    if action == "create":
        return _res(*post("team.create", arg=arg))
    if action == "join":
        return _res(*post("team.join", arg=arg))
    if action == "invite":
        return _res(*post("team.invite", arg=arg), keep=("code", "expires_at"))
    if action == "leave":   # WEB-48
        return _res(*post("team.leave", arg=arg), keep=("rejoin_until",))
    if action == "link":
        kind = kind or "any"
        return _res(*post("team.link", org=arg, kind=kind, name=name or "*"),
                    keep=("kind", "name", "state", "install_url", "url", "head", "updated"))
    return {"ok": False, "error": "bad_action"}


# ---------------------------------------------------------------- 组织策略（PB-100）

POLICY_OPS = ("show", "mode", "kick", "fund", "plan")
MODES = {"site": "本站同步代码", "github": "GitHub 协调同步代码", "manual": "只同步手册",
         "self_host": "仅自主持协作（全组织不和服务器交换数据，服务器不提供手册备份、git 服务和实时大屏）"}


def _team_of(org: str) -> tuple[dict | None, dict | None]:
    st, r = post("state")
    res = _res(st, {"state": r.get("state") or {}} if st == 200 else r)
    if not res.get("ok"):
        return None, res
    for t in res.get("teams") or []:
        if t.get("org") == org or t.get("name") == org:
            return t, None
    return None, {"ok": False, "error": "no_such_team", "agent_message": f"不在团队 {org} 里；pb team list 查看。"}


def _describe(op: str, t: dict, value: str) -> str:
    name = t.get("name") or t.get("org")
    if op == "mode":
        return f"把团队「{name}」的同步方式从「{MODES.get(t.get('mode'), t.get('mode'))}」改为「{MODES.get(value, value)}」，影响全组织。"
    if op == "kick":
        return f"把 {value} 移出团队「{name}」，24 小时内不能凭原邀请码回来。"
    if op == "fund":
        return f"从你的钱包往团队「{name}」的资金池贡献 {value} 积分。"
    return f"用团队「{name}」的资金池开通或续期付费版（{'周' if value == 'week' else '月'}）。"


def team_policy(op: str, org: str, value: str = "", confirmed: bool = False) -> dict:
    """PB-100：查看和调整组织策略；改动带 confirmed 才提交（PB-101：agent 问过操作员、答应后带上）。"""
    if not org:
        return {"ok": False, "error": "need_team"}
    t, err = _team_of(org)
    if err:
        return err
    if op == "show":
        keys = ("org", "name", "members", "regions", "links", "admin", "mode", "fund", "plan", "expiry", "exempt", "people")
        return {"ok": True, "team": {k: t.get(k) for k in keys}, "mode_title": MODES.get(t.get("mode"), t.get("mode")),
                "locked_self_host": t.get("mode") == "self_host"}
    if op == "mode" and value not in MODES:
        return {"ok": False, "error": "bad_mode", "modes": list(MODES)}
    if op == "plan" and value not in ("week", "month"):
        return {"ok": False, "error": "bad_plan"}
    if op == "fund" and not (value.isdigit() and int(value) > 0):
        return {"ok": False, "error": "bad_amount"}
    if op in ("mode", "kick") and not t.get("admin"):
        return {"ok": False, "error": "admin_only", "agent_message": "只有团队管理员能改同步方式和踢人（PB-70-4）。"}
    send = value
    if op == "kick":
        hit = [p for p in t.get("people") or [] if value in (p.get("name"), p.get("id"))]
        if len(hit) != 1:
            return {"ok": False, "error": "bad_target", "people": [p.get("name") for p in t.get("people") or []]}
        send = hit[0]["id"]
    desc = _describe(op, t, value)
    if not confirmed:
        return {"ok": False, "error": "need_confirm", "change": desc,
                "agent_message": "把 change 讲给操作员听；操作员答应后再带 --yes（MCP：confirmed=true）执行（PB-101）。"}
    r = _res(*post({"fund": "contribute"}.get(op, op), org=t["org"], value=send))
    if r.get("ok"):
        r["done"] = desc
    return r

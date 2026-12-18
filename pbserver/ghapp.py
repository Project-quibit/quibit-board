# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""GitHub App 安装核对（PBS-26-5）：签 JWT、读安装信息、确认仓库在这次安装里。只读，令牌不落盘。"""

from __future__ import annotations

import base64
import json
import os
import time
import urllib.error
import urllib.request

API = "https://api.github.com"
UA = "quibit-board-server"


class GhError(Exception):
    pass


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def app_jwt(app_id: str, key_pem: bytes, now: float | None = None) -> str:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    now = int(now if now is not None else time.time())
    head = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    body = _b64(
        json.dumps({"iat": now - 60, "exp": now + 540, "iss": str(app_id)}).encode()
    )
    key = serialization.load_pem_private_key(key_pem, password=None)
    sig = key.sign(f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{head}.{body}.{_b64(sig)}"


def _call(
    method: str, path: str, token: str, body: dict | None = None, opener=None
) -> tuple[int, dict]:
    req = urllib.request.Request(
        API + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": UA,
            **({"Content-Type": "application/json"} if body is not None else {}),
        },
    )
    try:
        with (opener or urllib.request.urlopen)(req, timeout=20) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, {}
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise GhError("unreachable") from e


def config() -> tuple[str, bytes]:
    app_id, path = os.environ.get("QUIBIT_GH_APP_ID"), os.environ.get("QUIBIT_GH_KEY")
    if not app_id or not path:
        raise GhError("app not configured")
    with open(path, "rb") as f:
        return app_id, f.read()


def verify(installation_id: int, kind: str, name: str, call=_call, cfg=config) -> dict:
    """确认安装 installation_id 覆盖 kind:name。返回 {"account": 登录名, "type": 账号类型}。"""
    app_id, pem = cfg()
    jwt = app_jwt(app_id, pem)
    st, inst = call("GET", f"/app/installations/{int(installation_id)}", jwt)
    if st != 200:
        raise GhError("installation not found")
    acct = inst.get("account") or {}
    login, typ = acct.get("login") or "", acct.get("type") or ""
    if kind == "org":
        if typ != "Organization" or login.lower() != name.lower():
            raise GhError("installation account mismatch")
    elif kind == "repo":
        owner, _, repo = name.partition("/")
        if login.lower() != owner.lower():
            raise GhError("installation account mismatch")
        st, _tok = call(
            "POST",
            f"/app/installations/{int(installation_id)}/access_tokens",
            jwt,
            {"repositories": [repo], "permissions": {"metadata": "read"}},
        )
        if st != 201:
            raise GhError("repository not in installation")
    else:
        raise GhError("bad kind")
    return {"account": login, "type": typ}


def discover(installation_id: int, call=_call, cfg=config, limit: int = 20) -> dict:
    """WEB-50-1：不填名字时读这次安装装在哪里。组织 → 关联组织；个人账号 → 关联选中的仓库（最多 limit 个）。"""
    app_id, pem = cfg()
    jwt = app_jwt(app_id, pem)
    st, inst = call("GET", f"/app/installations/{int(installation_id)}", jwt)
    if st != 200:
        raise GhError("installation not found")
    acct = inst.get("account") or {}
    login, typ = acct.get("login") or "", acct.get("type") or ""
    if typ == "Organization":
        return {"account": login, "type": typ, "targets": [("org", login)]}
    st, tok = call(
        "POST",
        f"/app/installations/{int(installation_id)}/access_tokens",
        jwt,
        {"permissions": {"metadata": "read"}},
    )
    if st != 201 or not tok.get("token"):
        raise GhError("installation not found")
    st, r = call(
        "GET", f"/installation/repositories?per_page={int(limit)}", tok["token"]
    )
    if st != 200:
        raise GhError("unreachable")
    repos = [
        x.get("full_name") for x in (r.get("repositories") or []) if x.get("full_name")
    ][:limit]
    if not repos:
        raise GhError("no repositories")
    return {"account": login, "type": typ, "targets": [("repo", n) for n in repos]}


# PB-70. Use the GitHub App client ID, never the numeric app ID.
def device(path, **fields):
    client = os.getenv("QUIBIT_GH_CLIENT_ID")
    if not client:
        status, app = _call("GET", "/app", app_jwt(*config()))
        client = app.get("client_id") if status == 200 else None
        if not client:
            raise GhError("client id missing")
    req = urllib.request.Request(
        "https://github.com/login/" + path,
        data=json.dumps(dict(client_id=client, **fields)).encode(),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": UA,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as res:
            return json.load(res)
    except (OSError, ValueError) as ex:
        raise GhError("unreachable") from ex


def identity(db, a, start):
    import sqlite3
    from datetime import datetime
    from .member import month, profile

    now = time.time()
    if start:
        d = device("device/code")
        if not d.get("device_code"):
            raise GhError("device flow disabled")
        delay = max(5, d.get("interval", 5))
        db.execute(
            "INSERT OR REPLACE INTO device_login VALUES(?,?,?,?,?)",
            (a, d["device_code"], now + d["expires_in"], now + delay, delay),
        )
        return dict(code=d["user_code"], delay=delay)
    row = db.execute("SELECT * FROM device_login WHERE account=?", (a,)).fetchone()
    if not row or row["until"] < now:
        raise GhError("expired")
    if not db.execute(
        "UPDATE device_login SET next=? WHERE account=? AND next<=? AND code=?",
        (now + row["delay"], a, now, row["code"]),
    ).rowcount:
        return dict(pending=True, delay=row["delay"])
    d = device(
        "oauth/access_token",
        device_code=row["code"],
        grant_type="urn:ietf:params:oauth:grant-type:device_code",
    )
    if d.get("error") in ("authorization_pending", "slow_down"):
        delay = row["delay"] + (5 if d["error"] == "slow_down" else 0)
        db.execute(
            "UPDATE device_login SET delay=?, next=? WHERE account=? AND code=?",
            (delay, now + delay, a, row["code"]),
        )
        return dict(pending=True, delay=delay)
    if not db.execute(
        "DELETE FROM device_login WHERE account=? AND code=?", (a, row["code"])
    ).rowcount:
        raise GhError("expired")
    token = d.get("access_token")
    if not token:
        raise GhError("denied")
    status, user = _call("GET", "/user", token)
    if status != 200:
        raise GhError("identity unavailable")
    eligible = False
    if (
        month(
            datetime.fromisoformat(
                user["created_at"].replace("Z", "+00:00")
            ).timestamp(),
            6,
        )
        <= now
    ):
        status, counts = _call(
            "GET", "/search/commits?q=author:" + user["login"] + "&per_page=1", token
        )
        eligible = status == 200 and counts.get("total_count", 0) >= 10
    profile(db, a)
    try:
        if not db.execute(
            """UPDATE profiles SET github=?,login=?,qualified=? WHERE account=?
           AND (github IS NULL OR github=?)""",
            (user["id"], user["login"], int(eligible), a, user["id"]),
        ).rowcount:
            raise GhError("already bound")
    except sqlite3.IntegrityError:
        raise GhError("already bound") from None
    return dict(login=user["login"], qualified=eligible)


def refresh(db, org):
    from .member import policy

    installs = db.execute(
        "SELECT installation_id,name FROM team_link_install WHERE org_id=? AND kind='org'",
        (org,),
    ).fetchall()
    if not installs:
        return
    jwt = app_jwt(*config())
    ids = set()
    for inst, name in installs:
        status, r = _call(
            "POST",
            f"/app/installations/{inst}/access_tokens",
            jwt,
            {"permissions": {"members": "read"}},
        )
        if status != 201:
            raise GhError("members permission required")
        page = 1
        while True:
            status, rows = _call(
                "GET",
                f"/orgs/{name}/members?role=admin&per_page=100&page={page}",
                r["token"],
            )
            if status != 200:
                raise GhError("owner sync failed")
            ids.update(u["id"] for u in rows)
            if len(rows) < 100:
                break
            page += 1
    policy(db, org)
    db.execute(
        "UPDATE policy SET owners=?,checked=? WHERE org=?",
        (json.dumps(sorted(ids)), time.time(), org),
    )


def refresh_due(db, account=None):
    for (org,) in db.execute(
        """SELECT DISTINCT i.org_id FROM team_link_install i LEFT JOIN policy p ON p.org=i.org_id
        WHERE i.kind='org' AND ((? IS NULL AND coalesce(p.checked,0)<?) OR
        i.org_id IN (SELECT org_id FROM org_members WHERE account_id=?))""",
        (account, time.time() - 86400, account),
    ).fetchall():
        try:
            refresh(db, org)
        except (GhError, OSError, ValueError):
            continue

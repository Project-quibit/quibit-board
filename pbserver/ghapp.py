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
    body = _b64(json.dumps({"iat": now - 60, "exp": now + 540, "iss": str(app_id)}).encode())
    key = serialization.load_pem_private_key(key_pem, password=None)
    sig = key.sign(f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{head}.{body}.{_b64(sig)}"


def _call(method: str, path: str, token: str, body: dict | None = None, opener=None) -> tuple[int, dict]:
    req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
                                          "X-GitHub-Api-Version": "2022-11-28", "User-Agent": UA,
                                          **({"Content-Type": "application/json"} if body is not None else {})})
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
    acct = (inst.get("account") or {})
    login, typ = acct.get("login") or "", acct.get("type") or ""
    if kind == "org":
        if typ != "Organization" or login.lower() != name.lower():
            raise GhError("installation account mismatch")
    elif kind == "repo":
        owner, _, repo = name.partition("/")
        if login.lower() != owner.lower():
            raise GhError("installation account mismatch")
        st, _tok = call("POST", f"/app/installations/{int(installation_id)}/access_tokens", jwt,
                        {"repositories": [repo], "permissions": {"metadata": "read"}})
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
    st, tok = call("POST", f"/app/installations/{int(installation_id)}/access_tokens", jwt, {"permissions": {"metadata": "read"}})
    if st != 201 or not tok.get("token"):
        raise GhError("installation not found")
    st, r = call("GET", f"/installation/repositories?per_page={int(limit)}", tok["token"])
    if st != 200:
        raise GhError("unreachable")
    repos = [x.get("full_name") for x in (r.get("repositories") or []) if x.get("full_name")][:limit]
    if not repos:
        raise GhError("no repositories")
    return {"account": login, "type": typ, "targets": [("repo", n) for n in repos]}

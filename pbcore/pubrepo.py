# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""PB-83 / PBS-31：关联公开仓。只读引用，用托管方的公开 API 核对仓库存在且公开。

新增托管：在 HOSTS 里加一项（解析正则、API 地址、从响应里取 head / updated / 是否公开）。
"""

import json
import re
import urllib.parse
import urllib.request

_SEG = r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}"


class PubRepoError(Exception):
    pass


def _hf(m):
    kind, rid = m.group("kind") or "models", m.group("id")
    api = {"datasets": "datasets", "models": "models", "spaces": "spaces"}[kind]
    web = f"https://huggingface.co/{'' if kind == 'models' else kind + '/'}{rid}"
    return f"hf:{kind}/{rid}", web, [f"https://huggingface.co/api/{api}/{rid}"]


def _hf_read(docs):
    d = docs[0]
    if d.get("private") or d.get("gated") not in (None, False):
        return None
    return {"head": d.get("sha") or "", "updated": d.get("lastModified") or ""}


def _gh(m):
    rid = m.group("id")
    return f"gh:{rid}", f"https://github.com/{rid}", [f"https://api.github.com/repos/{rid}"]


def _gh_read(docs):
    d = docs[0]
    if d.get("private") or d.get("visibility", "public") != "public":
        return None
    return {"head": d.get("default_branch", "") + "@" + (d.get("pushed_at") or ""), "updated": d.get("pushed_at") or ""}


def _gl(m):
    rid = m.group("id")
    return f"gl:{rid}", f"https://gitlab.com/{rid}", [
        "https://gitlab.com/api/v4/projects/" + urllib.parse.quote(rid, safe="")]


def _gl_read(docs):
    d = docs[0]
    if d.get("visibility") != "public":
        return None
    return {"head": d.get("default_branch", "") + "@" + (d.get("last_activity_at") or ""),
            "updated": d.get("last_activity_at") or ""}


OWNER_NAME = rf"{_SEG}/{_SEG}"
HOSTS = [   # (简写正则, 网址正则, 规范化, 读响应)
    (rf"hf:(?:(?P<kind>datasets|models|spaces)/)?(?P<id>{OWNER_NAME})",
     rf"https://huggingface\.co/(?:(?P<kind>datasets|spaces)/|(?!(?:datasets|spaces|models|api|docs|settings|organizations)/))(?P<id>{OWNER_NAME})", _hf, _hf_read),
    (rf"gh:(?P<id>{OWNER_NAME})", rf"https://github\.com/(?P<id>{OWNER_NAME})", _gh, _gh_read),
    (rf"gl:(?P<id>{_SEG}(?:/{_SEG}){{1,4}})", rf"https://gitlab\.com/(?P<id>{_SEG}(?:/{_SEG}){{1,4}})", _gl, _gl_read),
]
API_HOSTS = {"huggingface.co", "api.github.com", "gitlab.com"}


def parse(text: str):
    """网址或简写 → (规范名, 网页地址, API 地址列表, 读响应函数)。"""
    t = (text or "").strip()
    t = re.sub(r"(?:\.git)?/*$", "", t)
    t = re.sub(r"/(?:tree|blob|resolve)/.*$", "", t) if t.startswith("https://") else t
    for short, url, norm, read in HOSTS:
        m = re.fullmatch(short, t) or re.fullmatch(url, t)
        if m:
            name, web, apis = norm(m)
            return name, web, apis, read
    raise PubRepoError("unsupported")


def _fetch(url):
    host = urllib.parse.urlsplit(url).hostname
    if host not in API_HOSTS:
        raise PubRepoError("host")

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    opener = urllib.request.build_opener(NoRedirect)
    req = urllib.request.Request(url, headers={"User-Agent": "quibit-board", "Accept": "application/json"})
    try:
        with opener.open(req, timeout=10) as r:
            return json.loads(r.read(1 << 20))
    except urllib.error.HTTPError as e:
        raise PubRepoError("not found" if e.code in (401, 403, 404) else "unavailable")
    except (OSError, ValueError):
        raise PubRepoError("unavailable")


def check(text: str, fetch=_fetch) -> dict:
    name, web, apis, read = parse(text)
    info = read([fetch(u) for u in apis])
    if info is None:
        raise PubRepoError("not public")
    return {"name": name, "url": web, "head": str(info["head"])[:80], "updated": str(info["updated"])[:40]}

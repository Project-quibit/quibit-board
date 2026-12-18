# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""上报前的密钥扫描（PBG-33-9）。规则自己编写，思路参照 gitleaks：按文件名和内容两类规则。

命中的文件：这一步只发文件名、哈希和行号，补丁里扣掉它的内容，并提示本人。
"""
from __future__ import annotations

import re

# 只同步文件名和哈希的文件
NAME_RULES = [
    re.compile(r"(^|/)\.env(\.[^/]*)?$"),
    re.compile(r"\.(pem|key|p12|pfx|jks|keystore|ppk)$", re.I),
    re.compile(r"(^|/)id_(rsa|dsa|ecdsa|ed25519)(\.pub)?$"),
    re.compile(r"(^|/)(credentials|secrets?)(\.[a-z]+)?$", re.I),
    re.compile(r"(^|/)\.(npmrc|pypirc|netrc)$"),
]

# 内容规则：(名称, 正则)
CONTENT_RULES = [
    ("private_key", re.compile(r"-----BEGIN ([A-Z ]+ )?PRIVATE KEY-----")),
    ("aws_access_key", re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})\b")),
    ("slack_token", re.compile(r"\bxox[abpors]-[A-Za-z0-9-]{10,}\b")),
    ("openai_like_key", re.compile(r"\bsk-(proj-|ant-)?[A-Za-z0-9_-]{32,}\b")),
    ("hf_token", re.compile(r"\bhf_[A-Za-z0-9]{30,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("stripe_key", re.compile(r"\b[rs]k_live_[0-9a-zA-Z]{20,}\b")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
    ("assigned_secret", re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key|access[_-]?token)\b\s*[:=]\s*['\"][^'\"\s]{12,}['\"]")),
]


def name_hit(path: str) -> bool:
    return any(r.search(path) for r in NAME_RULES)


def content_hits(text: str) -> list:
    """补丁里新增的行（以 + 开头）命中的规则名。删掉的行不算：删密钥是好事。"""
    added = "\n".join(l[1:] for l in text.splitlines() if l.startswith("+") and not l.startswith("+++"))
    return [n for n, r in CONTENT_RULES if r.search(added)]


def scrub_patches(patches: dict) -> tuple:
    """返回 (清理后的补丁, {路径: [命中的规则]})。"""
    out, flagged = {}, {}
    for p, text in patches.items():
        hits = (["sensitive_file"] if name_hit(p) else []) + content_hits(text or "")
        if hits:
            flagged[p] = hits
        else:
            out[p] = text
    return out, flagged

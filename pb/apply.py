# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""PBD-20 / PBD-34. Validate, merge and write one signed text change."""

import os
import subprocess
import tempfile
from pathlib import Path, PureWindowsPath
from .gitlayer import blob_id
from pbcore import content, globs


def protected(root, path):
    patterns = [
        ".github/**",
        ".gitlab*",
        "**/Makefile",
        "**/*.ps1",
        "**/*.sh",
        "**/*.cmd",
        "**/*.bat",
        "**/package.json",
        "**/setup.py",
        "**/build.rs",
        "**/AGENTS.md",
        "**/CLAUDE.md",
        "**/SKILL.md",
        "**/.env*",
        "**/*.pem",
        ".claude/**",
        ".codex/**",
        "skill/**",
        "scripts/**",
        "**/.gitattributes",
        "**/hooks/**",
        "**/prompts/**",
    ]
    p = Path(root) / ".pb" / "protected"
    if p.resolve() == p and p.is_file() and p.stat().st_size < 8192:
        patterns.extend(p.read_text(encoding="utf8", errors="replace").splitlines())
    return any(globs.match(g.strip(), path) for g in patterns)


def target(root, path, create=False):
    p = Path(root).resolve()
    for part in path.split("/"):
        if (
            not part
            or part.rstrip(". ") != part
            or part.casefold() in (".git", ".pb", "git~1")
            or any(c in part for c in "\\:\0")
            or PureWindowsPath(part).is_reserved()
        ):
            raise ValueError("unsafe path")
        if create:
            p.mkdir(exist_ok=True)
        p = p / part
        if (
            p.is_symlink()
            or getattr(p, "is_junction", lambda: False)()
            or p.resolve() != p
        ):
            raise ValueError("link")
    if p.exists() and not p.is_file():
        raise ValueError("special file")
    return p


def merge(local, base, remote):
    if local == remote or remote == base:
        return local
    if local == base:
        return remote
    if None in (base, local, remote) or b"\0" in local:
        raise ValueError("conflict")
    with tempfile.TemporaryDirectory() as d:
        paths = [Path(d) / n for n in ("ours", "base", "theirs")]
        for p, b in zip(paths, (local, base, remote)):
            p.write_bytes(b)
        r = subprocess.run(
            ["git", "merge-file", "-p", *paths], capture_output=True, timeout=10
        )
        if r.returncode:
            # Git groups adjacent edits. Resolve only independent line substitutions.
            a, b, c = [x.splitlines(True) for x in (local, base, remote)]
            if not (0 < r.returncode <= 127 and len(a) == len(b) == len(c)):
                raise ValueError("conflict")
            if any(x != y and y != z and x != z for x, y, z in zip(a, b, c)):
                raise ValueError("conflict")
            return b"".join(z if x == y else x for x, y, z in zip(a, b, c))
        return r.stdout


def apply_one(root, path, pair, hashes):
    if not isinstance(pair, list) or len(pair) != 2:
        raise ValueError("legacy diff")
    for data, h in zip(pair, hashes):
        if data is not None and (not isinstance(data, bytes) or b"\0" in data):
            raise ValueError("binary")
        if (blob_id(data) if data is not None else None) != h:
            raise ValueError("hash")
    p = target(root, path)
    if p.exists() and p.stat().st_size > content.LIMIT:
        raise ValueError("large file")
    original = p.read_bytes() if p.exists() else None
    crlf = (
        original and b"\r\n" in original and b"\n" not in original.replace(b"\r\n", b"")
    )
    local = (
        original.replace(b"\r\n", b"\n")
        if crlf and pair[0] and b"\r\n" not in pair[0]
        else original
    )
    out = merge(local, *pair)
    if out == local:
        return "unchanged"
    p = target(root, path, True)
    if out is None:
        if p.read_bytes() != original:
            raise ValueError("concurrent edit")
        p.unlink()
    else:
        with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as tmp:
            tmp.write(
                out.replace(b"\n", b"\r\n") if crlf and b"\r\n" not in out else out
            )
        try:
            if (
                target(root, path) != p
                or (p.read_bytes() if p.exists() else None) != original
            ):
                raise ValueError("concurrent edit")
            os.replace(tmp.name, p)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    return "applied"

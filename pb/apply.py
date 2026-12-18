# Required Notice: Copyright (c) 2026 Quibit (https://quibit.work)
# Required Notice: 逑比德 Quibit · AI 综合服务站 —— 逑比德协作板 https://quibit.work

"""PBD-20. Apply only signed text changes between steps."""

import os
import subprocess
import tempfile
from pathlib import Path, PureWindowsPath
from .gitlayer import blob_id, GitError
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


def drain(d):
    result = []
    cursor = d.state.get("written_seq", 0)
    ref = f"refs/pb/{d.region}/mainline"
    parent = d.git.rev(ref)
    idx = d.git.shadow_index(d.region, "mainline")
    if parent:
        d.git.run("read-tree", parent, index=idx)
    else:
        d.git.shadow_init(idx)
    for rec in list(d.rlog):
        if d.local_leases:
            break
        if rec["seq"] <= cursor:
            continue
        entries = []
        if rec.get("payload") and not rec["own"]:
            try:
                changes = content.decode(rec["payload"])
            except Exception:
                changes = {}
                result.append(dict(seq=rec["seq"], status="invalid"))
            expected = {}
            for f in rec["files"]:
                expected.setdefault(f.get("path"), [f.get("before"), None])[1] = f.get(
                    "after"
                )
            for path, pair in changes.items():
                if d.git.children and (not isinstance(path,str) or path.partition("/")[0] not in d.git.children or "/" not in path):
                    continue
                if not isinstance(path, str) or path not in expected:
                    continue
                try:
                    if d.local_leases:
                        return result
                    status = apply_one(d.git.top, path, pair, expected[path])
                    if status in ("applied", "unchanged"):
                        remote = pair[1]
                        oid = d.git.write_blob(remote) if remote is not None else None
                        entries.append(("100644" if oid else "0", oid, path))
                        d.chain.snap.set(path, ("100644", oid) if oid else None)

                    if status == "applied" and protected(d.git.top, path):
                        d.notice(
                            "protected", "受保护路径被远端改动：" + path, path=path
                        )
                except (
                    ValueError,
                    OSError,
                    GitError,
                    subprocess.SubprocessError,
                ) as exc:
                    status = str(exc) if isinstance(exc, ValueError) else "write failed"
                    d.notice("apply", path + " 保留原文：" + status, path=path)
                if status == "conflict":
                    d.state.setdefault("reports", []).append(
                        dict(seq=rec["seq"], path=path)
                    )
                result.append(dict(seq=rec["seq"], path=path, status=status))
        if rec["own"]:
            for f in rec["files"]:
                path, oid = f.get("path"), f.get("after")
                if path and (oid or f.get("op") == "D"):
                    try:
                        target(d.git.top, path)
                    except (OSError, ValueError):
                        continue
                    if oid and d.git.read_blob(oid) is None:
                        continue
                    entries.append(("100644" if oid else "0", oid, path))
        if entries and not rec["own"]:
            d.git.shadow_update(d.chain.index, entries)
            d.chain.tree = d.git.shadow_write_tree(d.chain.index)
            d.chain.snap.base_tree = d.chain.tree
        if entries:
            d.git.shadow_update(idx, entries)
            tree = d.git.shadow_write_tree(idx)
            commit = d.git.commit_tree(tree, parent, f"pb seq {rec['seq']}")
            d.git.update_ref(ref, commit, parent or "")
            parent = commit
        d.state["written_seq"] = rec["seq"]
    return result

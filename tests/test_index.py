"""PBS-32 文件索引（引用、手册条目）与 PBS-33 往期 git 历史。"""

import hashlib
import time

from pbcore import objects as O, proto, refs
from pb import stepcap
from pbserver.store import Store
from test_objects import mkstep


def test_index_and_resolve():
    ix = refs.index_file("a/b.py", b"from .c import x\nimport os, a.d\n")
    assert ix["refs"] == [".c", "os", "a.d"]
    md = refs.index_file("docs/x.md", "# 标题\n## PB-12 条目\n见 WEB-3、[链接](../a/b.py)\n## 其他\n".encode())
    assert md["heads"] == [["PB-12", "条目", 2]] and md["xref"] == ["PB", "WEB"]      # PBE-30 改严：文档标题、无编号小节不算
    md = refs.index_file("d.md", "## PB-1 一\n```\n## PB-9 代码块里\n```\n## PB-1 重复\n## PB-2：二\n# PB-3 一级不算\n## PB-4条\n".encode())
    assert [h[0] for h in md["heads"]] == ["PB-1", "PB-2"]
    assert refs.index_file("n.md", "# 说明\n## 安装\n".encode())["heads"] == []
    assert refs.index_file("x.bin", b"\0\1") is None
    P = ["a/b.py", "a/c.py", "a/d.py", "docs/x.md", "scripts/ui/foo.nut", "s/x.nut"]
    got = refs.resolve_all(P, {"a/b.py": ["os", ".c", "a.d"], "docs/x.md": ["../a/b.py"], "s/x.nut": ["%scripts/ui/foo.nut"]})
    assert sorted(map(tuple, got)) == [(0, 1), (0, 2), (3, 0), (5, 4)]


def _push(st, region, mid, priv, mseq, prev, files):
    patch = stepcap.pack_patch({p: [None, d] for p, d in files.items()})
    step = mkstep(path=next(iter(files)))
    step["files"] = [{"path": p, "op": "A", "add": 1, "del": 0, "mod": 0, "cells": [O.file_cell(p)]} for p in files]
    sb = [O.encode_step(step)]
    meta = O.make_bundle(region=region, machine=mid, mseq=mseq, prev=prev, base_seq=0, t_client=0,
                         step_ids=[O.step_id(b) for b in sb], patch_ref=hashlib.sha256(patch).digest())
    mb = O.encode_bundle(meta)
    cb = O.check_bundle(mb, O.sign(priv, O.bundle_id(mb)), sb, O.pub_bytes(priv), patch)
    r = st.accept_batch([{"region": region, "machine": mid, "cb": cb}], time.time())[0]
    assert r["status"] == "ok", r
    return O.bundle_id(mb)


def test_snapshot_refs_heads_history(tmp_path):
    st = Store(str(tmp_path / "s.db"), proto.server_config({}), signer=lambda b: b"S" * 64)
    st.team_create("12345678@qq.com", "t")
    region = st.db.execute("SELECT id FROM region_index LIMIT 1").fetchone()[0]
    priv = O.Ed25519PrivateKey.generate()
    mid = st.enroll(O.pub_bytes(priv), "12345678@qq.com", "dev")
    assert st.slot_acquire(region, mid, 3, time.time())["ok"]
    b1 = _push(st, region, mid, priv, 1, O.ZERO32, {"code/a.py": b"import code.b\n", "code/b.py": b"x=1\n"})
    _push(st, region, mid, priv, 2, b1, {"docs/m.md": "## PB-1 一\n## PB-2 二 见 WEB-1\n".encode()})
    snap = st.board_snapshot(region, set())
    P = snap["paths"]
    assert [P.index("code/a.py"), P.index("code/b.py")] in snap["refs"]
    assert [h[0] for h in snap["heads"]["docs/m.md"]] == ["PB-1", "PB-2"] and snap["xref"]["docs/m.md"] == ["PB", "WEB"]
    # 往期历史：去重、带父提交和说明
    hist = [{"commit": "c2", "parents": ["c1"], "author": "甲", "time": 20, "subject": "第二次", "files": 1, "add": 2, "del": 0},
            {"commit": "c1", "parents": [], "author": "甲", "time": 10, "subject": "第一次", "files": 1, "add": 1, "del": 0}]
    assert st.git_history(region, mid, {"repo": "code", "commits": hist}) == 2
    assert st.git_history(region, mid, {"repo": "code", "commits": hist}) == 0
    st.git_link(region, mid, {"commit": "c2", "repo": "code", "time": 20})          # 已有：不重复
    cs = {c["id"]: c for c in st.board_snapshot(region, set())["commits"]}
    assert set(cs) == {"c1", "c2"} and cs["c2"]["parents"] == ["c1"] and cs["c2"]["subject"] == "第二次" and cs["c2"]["repo"] == "code"
    # PBS-58：作废的收起；别的设备不能收起；又报到就恢复
    ids = lambda: {c["id"] for c in st.board_snapshot(region, set())["commits"]}
    st.git_history(region, "其他设备", {"repo": "code", "commits": [], "gone": ["c2"]}); assert ids() == {"c1", "c2"}
    st.git_history(region, mid, {"repo": "code", "commits": [], "gone": ["c2", None]}); assert ids() == {"c1"}
    assert st.git_history(region, mid, {"repo": "code", "commits": hist}) == 0 and ids() == {"c1", "c2"}
    # 已有数据补建索引：清掉索引后重新取快照
    t = st.team_db(region)
    t.execute("DELETE FROM file_index"); t.execute("DELETE FROM index_state"); t.commit()
    Store._ref_cache.clear()
    assert st.board_snapshot(region, set())["heads"]["docs/m.md"]
    # PBS-34：手册最新正文；不是 .md、没有的文件读不到
    assert st.doc_text(region, "docs/m.md").startswith("## PB-1 一")
    assert st.doc_text(region, "code/a.py") is None and st.doc_text(region, "docs/none.md") is None
    # PBS-32：识别规则版本变了，重开时清掉索引、按新规则补建
    t.execute("UPDATE index_ver SET v=0"); t.commit(); st._teams.clear()
    t = st.team_db(region)
    assert t.execute("SELECT v FROM index_ver").fetchone()[0] == refs.INDEX_VER
    assert st.board_snapshot(region, set())["heads"]["docs/m.md"]
    st.close()


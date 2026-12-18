"""PBD-31 / PBS-35：运行时探测记录的解析、Python 记录器、服务器累计和快照。"""

import json
import os
import subprocess
import sys
import time

from pbcore import probe, proto
from pbserver.store import Store


def test_parse_lines_both_formats():
    agg = probe.parse_lines(['{"a":"src/a.py","b":"src/b.py","n":3,"t":5}', "x PBPROBE ./src/a.py src/b.py 2", "PBPROBE src/a.py src/a.py",
                             "garbage", '{"a":"src/c.nut","b":"src/a.py"}'], now=9)
    assert agg[("src/a.py", "src/b.py")] == [5, 9.0] and agg[("src/c.nut", "src/a.py")] == [1, 9.0] and len(agg) == 2
    assert probe.to_pairs(agg)[0] == ["src/a.py", "src/b.py", 5, 9.0]


def test_read_new_only_complete_lines(tmp_path):
    f, offs = tmp_path / "t.log", str(tmp_path / "st" / "o.json")
    f.write_text("PBPROBE a b\nPBPROBE a c", encoding="utf-8")
    assert probe.read_new(str(f), offs) == ["PBPROBE a b"]
    with open(f, "a", encoding="utf-8") as h:
        h.write("\nPBPROBE b c\n")
    assert probe.read_new(str(f), offs) == ["PBPROBE a c", "PBPROBE b c"] and probe.read_new(str(f), offs) == []


def test_python_tracer(tmp_path):
    (tmp_path / "lib.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (tmp_path / "main.py").write_text("import lib\nfor _ in range(3):\n    lib.f()\n", encoding="utf-8")
    out = tmp_path / "trace.ndjson"
    pkg = os.path.dirname(os.path.dirname(os.path.abspath(probe.__file__)))
    subprocess.check_call([sys.executable, "-m", "pbcore.probe", str(out), str(tmp_path), str(tmp_path / "main.py")],
                          env={**os.environ, "PYTHONPATH": pkg})
    agg = probe.parse_lines(out.read_text(encoding="utf-8").splitlines())
    assert agg[("main.py", "lib.py")][0] == 3, agg


def test_store_probe_report_and_snapshot(tmp_path):
    st = Store(str(tmp_path / "s.db"), proto.server_config(None))
    a = st.team_create("a@x.com", "A")
    region = a["region"]
    mid = st.enroll_web(bytes(range(32)), "a@x.com", "台式机")
    now = time.time()
    r = st.collab(region, mid, {"t": "probe.report", "pairs": [["x/a.py", "x/b.py", 4, now], ["../etc", "x/b.py", 1, now], ["x/a.py", "x/b.py", 0, now]]})
    assert r == {"ok": True, "pairs": 1}
    st.collab(region, mid, {"t": "probe.report", "pairs": [["x/a.py", "x/b.py", 2, now]]})
    assert st.collab(region, mid, {"t": "probe.report", "pairs": "bad"})["ok"] is False
    t = st.team_db(region)
    n, rec = t.execute("SELECT n, recent FROM probe_edges").fetchone()
    assert n == 6 and 5.9 < rec <= 6
    view = st._probe_view(t, region, ["x/a.py", "x/b.py"], now + 600)                # 10 分钟后活跃度减半
    assert view[0][:3] == [0, 1, 6] and 2.9 < view[0][3] < 3.1
    assert "probe" in st.board_snapshot(region, set())
    st.close()

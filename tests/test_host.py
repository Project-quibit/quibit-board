"""PB-99 / PBT-4：主持选举。"""
import hashlib

from pb import host


def _round(devs):
    rnd = {d: host.new_round() for d in devs}
    return {d: h for d, (_, h) in rnd.items()}, {d: r for d, (r, _) in rnd.items()}


def test_server_off_devices_never_host():
    for _ in range(30):
        c, r = _round(["a", "b", "c"])
        res = host.elect(1, c, r, {"a": True, "b": True})
        assert res["host"] == "c" and res["pool"] == ["c"] and not res["all_off"]


def test_all_off_or_locked_uses_everyone():
    c, r = _round(["a", "b"])
    res = host.elect(2, c, r, {"a": True, "b": True})
    assert res["all_off"] and res["host"] in ("a", "b") and res["pool"] == ["a", "b"]
    res = host.elect(2, c, r, {}, locked=True)
    assert res["all_off"] and res["pool"] == ["a", "b"]


def test_bad_reveal_is_out_and_result_deterministic():
    c, r = _round(["a", "b", "c"])
    r["b"] = b"\0" * 32
    res = host.elect(3, c, r, {})
    assert res["out"] == ["b"] and res["host"] in ("a", "c")
    assert host.elect(3, c, r, {}) == res


def test_host_spread():
    seen = set()
    for t in range(60):
        c, r = _round(["a", "b", "c"])
        seen.add(host.elect(t, c, r, {})["host"])
    assert seen == {"a", "b", "c"}


def test_need_reelect():
    assert host.need_reelect(None, {}, False, ["a"])
    assert host.need_reelect("a", {"a": True}, False, ["a", "b"])
    assert not host.need_reelect("a", {"a": True, "b": True}, False, ["a", "b"])
    assert not host.need_reelect("a", {"a": True}, True, ["a", "b"])

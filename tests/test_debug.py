"""Tes MODE DEBUG: 1 Cindaku + 2 warga tidak pernah menang/kalah, F9/F10 host. Jalankan: python tests/test_debug.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import roles
roles.DEBUG_MODE = True                       # harus sebelum gameflow diimpor
from core import gameflow as gf              # noqa: E402


def test_no_end_and_skip():
    roles_map = {"a": "cindaku", "b": "villager", "c": "villager"}
    t = [100.0]
    flows = {}

    def sender(uid):
        return lambda ev: [f.handle_event(dict(ev)) for u, f in flows.items() if u != uid]
    for u in roles_map:
        flows[u] = gf.GameFlow(u, "a", roles_map, {}, sender(u), clock=lambda: t[0])
    host = flows["a"]
    host.begin()
    for f in flows.values():
        f.update()
    seen = []
    for _ in range(6):                                          # 6 kali lompat fase: siang, voting, malam, ...
        assert host.debug_skip()
        t[0] += 0.1
        for f in flows.values():
            f.update()
        seen.append(host.phase)
        t[0] += 1.2
        for f in flows.values():
            f.update()
    assert "night" in seen and host.phase != "over", seen
    assert flows["b"].debug_skip().startswith("Debug: perintah dikirim")     # pemain lain: diteruskan ke host
    # tak ada pemenang walau 1 Cindaku + 2 warga dan satu warga tewas
    host.dead.add("b")
    assert host._check_win() is None and host._check_win(after_vote=True) is None
    # ulang malam
    while host.phase != "night":
        host.debug_skip()
        t[0] += 1.2
        for f in flows.values():
            f.update()
    assert host.debug_restart_night() == "Debug: malam diulang."


def test_dev_panel_time():
    roles_map = {"a": "cindaku", "b": "bodyguard"}
    t = [100.0]
    flows = {}

    def sender(uid):
        return lambda ev: [f.handle_event(dict(ev)) for u, f in flows.items() if u != uid]
    for u in roles_map:
        flows[u] = gf.GameFlow(u, "a", roles_map, {}, sender(u), clock=lambda: t[0])
    host, b = flows["a"], flows["b"]

    def tick(dt=0.1):
        t[0] += dt
        for f in flows.values():
            f.update()
    host.begin()
    tick()
    b.debug_cmd("goto", "night")                                # dari pemain lain, lewat host
    tick()
    assert host.phase == b.phase == "night"
    assert host.strike_wait() > 0
    host.debug_cmd("strike")
    tick()
    assert host.strike_wait() == 0 and b.protect_left() == 0
    host.debug_cmd("pause")
    tick()
    left = b.time_left()
    tick(10)
    assert b.paused and abs(b.time_left() - left) < 0.01 and abs(host.time_left() - left) < 0.2
    el = host.night_elapsed()
    host.debug_cmd("add", 30)
    tick()
    assert abs(host.night_elapsed() - el) < 0.2                  # waktu yang lewat tetap, sisa bertambah
    host.debug_cmd("pause")
    host.debug_cmd("dur", ("day", 15))
    tick()
    assert b.dur["day"] == gf.DAY_SECONDS + 15
    host.debug_cmd("goto", "day")
    tick()
    assert host.phase == "day" and host.cycle == 2 and round(b.time_left()) == gf.DAY_SECONDS + 15
    host.debug_cmd("goto", "vote")
    tick()
    assert b.phase == "vote" and b.cycle == 2


if __name__ == "__main__":
    test_no_end_and_skip()
    print("ok test_no_end_and_skip")
    test_dev_panel_time()
    print("ok test_dev_panel_time")

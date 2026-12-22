"""Tes pergantian host: hanya bila host benar-benar diam, bukan karena koneksi pemain sendiri tersendat.
Jalankan: python tests/test_host.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import gameflow as gf      # noqa: E402

ROLES = {"a": "cindaku", "b": "villager", "c": "villager"}


def make(seen):
    t = [100.0]
    f = gf.GameFlow("b", "a", ROLES, {}, lambda ev: None, clock=lambda: t[0], peers=lambda: ["a", "c"])
    f.seen = lambda uid: seen.get(uid, 999.0)
    f.phase, f.cycle = "day", 1
    f._last_rx = t[0]
    t[0] += gf.HOST_TIMEOUT + 1          # snapshot host berhenti datang
    return f


def test_host_alive_by_position():
    f = make({"a": 1.0, "c": 1.0})       # posisi host masih datang -> jangan ambil alih
    f.update()
    assert not f.is_host


def test_my_connection_broken():
    f = make({"a": 30.0, "c": 30.0})     # aku tak mendengar siapa pun -> koneksiku yang bermasalah
    f.update()
    assert not f.is_host
    f = make({"a": 1.0, "c": 1.0})
    f.net_ok = lambda: False             # channel-ku sedang menyambung ulang
    f.update()
    assert not f.is_host


def test_host_really_gone():
    f = make({"a": 30.0, "c": 1.0})      # host diam, pemain lain terdengar -> ambil alih
    f.update()
    assert f.is_host and ("host_changed", "b") in f.pop_effects()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)

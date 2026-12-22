"""Tes XP/level + pencatatan statistik host. Jalankan: python tests/test_xp.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core import xp as XP                # noqa: E402
import test_quests as T                  # noqa: E402


def test_compute_weights():
    rows, tot = XP.compute("villager", True, {"items": 3, "ignite": 1, "side": 1})
    assert tot == 60 + 3 * XP.ITEM_XP + XP.IGNITE_XP + XP.SIDE_XP
    assert XP.compute("seer", False, {})[1] == XP.LOSE_XP["warga"]
    assert XP.compute("cindaku", True, {"sab": 2, "kill": 3})[1] == 100 + 20 + 45
    assert XP.compute("cindaku", False, {"items": 9})[1] == XP.LOSE_XP["cindaku"]     # bahan tak berlaku untuk Cindaku
    assert XP.WIN_XP["cindaku"] > XP.WIN_XP["warga"] and XP.LOSE_XP["cindaku"] > XP.LOSE_XP["warga"] - 1
    assert XP.compute("cindaku", True, {"kill": 99})[1] == XP.MAX_XP


def test_coins():
    rows, xp, coins = XP.reward("villager", True, {"items": 4, "ignite": 1, "side": 1})
    assert coins == 1000 + 4 * 75 + 150 + 300 and xp == XP.compute("villager", True, {"items": 4, "ignite": 1, "side": 1})[1]
    assert XP.reward("cindaku", False, {"sab": 2, "kill": 1})[2] == 500 + 400 + 300
    assert XP.reward("cindaku", True, {"kill": 99})[2] == XP.MAX_COIN
    assert XP.reward("seer", False, None)[2] == 300


def test_levels():
    assert XP.level_info(0) == (1, 0, 100)
    assert XP.level_info(99) == (1, 99, 100)
    assert XP.level_info(100) == (2, 0, 140)
    assert XP.level_info(240) == (3, 0, 180)


def test_host_counts_stats():
    net, t = T.make(T.ROLES6)
    to = T.to_night
    to(net, t)
    fb, host = net.flows["b"], net.flows["a"]
    T.deliver_all(net, t, upto=3)
    st = host._h["stats"]
    assert sum(v.get("items", 0) for v in st.values()) == 3
    owner = fb.quests.items[1]["who"]
    before = st[owner]["items"]
    host.quest_act("sabotage", "fire", "x")
    T.step(net, t, 0.1)
    assert host._h["stats"]["a"]["sab"] == 1
    # bahan yang sama disetor ulang setelah sabotase TIDAK dihitung dua kali
    sab_item = next(i for i, it in enumerate(fb.quests.items) if it["got"] and not it["done"] and it["k"] != "flint")
    net.flows[fb.quests.items[sab_item]["who"]].quest_act("deliver", sab_item, "x")
    T.step(net, t, 0.1)
    assert sum(v.get("items", 0) for v in host._h["stats"].values()) == 3
    assert fb.stats["a"]["sab"] == 1 and fb.gid                           # statistik & id game sampai ke semua pemain


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)

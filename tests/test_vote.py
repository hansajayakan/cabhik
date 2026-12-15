"""Tes aturan voting: harus > 50% suara pemain hidup. Jalankan: python tests/test_vote.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_quests as T                  # noqa: E402

ROLES8 = {"a": "cindaku", "b": "villager", "c": "villager", "d": "villager", "e": "villager",
          "f": "villager", "g": "villager", "h": "seer"}


def tally(votes, roles=ROLES8):
    net, t = T.make(roles)
    host = net.flows["a"]
    host.begin()
    T.step(net, t)
    h = host._h
    h["votes"] = dict(votes)
    host._h_tally(t[0])
    return host, h["vres"]


def test_single_vote_not_enough():
    host, res = tally({"b": "c"})
    assert res["target"] is None and res["why"] == "minor" and "c" not in host.dead


def test_exactly_half_not_enough():
    host, res = tally({"b": "c", "d": "c", "e": "c", "f": "c"})          # 4 dari 8 = 50%
    assert res["target"] is None and res["why"] == "minor"


def test_majority_eliminates():
    host, res = tally({"b": "c", "d": "c", "e": "c", "f": "c", "g": "c"})   # 5 dari 8 > 50%
    assert res["target"] == "c" and "c" in host.dead


def test_tie_nobody_dies_and_night_follows():
    host, res = tally({"b": "c", "d": "c", "e": "f", "g": "f"})
    assert res["target"] is None and res["why"] == "tie" and not (host.dead & {"c", "f"})
    assert host._h["phase"] == "night"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)

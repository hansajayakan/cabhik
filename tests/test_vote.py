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


ROLESM = dict(ROLES8, h="mayor")      # h = Kades (8 pemain: butuh >= 5 suara)


def veto_setup(votes, roles=ROLESM):
    net, t = T.make(roles)
    host = net.flows["a"]
    host.begin()
    T.step(net, t)
    host._h["phase"], host._h["votes"] = "vote", dict(votes)
    host._h_tally(t[0])
    T.step(net, t, 0.1)
    return net, t, host


MAJ = {"b": "c", "d": "c", "e": "c", "f": "c", "g": "c"}


def test_mayor_vote_counts_one():
    host, res = tally({"h": "c", "b": "c", "d": "c", "e": "c"}, ROLESM)      # 4 dari 8 (Kades hanya 1 suara)
    assert res["target"] is None and res["why"] == "minor"


def test_veto_reject_spares_and_is_once():
    net, t, host = veto_setup(MAJ)
    assert host._h["veto"] and host._h["phase"] == "vote" and net.flows["h"].can_veto()
    assert not net.flows["b"].can_veto()
    assert ("veto_ask", "c") in net.flows["h"].pop_effects() and ("veto_wait", "c") in net.flows["b"].pop_effects()
    assert net.flows["h"].veto_choice(True)
    T.step(net, t, 0.1)
    assert host._h["phase"] == "night" and "c" not in host.dead and host.mayor_used
    assert host._h["vres"]["why"] == "veto" and host._h["vres"]["vt"] == "c"
    # voting berikutnya: hak sudah terpakai, hasil langsung berlaku
    host._h["phase"], host._h["cycle"] = "vote", host._h["cycle"] + 1
    host._h["votes"] = dict(MAJ)
    host._h_tally(t[0])
    assert not host._h["veto"] and "c" in host.dead


def test_veto_approve_and_timeout():
    net, t, host = veto_setup(MAJ)
    net.flows["h"].veto_choice(False)
    T.step(net, t, 0.1)
    assert "c" in host.dead and not host.mayor_used                      # setuju tidak memakai hak
    net, t, host = veto_setup(MAJ)
    T.step(net, t, gf_veto() + 1)
    assert "c" in host.dead and host._h["phase"] == "night"              # waktu habis = hasil berlaku


def gf_veto():
    from core import gameflow as gf
    return gf.VETO_SECONDS


def test_mayor_cannot_save_self():
    net, t, host = veto_setup({"b": "h", "d": "h", "e": "h", "f": "h", "g": "h"})
    assert not host._h["veto"] and "h" in host.dead


def test_tie_with_three_alive_goes_to_night():
    roles = {"a": "cindaku", "b": "villager", "c": "villager"}
    host, res = tally({"b": "c", "c": "b"}, roles)
    assert res["why"] == "tie" and host._h["phase"] == "night"            # tidak langsung kemenangan Cindaku


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)

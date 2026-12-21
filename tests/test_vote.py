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


def test_skip_to_vote():
    net, t = T.make(T.ROLES6)
    net.flows["a"].begin()
    T.step(net, t)
    fb = net.flows["b"]
    assert fb.can_propose_skip()
    assert fb.propose_skip()
    T.step(net, t, 0.1)
    assert net.flows["c"].skip and net.flows["c"].can_answer_skip() and not fb.can_answer_skip()
    assert not fb.can_propose_skip()                                     # satu usul per siang
    net.flows["c"].answer_skip(True)
    net.flows["d"].answer_skip(False)
    T.step(net, t, 0.1)
    assert net.flows["a"]._h["phase"] == "day"                           # 2 setuju dari 6: belum cukup
    net.flows["e"].answer_skip(True)
    net.flows["f"].answer_skip(True)                                     # 4 setuju dari 6 > 50%
    T.step(net, t, 0.1)
    assert net.flows["a"]._h["phase"] == "night"                         # Hari ke-1: langsung malam (tanpa voting)
    T.step(net, t, 1.1)
    assert ("skip_result", True) in net.flows["c"].pop_effects()


def test_skip_rejected_and_timeout():
    net, t = T.make(T.ROLES6)
    net.flows["a"].begin()
    T.step(net, t)
    net.flows["b"].propose_skip()
    T.step(net, t, 0.1)
    for u in "cde":
        net.flows[u].answer_skip(False)                                  # 3 tidak dari 6: tidak mungkin > 50%
    T.step(net, t, 0.1)
    assert net.flows["a"]._h["phase"] == "day" and not net.flows["a"]._h["skip"]
    assert not net.flows["f"].can_propose_skip()
    net2, t2 = T.make(T.ROLES6)
    net2.flows["a"].begin()
    T.step(net2, t2)
    net2.flows["b"].propose_skip()
    T.step(net2, t2, 16)
    assert net2.flows["a"]._h["phase"] == "day" and not net2.flows["a"]._h["skip"]


# ---------------------------------------------------------------- alur baru
from core import gameflow as gf          # noqa: E402

ROLESB = {"a": "cindaku", "b": "bodyguard", "c": "villager", "d": "villager", "e": "hunter", "f": "villager",
          "g": "villager", "h": "villager", "i": "villager", "j": "cindaku"}


def test_day1_goes_to_night_day2_to_vote():
    net, t = T.make(T.ROLES6)
    T.to_night(net, t)
    assert net.flows["b"].phase == "night" and net.flows["b"].cycle == 1
    T.step(net, t, gf.NIGHT_SECONDS + 1)
    T.step(net, t, 1.1)
    assert net.flows["b"].phase == "day" and net.flows["b"].cycle == 2
    T.step(net, t, gf.DAY_SECONDS + 1)
    T.step(net, t, 1.1)
    assert net.flows["b"].phase == "vote"


def test_vote_result_comes_before_night_effect():
    net, t = T.make({"a": "cindaku", "b": "villager", "c": "villager", "d": "villager", "e": "villager", "f": "villager"})
    T.to_night(net, t)
    T.step(net, t, gf.NIGHT_SECONDS + 1)
    T.step(net, t, gf.DAY_SECONDS + 1)
    T.step(net, t, 1.1)
    net.flows["b"].pop_effects()
    for u in "abcdef":
        net.flows[u].vote("b" if u != "b" else "c")
    T.step(net, t, 0.1)
    T.step(net, t, 1.1)
    kinds = [e[0] for e in net.flows["b"].pop_effects()]
    assert kinds.index("vote_result") < kinds.index("dead") < kinds.index("night"), kinds


def test_bodyguard_window_and_strike_lock():
    net, t = T.make(ROLESB)
    T.to_night(net, t)
    bg, cin, hun = net.flows["b"], net.flows["a"], net.flows["e"]
    ok, why = cin.use("c")
    assert not ok and "Tunggu" in why and not cin.can_use()             # awal malam: belum bisa menerkam
    assert not hun.use("d")[0]
    assert bg.can_use() and bg.use("c")[0]                              # Hansip memilih di awal malam
    T.step(net, t, gf.STRIKE_FROM)
    assert not net.flows["b"].can_use()
    assert cin.can_use() and cin.use("c")[0]
    T.step(net, t, 0.1)
    assert "c" not in net.flows["a"].dead and cin.uses["a"]["ok"] is False      # terlindungi walau diserang belakangan


def test_bodyguard_late_is_refused():
    net, t = T.make(ROLESB)
    T.to_night(net, t)
    T.step(net, t, gf.PROTECT_SECONDS + 0.5)
    bg = net.flows["b"]
    ok, why = bg.use("c")
    assert not ok and "habis" in why


def test_one_strike_per_night_for_all_cindaku():
    net, t = T.make(ROLESB)
    T.to_night(net, t)
    T.step(net, t, gf.STRIKE_FROM)
    ca, cj = net.flows["a"], net.flows["j"]
    assert ca.use("c")[0]
    T.step(net, t, 0.1)
    assert "c" in ca.dead
    assert ("team_used", "a") in cj.pop_effects()
    assert not cj.can_use() and cj.used()
    ok, why = cj.use("d")
    assert not ok and "sudah menerkam" in why


def test_rejected_action_unblocks_sender():
    net, t = T.make(ROLESB)
    T.to_night(net, t)
    T.step(net, t, gf.STRIKE_FROM)
    ca, cj = net.flows["a"], net.flows["j"]
    ca.use("c")
    cj.use("d")                    # dikirim bersamaan sebelum snapshot datang: host menerima yang pertama saja
    T.step(net, t, 0.1)
    T.step(net, t, 1.1)
    assert "d" not in ca.dead and not cj._pending
    assert any(e[0] == "rejected" for e in cj.pop_effects())


def test_quit_mid_night_announces_victims_before_over():
    roles = {"a": "cindaku", "b": "villager", "c": "villager", "d": "villager"}
    net, t = T.make(roles)
    T.to_night(net, t)
    T.step(net, t, gf.STRIKE_FROM)
    net.flows["a"].use("b")
    T.step(net, t, 0.1)
    net.flows["b"].pop_effects()
    fc = net.flows["c"]
    fc.pop_effects()
    net.flows["d"].leave()                     # 1 Cindaku vs 1 warga tersisa -> Cindaku menang di tengah malam
    T.step(net, t, 0.1)
    T.step(net, t, 1.1)
    kinds = [e[0] for e in fc.pop_effects()]
    assert fc.over and kinds.index("dawn") < kinds.index("over"), kinds
    assert fc.dawn["dead"] == ["b"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)

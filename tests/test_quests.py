"""Tes logika quest + alur game (tanpa pygame). Jalankan: python tests/test_quests.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import gameflow as gf          # noqa: E402
from core import quests as Q             # noqa: E402


class Net:
    """Jaringan palsu: siaran host diteruskan ke semua pemain lain."""
    def __init__(self):
        self.flows = {}

    def sender(self, uid):
        def send(ev):
            for u, f in self.flows.items():
                if u != uid:
                    f.handle_event(dict(ev))
        return send


def make(roles):
    net, t = Net(), [1000.0]
    for u in roles:
        net.flows[u] = gf.GameFlow(u, "a", roles, {u: u for u in roles}, net.sender(u), clock=lambda: t[0])
    return net, t


def step(net, t, secs=0.0):
    t[0] += secs
    for f in net.flows.values():
        f.update()


def to_night(net, t):
    net.flows["a"].begin()
    step(net, t)
    t[0] += gf.DAY_SECONDS + 0.1
    step(net, t)
    t[0] += gf.VOTE_SECONDS + 0.1
    step(net, t)
    step(net, t, 1.1)


def test_assignment_and_progress():
    roles = {"a": "cindaku", "b": "villager", "c": "villager", "d": "seer", "e": "hunter", "f": "mayor"}
    net, t = make(roles)
    to_night(net, t)
    fb = net.flows["b"]
    assert fb.phase == "night", fb.phase
    q = net.flows["a"].quests
    assert not q.active or "a" not in {s["who"] for s in q.parts.values()}      # Cindaku tanpa quest
    assert net.flows["a"].has_quests() is False
    # semua bagian dibagikan ke non-Cindaku
    assert set(fb.quests.parts) == set(Q.PARTS)
    assert all(s["who"] != "a" for s in fb.quests.parts.values())
    assert set(fb.quests.side) == {"b", "c", "d", "e", "f"}
    # kerjakan semua bagian non-flint
    for p in Q.PARTS:
        who = fb.quests.parts[p]["who"]
        f = net.flows[who]
        if p == "flint":
            continue
        assert f.quest_act("get", p, Q.PART[p]["src"] + ":0")
        step(net, t, 0.1)
        assert f.quest_act("deliver", p, "bonfire:0")
        step(net, t, 0.1)
    assert fb.quests.delivered() == 4
    assert fb.quests.vision_bonus() == int(Q.VISION_FIRE_BONUS * 4 / 5)
    who = fb.quests.parts["flint"]["who"]
    f = net.flows[who]
    f.quest_act("get", "flint", "flint:0")
    step(net, t, 0.1)
    f.quest_act("deliver", "flint", "bonfire:0")
    step(net, t, 0.1)
    assert fb.quests.lit() and fb.quests.percent() == 100


def test_ignite_requires_others():
    roles = {"a": "cindaku", "b": "villager", "c": "villager", "d": "seer", "e": "hunter", "f": "mayor"}
    net, t = make(roles)
    to_night(net, t)
    who = net.flows["b"].quests.parts["flint"]["who"]
    f = net.flows[who]
    f.quest_act("get", "flint", "flint:0")
    step(net, t, 0.1)
    f.quest_act("deliver", "flint", "bonfire:0")
    step(net, t, 0.1)
    assert not net.flows["b"].quests.parts["flint"]["done"]          # belum ada 2 bahan lain


def test_shield_and_no_stacking():
    roles = {"a": "cindaku", "b": "bodyguard", "c": "villager", "d": "seer", "e": "hunter", "f": "mayor"}
    net, t = make(roles)
    to_night(net, t)
    host = net.flows["a"]
    q = host.quests
    victim = "c"
    q.side[victim] = {"t": "herb", "pts": [], "done": False}
    for i in range(3):
        net.flows[victim].quest_act("side", "herb", "herb:%d" % i)
        step(net, t, 0.1)
    assert q.has_fx(victim, "shield")
    net.flows["b"].use(victim)                                    # Hansip juga melindungi: tidak bertumpuk, tetap 1 perlindungan
    step(net, t, 0.1)
    host.use(victim)
    step(net, t, 0.1)
    assert victim not in host.dead                                # selamat
    assert host.uses["a"]["ok"] is False
    # korban tanpa perlindungan mati
    host2 = net.flows["a"]
    assert host2.alive("d")


def test_dawn_resets_and_reassign_on_death():
    roles = {"a": "cindaku", "b": "villager", "c": "villager", "d": "seer", "e": "hunter", "f": "mayor"}
    net, t = make(roles)
    to_night(net, t)
    host = net.flows["a"]
    owner = host.quests.parts["wood"]["who"]
    host.dead.add(owner)
    step(net, t, 1.1)
    assert host.quests.parts["wood"]["who"] != owner
    t[0] += gf.NIGHT_SECONDS + 1
    step(net, t)
    assert host.phase in ("day", "over")
    assert not host.quests.active


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)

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
    t[0] += gf.DAY_SECONDS + 0.1                  # Hari ke-1 tanpa voting: langsung malam
    step(net, t)
    step(net, t, 1.1)


ROLES6 = {"a": "cindaku", "b": "villager", "c": "villager", "d": "seer", "e": "hunter", "f": "mayor"}


def work(net, t, idx, until_deliver=True):
    """Pemilik bahan `idx` mengambil lalu menyetornya."""
    q = net.flows["b"].quests
    f = net.flows[q.items[idx]["who"]]
    assert f.quest_act("get", idx, "x:0")
    step(net, t, 0.1)
    if until_deliver:
        assert f.quest_act("deliver", idx, "bonfire:0")
        step(net, t, 0.1)


def deliver_all(net, t, upto=None):
    q = net.flows["b"].quests
    order = [i for i in range(len(q.items)) if q.items[i]["k"] != "flint"] + [0]
    for n, i in enumerate(order):
        if upto is not None and n >= upto:
            break
        work(net, t, i)


def test_assignment_and_scaling():
    net, t = make(ROLES6)
    to_night(net, t)
    fb = net.flows["b"]
    assert fb.phase == "night"
    assert net.flows["a"].has_quests() is False and net.flows["a"].can_sabotage()
    q = fb.quests
    assert all(it["who"] != "a" for it in q.items)                       # Cindaku tanpa bahan
    assert set(q.side) == {"b", "c", "d", "e", "f"}
    assert len(q.items) == 10 and q.items[0]["k"] == "flint"            # 5 warga x 2 bahan
    assert all(len(q.my_items(u)) == 2 for u in "bcdef")
    assert q.percent() == 0
    deliver_all(net, t, upto=3)
    assert fb.quests.delivered() == 3 and fb.quests.percent() == 30
    deliver_all(net, t)
    assert fb.quests.lit() and fb.quests.percent() == 100


def test_ignite_requires_others():
    net, t = make(ROLES6)
    to_night(net, t)
    work(net, t, 0)                                                      # batu api disetor dulu
    assert not net.flows["b"].quests.items[0]["done"]


def test_fire_persists_and_decays():
    net, t = make(ROLES6)
    to_night(net, t)
    deliver_all(net, t, upto=5)                                          # 50%
    assert net.flows["b"].quests.percent() == 50
    t[0] += gf.NIGHT_SECONDS + 1
    step(net, t)
    step(net, t, 1.1)
    for f in net.flows.values():
        assert f.phase == "day"
        assert f.fire_pct == 50 - Q.FIRE_DECAY, f.fire_pct               # terbawa, meredup 30
    t[0] += gf.DAY_SECONDS + 0.1
    step(net, t)
    t[0] += gf.VOTE_SECONDS + 0.1
    step(net, t)
    step(net, t, 1.1)
    q = net.flows["b"].quests
    assert net.flows["b"].phase == "night" and q.fire0 == 20 and q.percent() == 20
    assert len(q.items) < 10                                             # sisa kebutuhan lebih kecil -> bahan lebih sedikit


def test_scaling_small_group_and_min():
    q = Q.QuestState()
    q.new_night(1, ["b", "c"], "s", 0)
    assert len(q.items) == 4
    q.new_night(1, ["b", "c"], "s", 90)
    assert len(q.items) == 2 and all(len(q.my_items(u)) == 1 for u in "bc")      # minimal 1 bahan per warga


def test_sabotage():
    Q.SAB_COOLDOWN = 8.0                                                 # malam di tes hanya beberapa detik virtual
    net, t = make(ROLES6)
    to_night(net, t)
    cin, fb = net.flows["a"], net.flows["b"]
    assert cin.quest_act("sabotage", "fire", "bonfire:0")
    step(net, t, 0.1)
    assert fb.quests.sab_n == 0                                          # api masih kosong: tidak ada yang bisa dirusak
    step(net, t, 3.0)                                                    # percobaan ditolak tidak diulang selamanya
    step(net, t, 3.0)
    deliver_all(net, t, upto=4)
    assert fb.quests.percent() == 40
    assert fb.quests.sab_state(t[0])[0] == "ok"
    assert cin.quest_act("sabotage", "fire", "bonfire:0")
    step(net, t, 0.1)
    assert fb.quests.sab_n == 1 and fb.quests.percent() == 30
    assert ("sabotage", 1) in fb.pop_effects()
    assert fb.quests.sab_state(t[0])[0] == "cooldown"
    assert cin.quest_act("sabotage", "fire", "bonfire:0")                # masih jeda: ditolak host
    step(net, t, 0.1)
    assert fb.quests.sab_n == 1
    step(net, t, Q.SAB_COOLDOWN + 1)
    assert cin.quest_act("sabotage", "fire", "bonfire:0")
    step(net, t, 0.1)
    assert fb.quests.sab_n == 2 and fb.quests.percent() == 20
    step(net, t, Q.SAB_COOLDOWN + 1)
    cin.quest_act("sabotage", "fire", "bonfire:0")
    step(net, t, 0.1)
    assert fb.quests.sab_n == 2                                          # maksimal 2 per malam
    assert fb.quests.sab_state(t[0])[0] == "used"
    assert not fb.quest_act("sabotage", "fire", "bonfire:0")             # warga tidak boleh sabotase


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
    step(net, t, gf.STRIKE_FROM)                                  # serangan baru boleh setelah jendela Hansip
    host.use(victim)
    step(net, t, 0.1)
    assert victim not in host.dead                                # selamat
    assert host.uses["a"]["ok"] is False
    # korban tanpa perlindungan mati
    host2 = net.flows["a"]
    assert host2.alive("d")


def test_dawn_resets_and_reassign_on_death():
    net, t = make(ROLES6)
    to_night(net, t)
    host = net.flows["a"]
    owner = host.quests.items[1]["who"]
    host.dead.add(owner)
    step(net, t, 1.1)
    assert host.quests.items[1]["who"] != owner
    t[0] += gf.NIGHT_SECONDS + 1
    step(net, t)
    assert host.phase in ("day", "over")
    assert not host.quests.active


def test_sabotage_keeps_item_carried():
    q = Q.QuestState()
    q.new_night(1, ["b", "c"], "s", 0)
    i = next(i for i in q.my_items("b") if q.items[i]["k"] != "flint")
    assert q.host_action("b", {"what": "get", "key": i}) and q.host_action("b", {"what": "deliver", "key": i})
    assert q.host_action("x", {"what": "sabotage", "sn": 0}, 100.0)
    assert q.items[i]["got"] and not q.items[i]["done"]                  # cukup setor ulang
    assert any(t["what"] == "deliver" and t["key"] == i and not t["blocked"] for t in q.my_tasks("b"))


def test_side_progress_and_reward_carry():
    q = Q.QuestState()
    q.new_night(1, ["b", "c"], "s", 0)
    q.side["b"] = {"t": "mappiece", "pts": [], "done": False, "n0": 0}
    assert q.host_action("b", {"what": "side", "pt": "mappiece:0"})
    q.end_night()
    assert q.side_carry["b"] == {"t": "mappiece", "n": 1}
    q.new_night(2, ["b", "c"], "s", 0)
    sd = q.side["b"]
    assert sd["t"] == "mappiece" and sd["n0"] == 1                       # tersisa 1 pecahan
    assert q.host_action("b", {"what": "side", "pt": "mappiece:1"})
    assert sd["done"] and q.has_fx("b", "map")
    q.end_night()
    assert q.fx_carry["b"] == ["map", 1] and "b" not in q.side_carry
    q.new_night(3, ["b", "c"], "s", 0)
    assert q.has_fx("b", "map") and q.side["b"]["t"] != "mappiece"      # hadiah malam ke-2, quest lain
    q.end_night()
    assert "b" not in q.fx_carry                                         # lalu habis
    snap = Q.QuestState()
    snap.from_carry(q.to_carry())


def test_active_points_rotate():
    pts = {"wood": [(i, i) for i in range(10)], "bonfire": [(5, 5)]}
    a, b = Q.active_points(pts, "x:1"), Q.active_points(pts, "x:2")
    assert len(a["wood"]) == Q.ACTIVE_PER_KIND["wood"] and a["bonfire"] == [(5, 5)]
    assert a == Q.active_points(pts, "x:1") and a["wood"] != b["wood"]
    assert Q.active_points(pts, "") is pts


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)

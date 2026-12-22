"""Test Shop skin: sprite skin, kode skin di jaringan, logika beli/pakai (server tiruan)."""
import os
import sys
import time

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pygame  # noqa: E402

pygame.init()
if pygame.display.get_surface() is None:
    pygame.display.set_mode((8, 8))

from core import sprites, web_bridge  # noqa: E402
from core import shop as SH  # noqa: E402
from core.network import NetworkManager  # noqa: E402
from core.player import Player  # noqa: E402


def test_catalog_matches_sprites():
    assert {c[0] for c in SH.CATALOG} == set(sprites.SKINS)
    for sid, role, _name, price in SH.CATALOG:
        assert sprites.SKINS[sid][0] == role and price > 0
        assert role in SH.ROLE_ORDER and role in sprites.LOOKS


def test_skin_strips_match_default():
    """Strip skin harus berukuran sama dengan default -> frame, titik kaki & animasi identik."""
    for sid, (role, fname) in sprites.SKINS.items():
        base = sprites.get(role)
        sk = sprites.get(role, sid)
        assert sk.skin == sid, sid                                # benar-benar termuat, bukan fallback
        assert (sk.w, sk.h, len(sk.right), sk.idle, sk.anchor) == (base.w, base.h, len(base.right), base.idle, base.anchor)
        assert sk is not base


def test_get_invalid_skin_falls_back():
    assert sprites.get("seer", "cindaku_bodas") is sprites.get("seer")       # skin role lain
    assert sprites.get("seer", "tidak_ada") is sprites.get("seer")
    assert sprites.get("seer", None) is sprites.get("seer")


def test_encode_decode_skins():
    skins = {"seer": "seer_putih", "villager": "villager_merah", "hunter": "seer_putih", "x": "y"}
    code = sprites.encode_skins(skins)
    assert code == "seer_putih,villager_merah"
    assert sprites.decode_skins(code) == {"seer": "seer_putih", "villager": "villager_merah"}
    assert sprites.decode_skins(None) == {} and sprites.decode_skins("rusak,,<script>") == {}


def test_player_uses_and_sends_skins():
    sent = []

    class FakeNet:
        channel = "x"
        my_id = "me"
        display_name = "me"
        other_players = {}

        def send_position(self, **kw):
            sent.append(kw)

    p = Player(50, 50, network_manager=FakeNet(), role="seer", skins={"seer": "seer_putih", "mayor": "bogus"})
    assert p.sheet is sprites.get("seer", "seer_putih")
    assert p.skins == {"seer": "seer_putih"}
    class NoKeys:
        def __getitem__(self, key):
            return False

    p.last_status = None                       # paksa kirim (seperti saat ganti scene)
    p.move(NoKeys(), [], 1000, 1000, 1 / 60.0)
    assert sent and sent[-1]["skins"] == "seer_putih"


def test_network_stores_incoming_skins():
    net = NetworkManager("u", "k")
    net.my_id = "me"
    net._apply_incoming({"id": "a", "x": 1, "y": 2, "status": "idle", "sk": "villager_merah"})
    assert net.other_players["a"]["skins"] == {"villager": "villager_merah"}
    net._apply_incoming({"id": "a", "x": 1, "y": 2, "status": "idle", "sk": ""})        # ganti ke default
    assert net.other_players["a"]["skins"] == {}
    net._apply_incoming({"id": "b", "x": 1, "y": 2, "status": "idle"})                   # klien lama tanpa "sk"
    assert net.other_players["b"]["skins"] == {}


class _FakeBridge:
    def __init__(self):
        self.calls, self.queue = [], []
        self.saved = {}

    def install(self):
        for name in ("shop_load", "shop_buy", "shop_equip", "shop_poll"):
            self.saved[name] = getattr(web_bridge, name)
        web_bridge.shop_load = lambda: self.calls.append(("load",))
        web_bridge.shop_buy = lambda s: self.calls.append(("buy", s))
        web_bridge.shop_equip = lambda r, s: self.calls.append(("equip", r, s))
        web_bridge.shop_poll = lambda: [self.queue.pop(0) for _ in range(len(self.queue))]

    def restore(self):
        for name, fn in self.saved.items():
            setattr(web_bridge, name, fn)


def _state(coins, owned=(), equipped=None):
    return {"coins": coins, "owned": list(owned), "equipped": equipped or {}, "prices": {"seer_putih": 3000}}


def test_shop_flow():
    fb = _FakeBridge()
    fb.install()
    try:
        ctx = {}
        s = SH.Shop(ctx)
        s.enabled = True
        s.load()
        s.load()                                       # tidak dobel selagi menunggu
        assert fb.calls == [("load",)]
        fb.queue.append({"kind": "state", "status": "ok", "state": _state(5000)})
        assert s.tick() == [] and s.loaded and s.fresh_coins == 5000 and ctx["skins"] == {}

        # koin kurang -> ditolak di klien
        assert s.buy("cindaku_bodas", 1000)[1] == "err"
        # beli butuh dua tekan
        assert s.buy("seer_putih", 5000) is None and s.confirming("seer_putih")
        assert ("buy", "seer_putih") not in fb.calls
        assert s.buy("seer_putih", 5000) is None
        assert fb.calls[-1] == ("buy", "seer_putih") and s.busy()
        assert s.buy("villager_merah", 5000) is None and not s.confirming("villager_merah")   # sibuk: diabaikan
        fb.queue.append({"kind": "buy", "status": "ok", "skin": "seer_putih",
                         "state": _state(2000, ["seer_putih"], {"seer": "seer_putih"})})
        msgs = s.tick()
        assert msgs and msgs[0][1] == "ok" and not s.busy()
        assert s.fresh_coins == 2000 and ctx["skins"] == {"seer": "seer_putih"}
        assert s.is_equipped("seer", "seer_putih") and not s.is_equipped("seer", None)

        # sudah dimiliki -> tidak bisa dibeli lagi
        n = len(fb.calls)
        assert s.buy("seer_putih", 9999) is None and len(fb.calls) == n
        # pakai default lagi
        s.equip("seer", None)
        assert fb.calls[-1] == ("equip", "seer", "")
        fb.queue.append({"kind": "equip", "status": "ok", "role": "seer", "skin": "",
                         "state": _state(2000, ["seer_putih"], {})})
        s.tick()
        assert ctx["skins"] == {} and s.is_equipped("seer", None)
        # tidak bisa memakai skin yang belum dibeli
        n = len(fb.calls)
        s.equip("mayor", "mayor_beskap")
        assert len(fb.calls) == n

        # server menolak -> pesan error + muat ulang keadaan
        s.equip("seer", "seer_putih")
        fb.queue.append({"kind": "equip", "status": "err", "msg": "Skin ini belum kamu beli"})
        msgs = s.tick()
        assert msgs == [("Skin ini belum kamu beli", "err")] and not s.busy() and fb.calls[-1] == ("load",)

        # server mengirim skin yang tidak dimiliki / tidak dikenal -> diabaikan
        fb.queue.append({"kind": "state", "status": "ok",
                         "state": _state(0, ["seer_putih", "palsu"], {"seer": "seer_putih", "mayor": "mayor_beskap"})})
        s.tick()
        assert ctx["skins"] == {"seer": "seer_putih"} and s.owned == {"seer_putih"}

        # permintaan macet -> tombol aktif lagi setelah batas waktu
        s.equip("seer", None)
        assert s.busy()
        s.pending = (s.pending[0], s.pending[1], time.time() - SH.REQUEST_TIMEOUT - 1)
        s.tick()
        assert not s.busy()
    finally:
        fb.restore()


def test_confirm_expires():
    s = SH.Shop({})
    s.enabled = True
    s.loaded = True
    s.confirm = ("seer_putih", time.time() - 0.1)
    assert not s.confirming("seer_putih")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)

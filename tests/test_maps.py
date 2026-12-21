"""Tes semua peta di core/maps.py + batas bersembunyi di rumah. Jalankan: python tests/test_maps.py"""
import json
import os
import sys

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import pygame  # noqa: E402

pygame.init()
pygame.display.set_mode((8, 8))
from core import maps as M  # noqa: E402
from core import sprites  # noqa: E402
from core.houses import NightShelter  # noqa: E402
from core.tilemap import load_map  # noqa: E402


class FakePlayer:
    def __init__(self):
        self.hitbox = pygame.Rect(0, 0, sprites.HITBOX_W, sprites.HITBOX_H)
        self.pos = pygame.math.Vector2(0, 0)

    def sync_rect(self):
        pass


def test_registry():
    assert M.get(None)["id"] == M.DEFAULT_ID and M.get("tidak-ada")["id"] == M.DEFAULT_ID
    assert M.valid_id("riverside") == "riverside"
    assert len({m["id"] for m in M.MAPS}) == len(M.MAPS)


def test_every_map_is_playable():
    for entry in M.MAPS:
        gm = load_map(os.path.join(ROOT, "assets", "maps", entry["file"]))
        name = entry["id"]
        assert sorted(gm.doors) == list(range(1, 11)), (name, sorted(gm.doors))     # 10 rumah, tiap rumah 1 pintu
        assert gm.bonfire_spot is not None, name
        assert not [w for w in gm.warnings if "tidak ditemukan" in w], (name, gm.warnings)
        p = FakePlayer()
        for n in gm.doors:                                                        # bisa muncul di depan tiap pintu
            assert gm.place_at_door(p, n), (name, n)
            assert p.hitbox.collidelist(gm.obstacles) == -1
        pts = json.load(open(os.path.join(ROOT, "assets", "maps", entry["quests"]), encoding="utf-8"))["points"]
        for kind in ("bonfire", "wood", "twig", "water", "straw", "flint", "herb", "amulet", "lantern", "mappiece", "pouch"):
            assert pts.get(kind), (name, kind)
        for kind, lst in pts.items():
            if kind == "bonfire":
                continue
            for x, y in lst:
                assert pygame.Rect(x - 4, y - 4, 8, 8).collidelist(gm.obstacles) == -1, (name, kind, x, y)
        assert os.path.exists(os.path.join(ROOT, "assets", "maps", entry["preview"])), name


def test_night_shelter():
    s = NightShelter(limit=10)
    assert not s.update(True, 1, True, False, 30)          # sebelum serangan dibuka: tidak dihitung
    assert s.left() == 10
    assert not s.update(True, 1, False, True, 30)          # di luar rumah: tidak dihitung
    assert not s.update(True, 1, True, True, 6)
    assert s.update(True, 1, True, True, 5)                # habis -> True sekali
    assert s.locked() and not s.update(True, 1, True, True, 5)
    assert not s.update(True, 2, False, True, 0.1) and not s.locked() and s.left() == 10    # malam baru: penuh lagi
    s.update(True, 2, True, True, 4)
    s.update(False, 2, False, False, 0.1)                  # siang: reset
    assert s.left() == 10 and not s.locked()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)

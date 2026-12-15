"""
Buat assets/maps/quest_points.json (titik quest otomatis). Jalankan dari folder proyek:
    python tools/gen_quest_points.py
File peta (.tmx) TIDAK diubah. Hasil bisa Anda edit manual (koordinat px dunia = titik KAKI/tengah titik quest),
atau buat object layer "Quest" di Tiled (nama objek = jenis titik) -- layer itu dipakai bila ada.
"""
import json
import os
import random
import sys

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import pygame  # noqa: E402

pygame.init()
pygame.display.set_mode((8, 8))
from core.tilemap import load_map  # noqa: E402

COUNTS = [("bonfire", 1), ("wood", 4), ("twig", 4), ("straw", 3), ("water", 3), ("flint", 2),
          ("herb", 6), ("amulet", 2), ("lantern", 2), ("mappiece", 2), ("pouch", 4)]
FAR = {"amulet"}                      # jenis yang ditaruh jauh dari api unggun
MARGIN = 28                           # jarak aman dari tabrakan (px dunia)


def main():
    gm = load_map(os.path.join(ROOT, "assets", "maps", "Cindaku_Village.tmx"))
    rng = random.Random(20260101)
    doors = [r.inflate(80, 80) for rs in gm.doors.values() for r in rs]
    obs = gm.obstacles

    def ok(x, y):
        box = pygame.Rect(0, 0, MARGIN * 2, MARGIN * 2)
        box.center = (x, y)
        return (60 < x < gm.width - 60 and 60 < y < gm.height - 60 and box.collidelist(obs) == -1
                and box.collidelist(doors) == -1)

    t = gm.tile
    cands = [(x, y) for y in range(t * 2, gm.height - t * 2, t) for x in range(t * 2, gm.width - t * 2, t) if ok(x, y)]
    paths = [p for p in gm.path_spawns if ok(*p)]
    cx, cy = gm.width // 2, gm.height // 2
    pool = paths if len(paths) > 40 else cands
    fire = min(pool, key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)
    pts = {"bonfire": [fire]}
    taken = [fire]

    def dist(a, b):
        return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5

    for kind, n in COUNTS[1:]:
        for _ in range(n):
            best, best_s = None, -1
            for p in rng.sample(cands, min(len(cands), 400)):
                near = min(dist(p, q) for q in taken)
                d_fire = dist(p, fire)
                if near < 110 or d_fire < 130:
                    continue
                score = near + (d_fire * 1.5 if kind in FAR else -abs(d_fire - 420) * 0.3)
                if score > best_s:
                    best, best_s = p, score
            if best is None:
                best = rng.choice(cands)
            pts.setdefault(kind, []).append(best)
            taken.append(best)

    out = {"_info": "Koordinat px dunia. Ubah bebas; jenis: " + ", ".join(k for k, _ in COUNTS),
           "points": {k: [[int(x), int(y)] for x, y in v] for k, v in pts.items()}}
    dst = os.path.join(ROOT, "assets", "maps", "quest_points.json")
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    print("ditulis", dst, {k: len(v) for k, v in pts.items()}, "peta", gm.width, gm.height, "kandidat", len(cands))


if __name__ == "__main__":
    main()

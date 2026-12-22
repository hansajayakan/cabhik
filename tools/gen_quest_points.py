"""
Buat file titik quest otomatis untuk sebuah peta (lihat core/maps.py). Jalankan dari folder proyek:
    python tools/gen_quest_points.py            # peta bawaan (Desa Cindaku) -> assets/maps/quest_points.json
    python tools/gen_quest_points.py riverside  # peta lain sesuai id di core/maps.py
File peta (.tmx) TIDAK diubah. Titik hanya ditaruh di tanah yang BISA DICAPAI pemain dari api unggun. Hasil bisa Anda edit manual (koordinat px dunia = titik KAKI/tengah titik quest),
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
from core import maps as M  # noqa: E402
from core import sprites  # noqa: E402

# jenis: (jumlah, tanda_peta, jarak_maks_ke_tanda). Titik ditaruh di tanah yang BISA DIINJAK dekat tanda
# (tanda dicatat loader peta: air, batang pohon, sawah, batu, tanaman). Tanpa tanda = acak.
COUNTS = [("wood", 10, "tree", 56), ("twig", 10, "tree", 90), ("straw", 6, "farm", 56), ("water", 6, "water", 52),
          ("flint", 6, "rock", 56), ("herb", 10, "veg", 56), ("amulet", 5, None, 0), ("lantern", 5, None, 0),
          ("mappiece", 6, None, 0), ("pouch", 8, None, 0)]
# Jumlah ini adalah KANDIDAT; tiap malam hanya sebagian yang aktif (quests.ACTIVE_PER_KIND), supaya posisi tak dihafal.
MAX_FIRE = {"wood": 650, "twig": 650, "straw": 650, "herb": 650, "flint": 700}     # sumber bahan tidak terlalu jauh dari api
FAR = {"amulet"}                      # jenis yang ditaruh jauh dari api unggun
MARGIN = 20                           # jarak aman dari tabrakan (px dunia)
MIN_GAP = 70                          # jarak minimum antar titik


def reachable(gm, start, step=8):
    """Sel (x//step, y//step) yang bisa dicapai kaki pemain dari `start` (flood fill dengan hitbox asli)."""
    hw, hh = sprites.HITBOX_W, sprites.HITBOX_H

    def free(x, y):
        r = pygame.Rect(0, 0, hw, hh)
        r.midbottom = (x, y)
        return r.left >= 0 and r.top >= 0 and r.right <= gm.width and r.bottom <= gm.height and r.collidelist(gm.obstacles) == -1
    sx, sy = (int(start[0]) // step) * step, (int(start[1]) // step) * step
    for dy in range(0, 120, step):                         # titik mulai bebas terdekat di bawah api
        if free(sx, sy + dy):
            sy += dy
            break
    seen, todo = {(sx, sy)}, [(sx, sy)]
    while todo:
        x, y = todo.pop()
        for nx, ny in ((x + step, y), (x - step, y), (x, y + step), (x, y - step)):
            if (nx, ny) not in seen and free(nx, ny):
                seen.add((nx, ny))
                todo.append((nx, ny))
    return {(x // step, y // step) for x, y in seen}


def main():
    entry = M.get(sys.argv[1] if len(sys.argv) > 1 else M.DEFAULT_ID)
    gm = load_map(os.path.join(ROOT, "assets", "maps", entry["file"]))
    rng = random.Random(20260101)
    doors = [r.inflate(80, 80) for rs in gm.doors.values() for r in rs]
    obs = gm.obstacles
    reach = reachable(gm, gm.bonfire_spot or (gm.width // 2, gm.height // 2))

    def ok(x, y):
        box = pygame.Rect(0, 0, MARGIN * 2, MARGIN * 2)
        box.center = (x, y)
        return (60 < x < gm.width - 60 and 60 < y < gm.height - 60 and box.collidelist(obs) == -1
                and box.collidelist(doors) == -1 and (x // 8, y // 8) in reach)

    t = gm.tile // 2
    cands = [(x, y) for y in range(t * 3, gm.height - t * 3, t) for x in range(t * 3, gm.width - t * 3, t) if ok(x, y)]
    fire = gm.bonfire_spot
    if fire is None:                  # peta tanpa api bawaan: dekat tengah, di jalan
        cx, cy = gm.width // 2, gm.height // 2
        pool = [p for p in gm.path_spawns if ok(*p)] or cands
        fire = min(pool, key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)
    fire = (int(fire[0]), int(fire[1]))
    pts = {"bonfire": [fire]}
    taken = [fire]

    def dist(a, b):
        return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5

    for kind, n, mark, reach in COUNTS:
        pool = cands
        if mark and gm.tile_marks.get(mark):
            ms = gm.tile_marks[mark]
            anch = [p for p in cands if any(dist(p, m) <= reach for m in ms)]
            if kind == "water" and anch:               # tepi sungai TERDEKAT dengan api unggun
                anch.sort(key=lambda p: dist(p, fire))
                anch = anch[:max(40, len(anch) // 5)]
            elif kind in MAX_FIRE:
                lim = MAX_FIRE[kind] * max(1.0, gm.width / 2080.0)       # peta lebih besar dari Desa Cindaku: batas ikut membesar
                near_fire = [p for p in anch if dist(p, fire) <= lim]
                anch = near_fire or anch
            if anch:
                pool = anch
            else:
                print("PERINGATAN: tak ada tanah dekat tanda", mark, "-> acak")
        for _ in range(n):
            best, best_s = None, -1e9
            for p in rng.sample(pool, min(len(pool), 500)):
                near = min(dist(p, q) for q in taken)
                d_fire = dist(p, fire)
                if near < MIN_GAP or d_fire < 110:
                    continue
                score = near + (d_fire * 1.5 if kind in FAR else -abs(d_fire - 420) * 0.3 if not mark else 0)
                if score > best_s:
                    best, best_s = p, score
            if best is None:
                best = rng.choice(pool)
            pts.setdefault(kind, []).append(best)
            taken.append(best)

    out = {"_info": "Koordinat px dunia. Ubah bebas; jenis: " + ", ".join(["bonfire"] + [c[0] for c in COUNTS]),
           "points": {k: [[int(x), int(y)] for x, y in v] for k, v in pts.items()}}
    dst = os.path.join(ROOT, "assets", "maps", entry["quests"])
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    print("ditulis", dst, {k: len(v) for k, v in pts.items()}, "peta", gm.width, gm.height, "kandidat", len(cands))


if __name__ == "__main__":
    main()

"""
Buat gambar pratinjau tiap peta (untuk dialog Create Room) dari file .tmx-nya. Jalankan dari folder proyek:
    python tools/gen_map_previews.py
Hasil: assets/maps/previews/<id>.png (lihat core/maps.py). Jalankan ulang setelah mengubah peta di Tiled.
"""
import os
import sys

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import pygame  # noqa: E402

pygame.init()
pygame.display.set_mode((8, 8))
from core.tilemap import load_map  # noqa: E402
from core import maps as M  # noqa: E402

SIZE = 384          # px; ditampilkan diperkecil/diperbesar pas ke dialog


def main():
    out_dir = os.path.join(ROOT, "assets", "maps", "previews")
    os.makedirs(out_dir, exist_ok=True)
    for entry in M.MAPS:
        gm = load_map(os.path.join(ROOT, "assets", "maps", entry["file"]), scale=1)
        full = pygame.Surface((gm.width, gm.height))
        whole = pygame.Rect(0, 0, gm.width, gm.height)
        for key in ("below", "same", "above"):
            gm.draw(key, full, whole)
        k = SIZE / float(max(gm.width, gm.height))
        img = pygame.transform.smoothscale(full, (int(gm.width * k), int(gm.height * k)))
        if img.get_size() != (SIZE, SIZE):                  # peta tidak persegi: taruh di tengah kotak gelap
            box = pygame.Surface((SIZE, SIZE))
            box.fill((30, 30, 30))
            box.blit(img, img.get_rect(center=(SIZE // 2, SIZE // 2)))
            img = box
        dst = os.path.join(ROOT, "assets", "maps", entry["preview"])
        pygame.image.save(img, dst)
        print("ditulis", dst)


if __name__ == "__main__":
    main()

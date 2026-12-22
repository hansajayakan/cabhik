"""
Salin 12 file PNG tileset yang dipakai Cindaku_Village.tmx dari folder
"Pixel Crawler - Free Pack" ke assets/maps/tilesets/.

Pakai:
    python prepare_tilesets.py "C:/path/ke/Pixel Crawler - Free Pack"
(jalankan dari folder proyek CABHIK). Folder "Pixel Crawler - Free Pack" TIDAK perlu
disalin utuh -- hanya 12 PNG ini yang dibutuhkan game (dan ikut ke-upload ke web).
"""
import os
import shutil
import sys

NEEDED = {
    "Floors_Tiles.png": "Environment/Tilesets",
    "Water_tiles.png": "Environment/Tilesets",
    "Vegetation.png": "Environment/Props/Static",
    "Furniture.png": "Environment/Props/Static",
    "Rocks.png": "Environment/Props/Static",
    "Farm.png": "Environment/Props/Static",
    "Walls.png": "Environment/Structures/Buildings",
    "Roofs.png": "Environment/Structures/Buildings",
    "Props.png": "Environment/Structures/Buildings",
    "Size_03.png": "Environment/Props/Static/Trees/Model_01",
    "Bonfire_02-Sheet.png": "Environment/Structures/Stations/Bonfire",
    "Fire_01-Sheet.png": "Environment/Structures/Stations/Bonfire",
}


def find(pack, name, rel):
    direct = os.path.join(pack, *rel.split("/"), name)
    if os.path.isfile(direct):
        return direct
    for folder, _dirs, files in os.walk(pack):       # cadangan: cari di seluruh folder
        if name in files:
            return os.path.join(folder, name)
    return None


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    pack = sys.argv[1]
    dest = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "maps", "tilesets")
    os.makedirs(dest, exist_ok=True)
    missing = 0
    for name, rel in NEEDED.items():
        found = find(pack, name, rel)
        if found:
            shutil.copy2(found, os.path.join(dest, name))
            print("OK     ", name)
        else:
            missing += 1
            print("HILANG ", name)
    print(f"\nSelesai: {len(NEEDED) - missing}/{len(NEEDED)} file disalin ke {dest}")


if __name__ == "__main__":
    main()
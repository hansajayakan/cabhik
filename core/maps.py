"""
Daftar peta desa yang bisa dipilih host saat membuat room.

Tiap peta: file .tmx di assets/maps/, file titik quest (JSON) dan gambar pratinjau untuk dialog Create Room.
Peta DALAM rumah sama untuk semua peta (HOUSE_FILE).

Menambah peta baru:
  1. Taruh .tmx di assets/maps/ (tileset di assets/maps/tilesets/). Susun layer ke grup Below / Same / Above,
     beri tabrakan di object layer berisi kata "collision", dan buat grup House1..House_10 masing-masing dengan
     object layer "Doors" (lihat core/tilemap.py).
  2. Tambahkan entri di MAPS di bawah.
  3. Jalankan:  python tools/gen_quest_points.py <id>   lalu   python tools/gen_map_previews.py
"""

DEFAULT_ID = "cindaku"
HOUSE_FILE = "House1.5.tmx"          # peta dalam rumah (satu template untuk semua rumah, semua peta)

MAPS = [
    {"id": "cindaku", "name": "Desa Cindaku", "file": "Cindaku_Village.tmx",
     "quests": "quest_points.json", "preview": "previews/cindaku.png",
     "desc": "Desa di tengah hutan dengan balai desa dan danau kecil."},
    {"id": "riverside", "name": "Desa Tepi Sungai", "file": "Riverside_Village.tmx",
     "quests": "quest_points_riverside.json", "preview": "previews/riverside.png",
     "desc": "Desa lebih luas dikelilingi sungai, jembatan, dan ladang."},
]
_BY_ID = {m["id"]: m for m in MAPS}


def get(map_id):
    """Entri peta untuk `map_id`; id tak dikenal (mis. room dari versi lama) = peta bawaan."""
    return _BY_ID.get(map_id or "") or _BY_ID[DEFAULT_ID]


def valid_id(map_id):
    return get(map_id)["id"]


# ----------------------------------------------------------------------
# Memuat peta desa ke ctx (hanya SATU peta desa di memori: peta besar = puluhan MB di browser HP)
# ----------------------------------------------------------------------
def _path(base_dir, fname):
    import os
    return os.path.join(base_dir, "assets", "maps", fname)


def preload(ctx, map_id, base_dir):
    """Mulai memuat peta `map_id` di latar belakang (mis. saat masuk lobby), supaya Start tidak menunggu."""
    import asyncio
    from .tilemap import load_map_async
    mid = valid_id(map_id)
    if ctx.get("map_id") == mid and ctx.get("game_map") is not None:
        return
    task = ctx.get("_map_task")
    if task and task[0] == mid:
        return
    if ctx.get("game_map") is not None:        # lepas peta lain dulu (hemat memori)
        ctx["game_map"], ctx["minimap"], ctx["obstacles"], ctx["map_id"] = None, None, [], None
    ctx["_map_task"] = (mid, asyncio.ensure_future(load_map_async(_path(base_dir, get(mid)["file"]))))


async def use(ctx, map_id, base_dir):
    """Pastikan ctx["game_map"] = peta `map_id` (menunggu/memuat bila perlu). Return True bila berhasil."""
    from . import web_bridge
    mid = valid_id(map_id)
    if ctx.get("map_id") == mid and ctx.get("game_map") is not None:
        return True
    preload(ctx, mid, base_dir)
    task = ctx.get("_map_task")
    try:
        gm = await task[1]
    except Exception as e:
        web_bridge.log("Gagal memuat peta %s: %s" % (mid, e))
        ctx["_map_task"] = None
        return False
    ctx["_map_task"] = None
    set_loaded(ctx, mid, gm)
    return True


def set_loaded(ctx, map_id, gm):
    """Pasang peta desa yang sudah dimuat (peta lama dilepas dari memori)."""
    from .camera import Camera
    ctx["game_map"] = gm
    ctx["map_id"] = valid_id(map_id)
    ctx["minimap"] = None                      # dibuat ulang untuk peta ini di layar game
    ctx["camera"] = Camera(gm.width, gm.height)
    ctx["obstacles"] = gm.obstacles
    ctx["map_width"], ctx["map_height"] = gm.width, gm.height

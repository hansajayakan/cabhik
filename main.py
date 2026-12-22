import os
import sys
import asyncio
import traceback

import pygame

from core import web_bridge
from core import audio
from core import maps
from core.tilemap import load_map_async

# Import layar-layar
from screens.auth_screen import run_auth
from screens.menu_screen import run_menu
from screens.play_screen import run_play

pygame.init()
screen = pygame.display.set_mode((800, 600), pygame.RESIZABLE)
pygame.display.set_caption("Kartu Hantu Nusantara (CABHIK)")

SUPABASE_URL = "https://ckfhopanlonbqppseoqt.supabase.co"
SUPABASE_KEY = "sb_publishable_Xg6yvPiOqr7GRbtYLApeUQ_Z9U9RkhW"



async def main():
    global screen
    base_dir = os.path.dirname(os.path.abspath(__file__))

    # Peta dimuat di latar belakang selama pemain masih di layar login,
    # jadi tidak ada layar yang membeku. Peta desa bawaan + peta dalam rumah (sama untuk semua peta desa).
    # Peta desa lain (dipilih host saat Create Room) dimuat saat masuk lobby -- lihat core/maps.py.
    house_task = asyncio.ensure_future(load_map_async(os.path.join(base_dir, 'assets', 'maps', maps.HOUSE_FILE)))

    async def ensure_map():
        try:
            if ctx.get("house_map") is None:
                ctx["house_map"] = await house_task
            if ctx.get("game_map") is None:
                return await maps.use(ctx, ctx.get("map_id") or maps.DEFAULT_ID, base_dir)
        except Exception:
            web_bridge.log("Gagal memuat map:\n" + traceback.format_exc())
            return False
        return True

    # PENTING: Gunakan dynamic import agar Pygbag tidak ikut mendownload pydantic/supabase ke web
    supabase_client = None
    if not web_bridge.IS_WEB:
        supabase_mod = __import__("supabase", fromlist=["create_client"])
        supabase_client = supabase_mod.create_client(SUPABASE_URL, SUPABASE_KEY)

    # Context Manager untuk membagikan data antar layar
    ctx = {
        "state": "AUTH",
        "WIDTH": 800,
        "HEIGHT": 600,
        "SUPABASE_URL": SUPABASE_URL,
        "SUPABASE_KEY": SUPABASE_KEY,
        "supabase": supabase_client,
        "username": "",
        "network": None,
        "player": None,
        "game_map": None,
        "house_map": None,
        "houses": None,          # HouseRegistry, dibuat saat game dimulai
        "my_house": None,
        "camera": None,
        "obstacles": [],
        "quality": web_bridge.pref_get("quality", "normal"),     # "normal" | "low" (Settings)
    }

    audio.AUDIO.init()
    maps.preload(ctx, maps.DEFAULT_ID, base_dir)

    # Router perpindahan layar
    while ctx["state"] != "QUIT":
        web_bridge.log("state =", ctx["state"])
        if ctx["state"] == "AUTH":
            await run_auth(screen, ctx)
        elif ctx["state"] in ("MENU", "PLAYING"):
            if not await ensure_map():
                if not web_bridge.IS_WEB:
                    pygame.quit()
                    sys.exit()
                return
            if ctx["state"] == "MENU":
                await run_menu(screen, ctx)
            else:
                try:
                    await run_play(screen, ctx)
                except Exception:
                    # Jangan biarkan satu error membekukan game: catat, lalu kembali ke daftar room.
                    # Room yang masih berjalan muncul sebagai "Sedang bermain" sehingga bisa dimasuki lagi.
                    web_bridge.log("CRASH di run_play:\n" + traceback.format_exc())
                    try:
                        if ctx.get("network"):
                            await ctx["network"].disconnect()
                    except Exception:
                        pass
                    ctx["network"] = None
                    ctx["player"] = None
                    ctx["open_dialog"] = "rooms"
                    ctx["state"] = "MENU"

    # Cleanup jaringan sebelum keluar
    if ctx["network"]:
        await ctx["network"].disconnect()

    if not web_bridge.IS_WEB:
        pygame.quit()
        sys.exit()


async def safe_main():
    try:
        await main()
    except BaseException:
        web_bridge.log("CRASH:\n" + traceback.format_exc())
        raise

if __name__ == '__main__':
    asyncio.run(safe_main())
import pygame
import asyncio
import time
import os

from core import web_bridge
from core import play_ui
from core import sprites
from core import night_ui
from core import hud_extra
from core import gameflow as gf
from core import roles as R


async def _leave_game(ctx, network, player):
    """Pemain menekan Exit di menu game: keluar dari room & kembali ke lobby
    (menu utama dengan dialog Room List terbuka)."""
    web_bridge.log("run_play: Exit -> kembali ke lobby")
    flow = ctx.get("flow")
    if flow and not flow.over and flow.started and not getattr(flow, "rejoin_denied", False):
        try:
            flow.leave()                    # keluar permanen: dianggap tewas, tidak bisa masuk lagi
            await asyncio.sleep(0.15)
            flow.send({"e": "quit", "uid": flow.me})       # kirim dua kali (cadangan bila paket pertama hilang)
        except Exception:
            pass
    if network:
        try:
            # kabari pemain lain supaya sprite kita langsung hilang
            network.send_position(
                player_id=network.my_id,
                username=getattr(network, "display_name", None) or network.my_id.replace("user_", ""),
                x=player.hitbox.centerx, y=player.hitbox.bottom,
                status="exit", role=player.role,
            )
        except Exception:
            pass
        await asyncio.sleep(0.25)   # beri waktu pesan terkirim sebelum channel ditutup
        try:
            await network.disconnect()
        except Exception as e:
            web_bridge.log("disconnect gagal:", e)
    try:
        web_bridge.js_call("cahikGameAdClear")      # berhenti mengiklankan room yang sedang bermain
    except Exception:
        pass
    ctx["network"] = None
    ctx["player"] = None
    ctx["flow"] = None
    ctx["houses"] = None
    ctx["game_ad"] = None
    ctx["open_dialog"] = "rooms"    # dibaca run_menu
    ctx["state"] = "MENU"


# Dunia digambar pada resolusi "logis" ~540 piksel tinggi lalu diperbesar bulat (2x, 3x, ...)
# ke ukuran window. Jadi fullscreen 1080p/1440p/4K tidak lebih berat dari window kecil, dan
# tampilan pixel-art tetap tajam. (Window <= 1079 px tinggi memakai skala 1x = apa adanya.)
TARGET_H = 540
FADE_T = 0.22            # detik: lama pudar masuk/keluar rumah
FPS_LOG_EVERY = 5.0       # detik; cetak FPS ke console browser (bantu diagnosa)


async def run_play(screen, ctx):
    clock = pygame.time.Clock()

    # Ambil data dari context
    player = ctx["player"]
    network = ctx["network"]
    maps = {"village": ctx["game_map"], "house": ctx.get("house_map")}
    flow = ctx.get("flow")                  # GameFlow: siang/voting/malam & kemenangan
    if flow and network:                    # daftar pemain online -> dipakai bila host macet & perlu diganti
        flow.peers = lambda: [u for u, d in network.other_players.items()
                              if time.time() - d.get("last_update", 0) < 12]
    t_start = time.time()
    last_reconnect = 0.0                    # kapan terakhir memaksa sambung ulang channel game
    quit_seen = set(flow.quit) if flow else set()
    night_t = 0.0                           # 0 = siang ... 1 = malam penuh (dihaluskan)
    picker = None                           # PickList (daftar nama) yang sedang terbuka
    picker_kind = None                      # "use" (kemampuan malam) / "vote"
    over_ui = None                          # layar akhir (pemenang) setelah game selesai
    banner = ("", 0.0)                      # (teks besar "Malam ke-2", waktu mulai)
    ghost_imgs = {}                         # cache gambar transparan untuk hantu
    prologue_done = False
    force_to = None                         # "house" / "village": pindah scene karena alur game
    names = (flow.names if flow else {})
    scene = "village"
    cur = maps[scene]                       # peta yang sedang dimainkan
    houses = ctx.get("houses")              # HouseRegistry (siapa punya rumah mana, siapa yang sudah mati)
    my_house = ctx.get("my_house")
    my_uid = ctx.get("user_id")
    armed = True                            # pemicu pintu baru aktif lagi setelah pemain menjauh dari pintu
    fade = None                             # {"phase": "out"|"in", "t": detik, "target": scene}
    deny_until = 0.0                        # jeda pesan "bukan rumahmu" supaya tidak berulang tiap frame
    overlay_cache = {}
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    # Font dan cache nama tag pemain (nama sendiri hijau, pemain lain putih)
    name_font = pygame.font.Font(None, 20)
    name_tag_cache = {}  # { (nama, warna) : Surface }
    my_name = str(getattr(network, "display_name", None) or ctx.get("username") or "")

    def name_tag(name, color):
        key = (name, color)
        surf = name_tag_cache.get(key)
        if surf is None:
            fg, sh = name_font.render(name, True, color), name_font.render(name, True, (0, 0, 0))
            surf = pygame.Surface((fg.get_width() + 2, fg.get_height() + 2), pygame.SRCALPHA)
            for dx, dy in ((0, 1), (2, 1), (1, 0), (1, 2)):      # garis tepi hitam supaya terbaca di mana pun
                surf.blit(sh, (dx, dy))
            surf.blit(fg, (1, 1))
            name_tag_cache[key] = surf
        return surf
    NAME_OTHER, NAME_ME = (255, 255, 255), (110, 255, 120)

    # HUD: prolog teks berjalan, tombol hamburger, badge peran
    hud = play_ui.PlayHUD(player.role)
    hud.begin()
    if flow and getattr(flow, "rejoin", False):          # masuk kembali di tengah game: tanpa prolog
        hud.dialog.idx = len(hud.dialog.lines)
        prologue_done = True
    minimap = ctx.get("minimap")
    if minimap is None and ctx.get("game_map") is not None:
        try:
            minimap = ctx["minimap"] = hud_extra.Minimap(ctx["game_map"])    # dirender sekali, dipakai ulang
        except Exception as e:
            web_bridge.log("minimap gagal:", e)
    chat = hud_extra.ChatBox()
    chat_phases = ("day", "vote")                        # chat hanya aktif di sesi ini
    my_door_pt = None
    if my_house and ctx["game_map"].doors.get(my_house):
        r0 = ctx["game_map"].doors[my_house][0]
        my_door_pt = (r0.centerx, r0.centery)

    def effective_scene():
        """Scene tujuan: kalau sedang pudar menuju rumah, anggap sudah di rumah (supaya tidak terjebak di dalam)."""
        if fade is not None and fade.get("target"):
            return fade["target"]
        return scene

    def advertise_state():
        """Perbarui iklan room 'Sedang bermain' (daftar pemain yang sudah keluar & jumlah yang masih ada)."""
        ad = ctx.get("game_ad")
        if not ad or not flow:
            return
        ad["left"] = sorted(flow.quit)
        ad["count"] = max(1, sum(1 for u in flow.roles if u not in flow.quit))
        try:
            import json as _json
            web_bridge.js_call("cahikGameAdvertise", _json.dumps(ad), ctx.get("username", ""), my_uid or "")
        except Exception:
            pass

    def switch_scene(target):
        """Pindah ke scene `target` dan taruh pemain di titik yang tepat."""
        nonlocal scene, cur
        scene, cur = target, maps[target.split(":")[0]]
        player.set_scene(target)
        if target.startswith("house"):
            cur.place_player(player, my_uid or "")            # titik "player_spawn" di peta rumah
        elif not (my_house and cur.place_at_door(player, my_house)):
            cur.place_player(player, my_uid or "")

    def camera_offset(m, rect, lw, lh):
        """Posisi kamera: ikuti pemain, tertahan di tepi peta; peta kecil (rumah) ditaruh di tengah."""
        def axis(size_map, size_view, center):
            if size_map <= size_view:
                return (size_view - size_map) // 2
            return min(0, max(size_view - size_map, size_view // 2 - center))
        return axis(m.width, lw, rect.centerx), axis(m.height, lh, rect.centery)

    def ghostify(img):
        """Salinan transparan (hantu) dari sebuah frame sprite, di-cache."""
        g = ghost_imgs.get(id(img))
        if g is None:
            g = img.copy()
            g.fill((150, 190, 255, 255), special_flags=pygame.BLEND_RGBA_MULT)
            g.set_alpha(120)
            ghost_imgs[id(img)] = (g, img)
            return g
        return g[0]

    def nearest_target():
        """Pemain hidup terdekat (di desa) dalam jangkauan serang, atau None."""
        best, best_d, reason = None, 1e9, ""
        fx, fy = player.hitbox.centerx, player.hitbox.bottom
        rng = flow.strike_range()
        for uid, d in (network.other_players.items() if network else []):
            if d.get("ghost") or d.get("scene", "village") != "village":
                continue
            dist = ((d["current_x"] - fx) ** 2 + (d["current_y"] - fy) ** 2) ** 0.5
            if dist <= rng and dist < best_d:
                ok, why = flow.can_target(uid)
                if ok:
                    best, best_d, reason = uid, dist, ""
                elif best is None:
                    reason = why
        return best, reason

    def do_action():
        """Tombol aksi (E). Return PickList bila perlu memilih dari daftar."""
        if flow.phase == "vote":
            if not flow.can_vote():
                hud.menu.say("Kamu sudah memberi suara." if flow.has_voted() else "Hantu tidak bisa voting.")
                return None
            return night_ui.PickList("Pilih yang ingin kamu keluarkan", flow.vote_list() + [("", "Lewati (tidak memilih)")])
        if not flow.can_use():
            hud.menu.say("Kemampuanmu sudah dipakai malam ini." if flow.used() else "Peranmu tidak punya kemampuan malam.")
            return None
        if flow.ability == "pick":
            title = "Pilih yang ingin kamu %s" % ("lindungi" if flow.my_role == "bodyguard" else "terawang")
            return night_ui.PickList(title, flow.pick_list())
        if scene != "village":
            hud.menu.say("Keluar rumah dulu untuk memburu!")
            return None
        t, why = nearest_target()
        if t is None:
            hud.menu.say(why or "Tidak ada orang yang cukup dekat.")
        else:
            flow.use(t)
        return None

    # Delta time
    last_time = time.time()
    canvas_cache = {}
    fps_t0, fps_frames = time.time(), 0

    running = True
    while running:
        now = time.time()
        dt = min(now - last_time, 0.05)  # batasi agar tidak loncat saat tab blur
        last_time = now

        clock.tick(60)
        W = screen.get_width()
        H = screen.get_height()
        ctx["WIDTH"] = W
        ctx["HEIGHT"] = H

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                ctx["state"] = "QUIT"
                return
            elif event.type == pygame.VIDEORESIZE:
                screen = web_bridge.handle_resize(event, ctx, screen)
                W = screen.get_width()
                H = screen.get_height()
                ctx["WIDTH"] = W
                ctx["HEIGHT"] = H

            if chat.open:                       # sedang mengetik chat: tombol lain diabaikan
                text = chat.handle_event(event)
                if text and flow and flow.phase in chat_phases and chat.can_send():
                    chat.last_sent = now
                    chat.add(my_name, text, player.ghost)
                    if network:
                        network.send_event({"e": "chat", "uid": my_uid, "name": my_name,
                                            "text": text[:hud_extra.CHAT_MAX_LEN], "ghost": player.ghost})
                continue
            if over_ui:                         # permainan selesai
                if over_ui.handle_event(event, (W, H)):
                    await _leave_game(ctx, network, player)
                    return
                continue
            if picker:                          # daftar nama terbuka: dia yang memegang input
                r = picker.handle_event(event, (W, H))
                if r:
                    if r[0] == "pick":
                        if picker_kind == "vote":
                            ok, why = flow.vote(r[1])
                            hud.menu.say(("Kamu memilih %s." % flow.name(r[1]) if r[1] else "Kamu melewati voting.")
                                         if ok else why, 2.5)
                        else:
                            ok, why = flow.use(r[1])
                            hud.menu.say("Dipilih: %s." % flow.name(r[1]) if ok else why, 2.5)
                    picker = None
                continue
            if (event.type == pygame.KEYDOWN and event.key == pygame.K_m and minimap is not None
                    and not hud.blocking and not picker):
                minimap.visible = not minimap.visible
                continue
            if (event.type == pygame.KEYDOWN and event.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and flow
                    and flow.phase in chat_phases and not hud.blocking and not picker and fade is None):
                chat.start()
                continue
            if (flow and flow.phase in ("vote", "night") and not hud.blocking and fade is None and
                    ((event.type == pygame.KEYDOWN and event.key == pygame.K_e) or
                     (event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 and
                      night_ui.action_button_rect(screen).collidepoint(event.pos) and
                      (flow.ability or flow.phase == "vote")))):
                picker = do_action()
                picker_kind = "vote" if flow.phase == "vote" else "use"
                continue
            if hud.handle_event(event, (W, H)) == "exit":
                await _leave_game(ctx, network, player)
                return

        # Poll network (aman di desktop maupun web)
        if network:
            network.poll_web_incoming()

        # --- Nama pemain: ambil dari posisi yang diterima (selalu membawa username), melengkapi daftar nama
        if flow and network:
            for uid, d in network.other_players.items():
                nm = d.get("username")
                if nm and flow.names.get(uid) != nm:
                    flow.names[uid] = nm

        # --- Alur siang/malam: jaringan -> GameFlow -> efek UI
        if flow:
            if network:
                for ev in network.poll_events():
                    if ev.get("e") == "chat":
                        if (flow.phase in chat_phases and ev.get("uid") != my_uid and
                                (player.ghost or not ev.get("ghost"))):
                            chat.add(ev.get("name") or "?", ev.get("text", ""), ev.get("ghost"))
                    else:
                        flow.handle_event(ev)
            if not prologue_done and not hud.dialog.active:
                prologue_done = True
                flow.begin()                                   # hanya host yang benar-benar memulai
            flow.update()
            for eff in flow.pop_effects():
                kind = eff[0]
                if kind == "dead":
                    for uid in eff[1]:
                        if houses:
                            houses.kill(uid)
                        if uid == my_uid:               # aku tewas -> jadi hantu
                            player.set_ghost(True)
                            hud.say([night_ui.GHOST_INTRO])
                            if effective_scene() != "village":
                                force_to = "village"
                elif kind == "day":
                    banner = ("Hari ke-%d" % eff[1], now)
                    if effective_scene() != "village" and not player.ghost:
                        force_to = "village"                 # siang: semua keluar rumah (jangan sampai ada yang terjebak)
                elif kind == "vote":
                    banner = ("Voting hari ke-%d" % eff[1], now)
                    hud.menu.say("Diskusi dulu: Enter = chat, E = beri suara.", 4.0)
                elif kind == "vote_result":
                    res = eff[1]
                    picker = None if picker_kind == "vote" else picker
                    if res.get("target"):
                        hud.say(night_ui.vote_lines(flow.name(res["target"]), res["tally"].get(res["target"], 0)))
                    else:
                        hud.say(night_ui.vote_lines(None, 0))
                elif kind == "over":
                    chat.clear()
                    ctx["game_ad"] = None
                    web_bridge.js_call("cahikGameAdClear")      # game selesai: room hilang dari daftar, tidak bisa dimasuki lagi
                    over_ui = night_ui.GameOver(flow, {k: v["name"] for k, v in R.ROLES.items()})
                    picker = None
                    hud.dialog.idx = len(hud.dialog.lines)        # tutup dialog agar layar akhir bersih
                elif kind == "host_changed":
                    hud.menu.say("Pengatur permainan berpindah ke %s." % flow.name(eff[1]), 3.0)
                elif kind == "night":
                    chat.clear()
                    banner = ("Malam ke-%d" % eff[1], now)
                    picker = None if picker_kind == "vote" else picker
                    if player.ghost:
                        hud.menu.say("Malam tiba. Saksikan para warga dari balik bayangan.", 3.5)
                    else:
                        hud.say(night_ui.night_intro(flow.my_role))
                        if effective_scene() == "village" and my_house and maps["house"] is not None:
                            force_to = "house"
                elif kind == "dawn":
                    dn = [flow.name(u) for u in eff[1]["dead"]]
                    hud.say(night_ui.dawn_lines(dn))
                    picker = None
                    if effective_scene() != "village" and not player.ghost:
                        force_to = "village"
                elif kind == "use_result":
                    res = eff[1]
                    if res.get("role") == "seer":
                        rname = R.ROLES.get(res.get("trole"), {}).get("name", "?")
                        hud.say(night_ui.seer_lines(flow.name(res["target"]), rname))
                    else:
                        hud.menu.say(night_ui.result_text(res, flow.name(res["target"])), 3.5)
            player.set_ghost(not flow.alive(my_uid))
            if flow.quit != quit_seen:                          # ada yang keluar: perbarui iklan room
                quit_seen = set(flow.quit)
                advertise_state()
            if getattr(flow, "rejoin", False):
                gone = my_uid in flow.quit
                no_game = flow.phase == "wait" and now - t_start > 10.0
                if gone or no_game:                              # masuk kembali ke game yang tidak ada / sudah dilarang
                    ctx["menu_toast"] = ("Kamu sudah keluar dari game ini." if gone else
                                         "Game itu sudah selesai atau tidak ada pemain di dalamnya.")
                    flow.rejoin_denied = True
                    await _leave_game(ctx, network, player)
                    return
            # koneksi diam-diam putus? (lama tak ada paket sama sekali padahal pemain lain seharusnya ada)
            if network and flow.started and not flow.over and now - last_reconnect > 12.0:
                others = [u for u in flow.roles if u != my_uid and u not in flow.dead and u not in flow.quit]
                age = web_bridge.last_rx_age()
                if others and age is not None and age > 14.0:
                    last_reconnect = now
                    web_bridge.log("sunyi %.0f dtk: sambung ulang channel game" % age)
                    web_bridge.game_reconnect()
                    player.last_status = None                    # kirim posisi segera setelah tersambung
            if force_to and fade is None:
                target = "house:%s" % my_house if force_to == "house" else "village"
                if target != scene:
                    fade, armed = {"phase": "out", "t": 0.0, "target": target}, False
                force_to = None

        # Ukuran kanvas dunia (logis) -- lihat TARGET_H di atas
        W, H = screen.get_size()
        zoom = max(1, H // TARGET_H)
        lw, lh = W // zoom, H // zoom
        if zoom == 1:
            canvas = screen
        else:
            canvas = canvas_cache.get((lw, lh))
            if canvas is None:
                canvas_cache.clear()
                canvas = canvas_cache[(lw, lh)] = pygame.Surface((lw, lh), 0, screen)

        # Saat prolog tampil / menu terbuka / transisi pintu, gerak dikunci (heartbeat jaringan tetap jalan)
        dup = bool(network and time.time() - getattr(network, "duplicate_seen", 0.0) < 8.0)
        keys = play_ui.NoKeys() if (hud.blocking or fade or picker or over_ui or dup or chat.open) else pygame.key.get_pressed()
        obstacles = cur.obstacles
        # hanya rintangan di sekitar pemain yang dicek (peta besar punya ratusan kotak)
        near = ([] if player.ghost else
                [obstacles[i] for i in player.hitbox.inflate(96, 96).collidelistall(obstacles)] if obstacles else [])
        player.move(keys, near, cur.width, cur.height, dt)

        # --- Pintu: masuk rumah sendiri (desa) / keluar rumah (dalam rumah)
        if fade is None and not hud.blocking and not player.ghost:
            hit_house = None
            if scene == "village":
                for hn, rects in cur.doors.items():
                    if player.hitbox.collidelist(rects) != -1:
                        hit_house = hn
                        break
                touching = hit_house is not None
            else:
                touching = bool(cur.exits) and player.hitbox.collidelist(cur.exits) != -1
            if not touching:
                armed = True
            elif armed:
                if scene == "village":
                    ok, why = houses.can_enter(my_uid, hit_house) if houses else (False, "Ini bukan rumahmu.")
                    if ok and maps["house"] is None:
                        ok, why = False, "Rumah belum siap."
                    if ok:
                        fade, armed = {"phase": "out", "t": 0.0, "target": "house:%s" % my_house}, False
                    elif now >= deny_until:
                        hud.menu.say(why)
                        deny_until = now + 2.5
                else:
                    fade, armed = {"phase": "out", "t": 0.0, "target": "village"}, False

        # --- Transisi layar (pudar ke hitam -> ganti peta -> pudar kembali)
        fade_alpha = 0
        if fade is not None:
            fade["t"] += dt
            if fade["phase"] == "out":
                if fade["t"] >= FADE_T:
                    switch_scene(fade["target"])
                    fade = {"phase": "in", "t": 0.0}
                    fade_alpha = 255
                else:
                    fade_alpha = int(255 * fade["t"] / FADE_T)
            else:
                if fade["t"] >= FADE_T:
                    fade = None
                else:
                    fade_alpha = int(255 * (1 - fade["t"] / FADE_T))

        obstacles = cur.obstacles
        cam_x, cam_y = camera_offset(cur, player.rect, lw, lh)
        canvas.fill((14, 11, 10) if scene == "house" else (30, 30, 30))
        view = pygame.Rect(-cam_x, -cam_y, lw, lh)      # bagian dunia yang terlihat

        # --- Lapisan bawah (tanah, air, jalan, ...)
        cur.draw("below", canvas, view)

        # --- Kumpulkan semua pemain sebagai "entitas" yang di-sort menurut posisi kaki
        my_fx, my_fy = player.hitbox.centerx, player.hitbox.bottom
        dark_view = bool(flow and flow.is_night and not player.ghost and scene == "village")
        vision_r = night_ui.VISION_R_CINDAKU if player.role == "cindaku" else night_ui.VISION_R
        entities = []     # (foot_y, fungsi gambar)
        tags = []         # (surface nama, x tengah, y atas kepala) -- digambar paling atas
        if network and network.other_players:
            current_time = time.time()
            LERP_SPEED = 8.0
            for p_id, p_data in list(network.other_players.items()):
                # Hapus pemain yang sudah tidak aktif
                if current_time - p_data.get("last_update", current_time) > 15:
                    del network.other_players[p_id]
                    continue

                target_x = p_data["target_x"]
                target_y = p_data["target_y"]

                # Lerp berbasis delta-time -> smooth di semua FPS
                alpha = min(1.0, LERP_SPEED * dt)
                curr_x = p_data["current_x"] + (target_x - p_data["current_x"]) * alpha
                curr_y = p_data["current_y"] + (target_y - p_data["current_y"]) * alpha
                p_data["current_x"] = curr_x
                p_data["current_y"] = curr_y

                # hanya tampilkan pemain yang ada di scene yang sama (desa / dalam rumah)
                if p_data.get("scene", "village") != scene:
                    continue
                other_ghost = bool(p_data.get("ghost"))
                if other_ghost and not player.ghost:
                    continue                      # hantu hanya terlihat oleh sesama hantu
                if dark_view and scene == "village":      # malam: hanya yang ada dalam jangkauan pandang
                    if ((curr_x - my_fx) ** 2 + (curr_y - my_fy) ** 2) ** 0.5 > vision_r + 12:
                        continue

                status = p_data.get("status", "idle")

                if status == 'left':
                    p_data["facing"] = "left"
                elif status == 'right':
                    p_data["facing"] = "right"
                facing = p_data.get("facing", "right")

                p_data.setdefault("frame_index", 0.0)

                look = sprites.look_for("ghost" if player.ghost else player.role, p_data.get("role", "villager"))
                sset = sprites.get(look)
                if status != "idle":
                    p_data["frame_index"] = (p_data["frame_index"] + sprites.ANIM_FPS * dt) % len(sset.right)
                    draw_img = sset.frame(facing, p_data["frame_index"])
                else:
                    p_data["frame_index"] = 0.0
                    draw_img = sset.idle_frame(facing)

                if other_ghost:
                    draw_img = ghostify(draw_img)
                # malam: nama pemain lain disembunyikan (kecuali sesama Cindaku, atau aku hantu)
                show_tag = (not dark_view and not (flow and flow.is_night and not player.ghost)) or player.ghost or (
                    player.role == "cindaku" and p_data.get("role") == "cindaku")
                tag = name_tag(str(p_data.get("username") or "Player"), NAME_OTHER) if show_tag else None

                # (x, y) yang diterima = titik KAKI pemain itu
                def draw_other(img=draw_img, x=curr_x, y=curr_y, ax=sset.anchor[facing], h=sset.h):
                    canvas.blit(img, (round(x) - ax + cam_x, round(y) - h + cam_y))
                if tag is not None:
                    tags.append((tag, round(curr_x) + cam_x, round(curr_y) - sset.h + cam_y))

                entities.append((curr_y, draw_other))

        def draw_me():
            img = ghostify(player.image) if player.ghost else player.image
            canvas.blit(img, (player.rect.x + cam_x, player.rect.y + cam_y))
        entities.append((player.hitbox.bottom, draw_me))
        entities.sort(key=lambda e: e[0])

        # --- Lapisan "Same": dipotong per baris tile di kaki tiap pemain, supaya bagian peta
        #     yang lebih selatan (atap/pohon di depan pemain) menutupi pemain, dan sebaliknya.
        tile = cur.tile
        done_y = view.top
        for foot_y, draw_fn in entities:
            cut = min(view.bottom, max(done_y, (int(foot_y) // tile + 1) * tile))
            if cut > done_y:
                cur.draw("same", canvas, view, done_y, cut)
                done_y = cut
            draw_fn()
        if done_y < view.bottom:
            cur.draw("same", canvas, view, done_y, view.bottom)

        # --- Lapisan atas (selalu menutupi pemain)
        cur.draw("above", canvas, view)

        # --- Suasana malam: peta dikalikan warna biru gelap (halus naik/turun)
        if flow:
            left = flow.vote_left()
            if flow.is_night:
                goal = 1.0
            elif left is not None and left <= gf.COUNTDOWN_FROM:
                goal = 0.35 * (1.0 - left / gf.COUNTDOWN_FROM)      # senja menjelang malam
            else:
                goal = 0.0
            night_t += (goal - night_t) * min(1.0, 2.5 * dt)
            night_ui.apply_tint(canvas, night_t, scene != "village")

        # --- Penglihatan malam: gelap kecuali lingkaran kecil di sekitar pemain (Cindaku lebih luas)
        if dark_view:
            night_ui.draw_vision(canvas, player.hitbox.centerx + cam_x, player.rect.centery + cam_y, vision_r)

        # --- Nama di atas kepala (nama sendiri hijau, lainnya putih), selalu terbaca
        tags.append((name_tag(my_name, NAME_ME), player.hitbox.centerx + cam_x, player.rect.top + cam_y))
        for surf, cx, top in tags:
            canvas.blit(surf, (cx - surf.get_width() // 2, top - surf.get_height() - 1))

        # --- Perbesar kanvas dunia ke layar (nearest, tajam), lalu HUD digambar di resolusi asli
        if zoom > 1:
            sw, sh = lw * zoom, lh * zoom
            pygame.transform.scale(canvas, (sw, sh), screen.subsurface((0, 0, sw, sh)))
            if sw < W:
                screen.fill((30, 30, 30), (sw, 0, W - sw, H))
            if sh < H:
                screen.fill((30, 30, 30), (0, sh, W, H - sh))

        if fade_alpha > 0:
            ov = overlay_cache.get((W, H))
            if ov is None:
                overlay_cache.clear()
                ov = overlay_cache[(W, H)] = pygame.Surface((W, H))
                ov.fill((0, 0, 0))
            ov.set_alpha(min(255, fade_alpha))
            screen.blit(ov, (0, 0))

        if flow and flow.started:
            night_ui.draw_clock(screen, flow)
            if flow.phase == "vote":
                night_ui.draw_countdown(screen, flow, scene == "village")
                if not player.ghost:
                    night_ui.draw_action_button(screen, None, flow.can_vote(), flow.has_voted(), label="Voting [E]")
            elif flow.phase == "night":
                if player.ghost:
                    night_ui.draw_hint(screen, "Kamu hantu: melayang bebas, hanya sesama hantu yang bisa melihatmu")
                else:
                    if flow.ability:
                        night_ui.draw_action_button(screen, flow.my_role, flow.can_use(), flow.used())
                    if scene != "village":
                        night_ui.draw_hint(screen, "Malam hari. Keluar lewat pintu untuk beraksi, atau bersembunyi di sini.")
            if web_bridge.net_state() == "reconnecting":
                night_ui.draw_hint(screen, "Koneksi terputus, menyambung ulang...", row=2)
            if flow.sync_age() > 3.0:
                night_ui.draw_hint(screen, "Menunggu pengatur permainan... (%d dtk)" % int(flow.sync_age()), row=1)
            night_ui.draw_banner(screen, banner[0], now - banner[1]) if banner[0] else None
        mini_rect = None
        if minimap is not None and scene == "village" and not over_ui:
            dots = []
            if network and (player.ghost or not (flow and flow.is_night)):
                for d in network.other_players.values():
                    if d.get("scene", "village") == "village" and (player.ghost or not d.get("ghost")):
                        dots.append((d["current_x"], d["current_y"]))
            mini_rect = minimap.draw(screen, view, (player.hitbox.centerx, player.hitbox.bottom), my_door_pt, dots,
                                     bool(flow and flow.is_night))
        if flow and flow.phase in chat_phases or chat.msgs:
            chat.draw(screen, (mini_rect.top - 10) if mini_rect else screen.get_height() - 12, player.ghost)
        if dup:
            night_ui.draw_hint(screen, "Akun ini aktif di tab/perangkat lain! Tutup salah satunya.", row=2)
        hud.draw(screen)
        if picker:
            picker.draw(screen)
        if over_ui:
            over_ui.draw(screen)

        pygame.display.flip()

        fps_frames += 1
        if now - fps_t0 >= FPS_LOG_EVERY:
            web_bridge.log(f"FPS ~{fps_frames / (now - fps_t0):.0f} (layar {W}x{H}, zoom {zoom}x, dunia {lw}x{lh})")
            fps_t0, fps_frames = now, 0
        # asyncio.sleep(0) = yield ke browser event loop tanpa delay
        # Ini aman & direkomendasikan pygbag untuk maksimalkan FPS
        await asyncio.sleep(0)
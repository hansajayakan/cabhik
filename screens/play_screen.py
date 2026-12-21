import pygame
import asyncio
import gc
import time
import os

from core import web_bridge
from core import play_ui
from core import sprites
from core import night_ui
from core import hud_extra
from core import gameflow as gf
from core import roles as R
from core import quests as Q
from core import xp as XP
from core import maps as MAPS
from core.audio import AUDIO
from core import quest_ui
from core.player import jump_z, JUMP_DUR
from core.touch_controls import TouchControls
from core.houses import NightShelter
from core.dev_panel import DevPanel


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
        web_bridge.js_call("cabhikGameAdClear")      # berhenti mengiklankan room yang sedang bermain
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
    screen = pygame.display.get_surface() or screen

    # Ambil data dari context
    player = ctx["player"]
    network = ctx["network"]
    maps = {"village": ctx["game_map"], "house": ctx.get("house_map")}
    flow = ctx.get("flow")                  # GameFlow: siang/voting/malam & kemenangan
    if flow and network:                    # daftar pemain online -> dipakai bila host macet & perlu diganti
        flow.peers = lambda: [u for u, d in network.other_players.items()
                              if time.time() - d.get("last_update", 0) < 12]

        def _seen(uid, _op=network.other_players):
            d = _op.get(uid)
            return (time.time() - d.get("last_update", 0)) if d else 999.0
        flow.seen = _seen                   # host masih mengirim posisi = host masih hidup (jangan direbut)
        flow.net_ok = lambda: web_bridge.net_state() == "ok"
    t_start = time.time()
    last_reconnect = 0.0                    # kapan terakhir memaksa sambung ulang channel game
    quit_seen = set(flow.quit) if flow else set()
    night_t = 0.0                           # 0 = siang ... 1 = malam penuh (dihaluskan)
    dev = DevPanel() if R.DEBUG_MODE else None   # panel developer (F7): atur waktu siang/malam saat tes
    last_z = 0.0
    picker = None                           # PickList (daftar nama) yang sedang terbuka
    chat_prompt = False                     # kotak input chat HTML (HP) sedang terbuka
    picker_kind = None                      # "use" (kemampuan malam) / "vote"
    over_ui = None                          # layar akhir (pemenang) setelah game selesai
    over_pending = False                    # game selesai, layar akhir menunggu dialog terakhir (hasil voting/subuh) ditutup
    guard_prompted = 0                      # malam ke berapa daftar Hansip sudah dibuka otomatis
    shelter = NightShelter()                # malam: batas waktu bersembunyi di rumah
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

    def toggle_quality():
        q = "low" if ctx.get("quality", "normal") == "normal" else "normal"
        ctx["quality"] = q
        web_bridge.pref_set("quality", q)
        web_bridge.reset_fit()
        return "Grafis: %s" % ("Rendah (lebih ringan)" if q == "low" else "Normal")
    hud.menu.quality_cb = toggle_quality
    play_ui.PlayHUD.badge_hidden = True                 # peran disembunyikan sejak awal (karakter tampak seperti warga)
    def toggle_sound():
        return "Suara: Mati" if AUDIO.toggle_mute() else "Suara: Nyala"
    hud.menu.sound_cb = toggle_sound
    hud.menu.sound_label = lambda: "Suara: Mati" if AUDIO.mute else "Suara: Nyala"
    hud.menu.skip_ok = lambda: bool(flow and flow.can_propose_skip())
    def skip_word():
        return "malam" if (flow and flow.cycle == 1) else "voting"       # Hari ke-1 tanpa voting: langsung malam
    hud.menu.skip_text = lambda: "Percepat %s" % skip_word().capitalize()

    def propose_skip():
        if flow and flow.propose_skip():
            hud.menu.say("Usulanmu dikirim ke semua pemain.", 2.5)
        else:
            hud.menu.say("Usul percepat %s tidak tersedia sekarang." % skip_word(), 2.5)
    hud.menu.skip_cb = propose_skip
    hud.menu.quality_label = lambda: "Grafis: %s" % ("Rendah" if ctx.get("quality") == "low" else "Normal")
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
    qui = quest_ui.QuestUI(base_dir)
    qpoints = Q.load_points(base_dir, getattr(ctx["game_map"], "quest_objects", None),
                            MAPS.get(ctx.get("map_id"))["quests"])              # titik quest milik peta room ini
    touch = ctx.get("touch")
    if touch is None:
        touch = ctx["touch"] = TouchControls(web_bridge.is_touch_device())
    touch.reset()
    shadow_cache = {}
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
            web_bridge.js_call("cabhikGameAdvertise", _json.dumps(ad), ctx.get("username", ""), my_uid or "")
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

    def veto_picker(target):
        return night_ui.PickList("Hasil voting: %s dikeluarkan. Keputusan Kades?" % flow.name(target),
                                 [("approve", "Setujui (hasil voting berlaku)"),
                                  ("reject", "Tolak (selamatkan, hak sekali pakai)")])

    def do_action():
        """Tombol aksi (E). Return PickList bila perlu memilih dari daftar."""
        if flow.phase == "vote" and flow.can_veto():
            return veto_picker(flow.veto["t"])
        if flow.phase == "vote":
            if not flow.can_vote():
                hud.menu.say("Kamu sudah memberi suara." if flow.has_voted() else "Hantu tidak bisa voting.")
                return None
            return night_ui.PickList("Pilih yang ingin kamu keluarkan", flow.vote_list() + [("", "Lewati (tidak memilih)")])
        if not flow.alive(my_uid):
            hud.menu.say("Hantu tidak bisa memakai kemampuan.")
            return None
        if flow.ability is None:
            hud.menu.say("Peranmu tidak punya kemampuan malam.")
            return None
        if not flow.can_use():
            block = flow.use_block()
            hud.menu.say(block if (block and not flow.used()) or flow.team_used() else "Kemampuanmu sudah dipakai malam ini.", 3.0)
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

    def send_chat(text):
        if text and flow and flow.phase in chat_phases and chat.can_send():
            chat.last_sent = time.time()
            chat.add(my_name, text, player.ghost)
            if network:
                network.send_event({"e": "chat", "uid": my_uid, "name": my_name,
                                    "text": text[:hud_extra.CHAT_MAX_LEN], "ghost": player.ghost})

    def draw_shadow(canvas, cx, bottom_y, z):
        """Bayangan di tanah saat melompat (mengecil makin tinggi)."""
        w = max(8, 26 - int(z))
        spr = shadow_cache.get(w)
        if spr is None:
            spr = pygame.Surface((w, max(3, w // 3)), pygame.SRCALPHA)
            pygame.draw.ellipse(spr, (0, 0, 0, 90), spr.get_rect())
            shadow_cache[w] = spr
        canvas.blit(spr, (cx - w // 2, bottom_y - spr.get_height() // 2))

    # Delta time
    last_time = time.time()
    dt_s = 1.0 / 60                         # dt dihaluskan (EMA): jitter frame tidak membuat gerak/kamera patah-patah
    gc.collect()
    gc.freeze()                             # objek awal tidak perlu discan lagi
    gc.set_threshold(50000, 20, 20)         # GC jarang -> tidak ada jeda mendadak di tengah gerakan
    canvas_cache = {}
    fps_t0, fps_frames = time.time(), 0

    running = True
    while running:
        now = time.time()
        raw_dt = min(now - last_time, 0.05)  # batasi agar tidak loncat saat tab blur
        last_time = now
        dt_s += (raw_dt - dt_s) * (0.25 if raw_dt < 0.04 else 1.0)
        dt = dt_s

        clock.tick(30 if ctx.get("quality") == "low" else 60)
        screen = web_bridge.fit_screen(screen, ctx)
        W = screen.get_width()
        H = screen.get_height()
        ctx["WIDTH"] = W
        ctx["HEIGHT"] = H

        for event in pygame.event.get():
            if event.type in (pygame.FINGERUP, pygame.FINGERMOTION):
                touch.handle_event(event, (W, H))     # jari diangkat saat transisi/dialog/menu: joystick TETAP harus dilepas
                continue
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
                send_chat(text)
                continue
            if dev:                             # panel developer (F7) didahulukan supaya selalu bisa dipakai
                r = dev.handle_event(event, (W, H), flow)
                if isinstance(r, str):
                    hud.menu.say(r, 2.5)
                if r:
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
                        if picker_kind == "skip":
                            flow.answer_skip(r[1] == "yes")
                            hud.menu.say("Jawabanmu terkirim.", 2.0)
                        elif picker_kind == "veto":
                            if flow.veto_choice(r[1] == "reject"):
                                hud.menu.say("Kamu menolak hasil voting." if r[1] == "reject" else "Kamu menyetujui hasil voting.", 3.0)
                        elif picker_kind == "vote":
                            ok, why = flow.vote(r[1])
                            hud.menu.say(("Kamu memilih %s." % flow.name(r[1]) if r[1] else "Kamu melewati voting.")
                                         if ok else why, 2.5)
                        else:
                            ok, why = flow.use(r[1])
                            hud.menu.say("Dipilih: %s." % flow.name(r[1]) if ok else why, 2.5)
                    picker = None
                continue
            if R.DEBUG_MODE and flow and event.type == pygame.KEYDOWN and event.key in (pygame.K_F9, pygame.K_F10):
                msg = flow.debug_skip() if event.key == pygame.K_F9 else flow.debug_restart_night()
                if msg:
                    hud.menu.say(msg, 2.5)
                continue
            if event.type == pygame.KEYDOWN and event.key == pygame.K_F8:
                touch.enabled = not touch.enabled            # uji kontrol sentuh di PC
                touch.reset()
                continue
            if qui.modal:                                     # popup quest / info api terbuka
                if (event.type == pygame.KEYDOWN and event.key in (pygame.K_i, pygame.K_q, pygame.K_ESCAPE)) or (
                        event.type in (pygame.MOUSEBUTTONDOWN, pygame.FINGERDOWN)):
                    qui.close_all()
                continue
            if not hud.blocking and fade is None and (touch.enabled or event.type == pygame.FINGERDOWN):
                if touch.handle_event(event, (W, H)):
                    continue
            if (event.type == pygame.KEYDOWN and not hud.blocking and fade is None):
                if event.key == pygame.K_SPACE:
                    player.try_jump()
                    continue
                if event.key == pygame.K_q and flow and flow.quest_ui_on():
                    qui.toggle_bar()
                    continue
                if event.key == pygame.K_i and qui.near_bonfire and flow and flow.quest_ui_on():
                    qui.info_open = True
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
                picker_kind = ("veto" if flow.can_veto() else "vote") if flow.phase == "vote" else "use"
                continue
            if hud.handle_event(event, (W, H)) == "exit":
                await _leave_game(ctx, network, player)
                return

        # --- tombol sentuh (sekali tekan)
        if hud.blocking or fade is not None or picker or over_ui or chat.open or qui.modal:
            touch.edge.clear()
        else:
            if touch.pressed("jump"):
                player.try_jump()
            if touch.pressed("quest"):
                qui.toggle_bar()
            if touch.pressed("info") and qui.near_bonfire and flow and flow.quest_ui_on():
                qui.info_open = True
            if touch.pressed("chat") and flow and flow.phase in chat_phases and not chat_prompt:
                chat_prompt = web_bridge.prompt_start("Pesan chat", "", 80)
            if touch.pressed("act") and flow and flow.phase in ("vote", "night") and (flow.ability or flow.phase == "vote"):
                picker = do_action()
                picker_kind = ("veto" if flow.can_veto() else "vote") if flow.phase == "vote" else "use"

        if chat_prompt:
            r = web_bridge.prompt_poll()
            if r:
                chat_prompt = False
                if r[0] == "ok":
                    send_chat(r[1].strip())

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
                snd = {"night": "night", "dawn": "dawn", "vote": "vote", "quest_fx": "reward", "sabotage": "sabotage",
                       "veto_ask": "popup", "skip_ask": "popup", "vote_result": "vote"}.get(kind)
                if kind == "dead" and my_uid in eff[1]:
                    snd = "death"
                elif kind == "use_result":
                    snd = "kill" if (eff[1].get("role") == "cindaku" and eff[1].get("ok")) else "ability"
                elif kind == "over" and flow.win:
                    snd = "win" if flow.win["side"] == XP.team_of(flow.my_role) else "lose"
                if snd:
                    AUDIO.play(snd)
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
                    if eff[1] == 1:
                        hud.menu.say("Hari pertama: belum ada voting. Kenali para warga sebelum malam tiba.", 5.0)
                    if effective_scene() != "village" and not player.ghost:
                        force_to = "village"                 # siang: semua keluar rumah (jangan sampai ada yang terjebak)
                elif kind == "vote":
                    banner = ("Voting hari ke-%d" % eff[1], now)
                    if picker_kind == "skip":
                        picker = None
                    if flow.can_vote() and not player.ghost and over_ui is None:
                        picker, picker_kind = do_action(), "vote"          # popup voting langsung terbuka
                    hud.menu.say("Pilih yang dikeluarkan. Ditutup? Tekan E untuk membuka lagi.", 4.0)
                elif kind == "skip_ask":
                    if eff[1] == my_uid:
                        pass
                    elif flow.can_answer_skip() and not player.ghost and picker is None:
                        picker, picker_kind = night_ui.PickList("%s mengusulkan mempercepat %s. Setuju?" % (flow.name(eff[1]), skip_word()),
                                                                [("yes", "Setuju"), ("no", "Tidak")]), "skip"
                    else:
                        hud.menu.say("%s mengusulkan mempercepat %s." % (flow.name(eff[1]), skip_word()), 4.0)
                elif kind == "skip_result":
                    if picker_kind == "skip":
                        picker = None
                    if eff[1]:
                        hud.menu.say("Disetujui! Langsung masuk %s." % ("malam" if flow.phase == "night" else "voting"), 3.5)
                    else:
                        hud.menu.say("Usul percepat %s ditolak." % skip_word(), 3.5)
                elif kind == "vote_result":
                    res = eff[1]
                    picker = None if picker_kind in ("vote", "veto") else picker
                    if res.get("target"):
                        hud.say(night_ui.vote_lines(flow.name(res["target"]), res["tally"].get(res["target"], 0), res.get("why")))
                    else:
                        hud.say(night_ui.vote_lines(None, 0, res.get("why"), 0, flow.name(res["vt"]) if res.get("vt") else None))
                elif kind == "over":
                    chat.clear()
                    ctx["game_ad"] = None
                    web_bridge.js_call("cabhikGameAdClear")      # game selesai: room hilang dari daftar, tidak bisa dimasuki lagi
                    picker = None
                    over_pending = True                          # layar akhir tampil setelah dialog terakhir dibaca
                elif kind == "rejected":
                    hud.menu.say(eff[1], 3.5)
                    picker = None if picker_kind in ("use", "vote") else picker
                elif kind == "team_used":
                    hud.menu.say("%s sudah menerkam malam ini. Jatah terkaman Cindaku malam ini habis." % flow.name(eff[1]), 4.5)
                    picker = None if picker_kind == "use" else picker
                elif kind == "veto_ask":
                    picker, picker_kind = veto_picker(eff[1]), "veto"
                elif kind == "veto_wait":
                    hud.menu.say("Hasil voting: %s. Kepala Desa sedang memutuskan..." % flow.name(eff[1]), 4.0)
                elif kind == "host_changed":
                    hud.menu.say("Pengatur permainan berpindah ke %s." % flow.name(eff[1]), 3.0)
                elif kind == "night":
                    chat.clear()
                    banner = ("Malam ke-%d" % eff[1], now)
                    picker = None if picker_kind in ("vote", "veto") else picker
                    if player.ghost:
                        hud.menu.say("Malam tiba. Saksikan para warga dari balik bayangan.", 3.5)
                    else:
                        hud.say(night_ui.night_intro(flow.my_role, first=eff[1] == 1))
                        if effective_scene() == "village" and my_house and maps["house"] is not None:
                            force_to = "house"
                elif kind == "dawn":
                    dn = [flow.name(u) for u in eff[1]["dead"]]
                    hud.say(night_ui.dawn_lines(dn))
                    picker = None
                    if effective_scene() != "village" and not player.ghost:
                        force_to = "village"
                elif kind == "quest_fx":
                    info = next((v for v in Q.SIDE.values() if v["fx"] == eff[1]), None)
                    if info:
                        hud.menu.say("Quest sampingan selesai! %s sampai subuh." % info["reward"], 4.0)
                elif kind == "sabotage":
                    hud.menu.say("Api unggun diganggu! Satu setoran hilang, setor ulang.", 4.0)
                elif kind == "fire":
                    if eff[1] >= 100:
                        hud.menu.say("Api unggun menyala! Pandangan warga meluas.", 4.0)
                    elif eff[1] > 0:
                        hud.menu.say("Api unggun %d%%. Pandangan warga bertambah luas." % eff[1], 3.0)
                elif kind == "use_result":
                    res = eff[1]
                    if res.get("role") == "seer":
                        rname = R.ROLES.get(res.get("trole"), {}).get("name", "?")
                        hud.say(night_ui.seer_lines(flow.name(res["target"]), rname))
                    else:
                        hud.menu.say(night_ui.result_text(res, flow.name(res["target"])), 3.5)
            player.set_ghost(not flow.alive(my_uid))
            if over_pending and not hud.dialog.active and over_ui is None:
                over_pending = False
                hud.menu.open = False
                over_ui = night_ui.GameOver(flow, {k: v["name"] for k, v in R.ROLES.items()})
                if my_uid not in flow.quit and flow.win:           # XP akun: hanya bila game selesai dan aku tidak keluar
                    won = flow.win["side"] == XP.team_of(flow.my_role)
                    over_ui.xp = XP.reward(flow.my_role, won, flow.stats.get(str(my_uid)))
                    if web_bridge.IS_WEB and flow.gid:
                        over_ui.xp_state = "wait"
                        web_bridge.award_xp(flow.gid, over_ui.xp[1], won, over_ui.xp[2])
                    else:
                        over_ui.xp_state = "local"
            # Hansip wajib memilih di awal malam: daftar dibuka otomatis, ditutup bila waktunya habis
            if flow.my_role == "bodyguard" and flow.phase == "night":
                if (flow.can_use() and guard_prompted < flow.cycle and picker is None and not hud.blocking
                        and fade is None and over_ui is None):
                    guard_prompted = flow.cycle
                    picker, picker_kind = do_action(), "use"
                elif picker is not None and picker_kind == "use" and flow.protect_left() <= 0 and not flow.used():
                    picker = None
                    hud.menu.say("Waktu memilih perlindungan habis.", 3.0)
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
            # rumah hanya aman sebentar tiap malam: jatah habis -> keluar, pintu terkunci sampai pagi
            if shelter.update(flow.phase == "night" and not player.ghost, flow.cycle, scene.startswith("house"),
                              flow.strike_wait() <= 0, dt):
                force_to = "village"
                hud.menu.say("Kamu tidak bisa terus bersembunyi! Pintu rumahmu terkunci sampai pagi.", 4.5)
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
        blocked = bool(hud.blocking or fade or picker or over_ui or chat.open or qui.modal)   # duplikat akun hanya peringatan, tidak mengunci gerak
        keys = play_ui.NoKeys() if blocked else pygame.key.get_pressed()
        fxs = flow.quests.fx.get(str(my_uid), ()) if (flow and flow.phase == "night") else ()
        player.speed_mult = Q.SPEED_MULT if "speed" in fxs else 1.0
        player.high_jump = "jump" in fxs
        axis = touch.axis((W, H)) if (touch.enabled and not blocked) else None
        minimap_touch = touch.enabled
        if minimap is not None:
            minimap.touch = minimap_touch
        obstacles = cur.obstacles
        # hanya rintangan di sekitar pemain yang dicek (peta besar punya ratusan kotak)
        near = ([] if player.ghost else
                [obstacles[i] for i in player.hitbox.inflate(96, 96).collidelistall(obstacles)] if obstacles else [])
        look = player.role if not play_ui.PlayHUD.badge_hidden else "villager"       # peran tersembunyi = tampak warga biasa
        want = sprites.get(look, player.skins.get(look))          # skin milikku untuk tampilan itu
        if player.sheet is not want:
            player.sheet = want
        player.no_jump = getattr(cur, "no_jump", ())          # air/pohon tidak bisa dilompati, hanya pagar
        player.move(keys, near, cur.width, cur.height, dt, axis=axis)

        qp = Q.active_points(qpoints, flow.quests.seed) if (flow and flow.quests.active) else qpoints   # titik aktif malam ini
        if player.z > 0 and last_z <= 0:
            AUDIO.play("jump", 0.7)
        last_z = player.z
        AUDIO.music("night" if (flow and flow.phase == "night") else "day")

        # --- Quest malam: titik terdekat & tombol kerja (F atau tombol sentuh, ditahan)
        work_down = (not blocked) and (keys[pygame.K_f] or touch.held("work"))
        for msg in qui.update(flow, my_uid, qp, (player.hitbox.centerx, player.hitbox.bottom), dt, work_down,
                              scene == "village" and not player.ghost and fade is None):
            hud.menu.say(msg, 2.2)
        while qui.sfx:
            AUDIO.play(qui.sfx.pop(0))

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
                    if ok and flow and flow.phase == "night" and shelter.locked():
                        ok, why = False, "Pintu rumahmu terkunci sampai pagi."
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
        q_on = bool(flow and flow.phase == "night" and flow.quests.active and scene == "village")
        if player.role != "cindaku" and q_on:
            vision_r += flow.quests.vision_bonus(vision_r)                     # api unggun menyala: pandangan warga meluas
            if "lantern" in fxs:
                vision_r = int(vision_r * Q.LANTERN_MULT)
        q_pct = flow.fire_pct if flow else 0                              # malam: hasil setoran; siang: sisa terbawa
        bonfire_pos = (qpoints.get("bonfire") or [getattr(ctx["game_map"], "bonfire_spot", None)])[0]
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
                    dist_o = ((curr_x - my_fx) ** 2 + (curr_y - my_fy) ** 2) ** 0.5
                    if dist_o > vision_r + 12:
                        continue
                    if (player.role == "cindaku" and dist_o > Q.CAM_RANGE and flow.quests.has_fx(p_id, "cam")):
                        continue                  # hadiah quest "sulit terlihat Cindaku"

                status = p_data.get("status", "idle")

                if status == 'left':
                    p_data["facing"] = "left"
                elif status == 'right':
                    p_data["facing"] = "right"
                facing = p_data.get("facing", "right")

                p_data.setdefault("frame_index", 0.0)

                look = sprites.look_for("ghost" if player.ghost else player.role, p_data.get("role", "villager"))
                sset = sprites.get(look, (p_data.get("skins") or {}).get(look))     # skin pemain itu untuk tampilan ini
                if status != "idle":
                    p_data["frame_index"] = (p_data["frame_index"] + sprites.ANIM_FPS * dt) % len(sset.right)
                    draw_img = sset.frame(facing, p_data["frame_index"])
                else:
                    p_data["frame_index"] = 0.0
                    draw_img = sset.idle_frame(facing)

                if other_ghost:
                    draw_img = ghostify(draw_img)
                # nama selalu tampil di atas kepala, juga saat malam (hanya pemain di dalam jangkauan pandang
                # yang sampai ke sini, jadi nama tidak membocorkan posisi orang di kegelapan)
                tag = name_tag(str(p_data.get("username") or "Player"), NAME_OTHER)

                # (x, y) yang diterima = titik KAKI pemain itu
                jt = current_time - p_data.get("jump_t0", -9.0)
                oz = jump_z(jt) if 0 <= jt < JUMP_DUR else 0.0

                def draw_other(img=draw_img, x=curr_x, y=curr_y, ax=sset.anchor[facing], h=sset.h, z=oz):
                    if z > 0:
                        draw_shadow(canvas, round(x) + cam_x, round(y) + cam_y, z)
                    canvas.blit(img, (round(x) - ax + cam_x, round(y) - h + cam_y - int(z)))
                if tag is not None:
                    tags.append((tag, round(curr_x) + cam_x, round(curr_y) - sset.h + cam_y - int(oz)))

                entities.append((curr_y, draw_other))

        def draw_me():
            img = ghostify(player.image) if player.ghost else player.image
            if player.z > 0:
                draw_shadow(canvas, player.hitbox.centerx + cam_x, player.hitbox.bottom + cam_y, player.z)
            canvas.blit(img, (player.rect.x + cam_x, player.rect.y + cam_y - int(player.z)))
        entities.append((player.hitbox.bottom, draw_me))
        if bonfire_pos and scene == "village":
            entities.append((bonfire_pos[1], lambda: qui.draw_bonfire(canvas, (cam_x, cam_y), bonfire_pos, q_pct,
                                                                      bool(q_on and flow.quests.lit()), now)))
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

        # --- Ikon titik quest yang relevan untukku (malam, di desa)
        if q_on and flow.has_quests() and not player.ghost:
            qui.draw_markers(canvas, (cam_x, cam_y), qp, flow.quests.my_tasks(my_uid), now)

        # --- Suasana malam: peta dikalikan warna biru gelap (halus naik/turun)
        vis_tint = None
        if flow:
            left = flow.dusk_left()
            if flow.is_night:
                goal = 1.0
            elif left is not None and left <= gf.COUNTDOWN_FROM:
                goal = 0.35 * (1.0 - left / gf.COUNTDOWN_FROM)      # senja menjelang malam
            else:
                goal = 0.0
            night_t += (goal - night_t) * min(1.0, 2.5 * dt)
            if dark_view and night_t > 0.01:
                vis_tint = night_ui.night_tint(night_t, False)       # digabung ke pass kegelapan (hemat 1 pass layar penuh)
            else:
                night_ui.apply_tint(canvas, night_t, scene != "village")

        # --- Penglihatan malam: gelap kecuali lingkaran kecil di sekitar pemain (Cindaku lebih luas)
        if dark_view:
            night_ui.draw_vision(canvas, player.hitbox.centerx + cam_x, player.rect.centery + cam_y, vision_r, vis_tint)

        # --- Api unggun menyala tetap terlihat dari jauh (di atas kegelapan) + bar persen melayang
        if bonfire_pos and scene == "village" and (q_on or q_pct > 0):
            if dark_view and q_pct > 0:
                qui.draw_glow(canvas, (cam_x, cam_y), bonfire_pos, q_pct)
                qui.draw_bonfire(canvas, (cam_x, cam_y), bonfire_pos, q_pct, flow.quests.lit(), now)
            qui.draw_world_bar(canvas, (cam_x, cam_y), bonfire_pos, q_pct, lambda t: name_font.render(t, True, (255, 230, 170)))

        # --- Nama di atas kepala (nama sendiri hijau, lainnya putih), selalu terbaca
        tags.append((name_tag(my_name, NAME_ME), player.hitbox.centerx + cam_x, player.rect.top + cam_y - int(player.z)))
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
            if flow.dusk_left() is not None:
                night_ui.draw_countdown(screen, flow, scene == "village")
            if flow.phase == "vote":
                if not player.ghost:
                    night_ui.draw_action_button(screen, None, flow.can_vote(), flow.has_voted(), label="Voting [E]")
            elif flow.phase == "night":
                if player.ghost:
                    night_ui.draw_hint(screen, "Kamu hantu: melayang bebas, hanya sesama hantu yang bisa melihatmu")
                else:
                    if flow.ability:
                        lbl = None
                        if not flow.used():
                            act = night_ui.ACTION_LABEL.get(flow.my_role, "Aksi")
                            if flow.my_role == "bodyguard":
                                pl = flow.protect_left()
                                lbl = ("%s [E] %d" % (act, int(pl + 0.99))) if pl > 0 else "Waktu habis"
                            elif flow.strike_wait() > 0:
                                lbl = "%s (%d)" % (act, int(flow.strike_wait() + 0.99))
                        night_ui.draw_action_button(screen, flow.my_role, flow.can_use(), flow.used(), label=lbl)
                    if scene != "village":
                        if flow.strike_wait() > 0:
                            night_ui.draw_hint(screen, "Malam hari. Rumah aman untuk sementara. Keluar lewat pintu untuk beraksi.")
                        else:
                            night_ui.draw_hint(screen, "Bersembunyi di rumah: sisa %d dtk, lalu kamu harus keluar."
                                               % int(shelter.left() + 0.99))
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
            marks = []
            if q_on and "map" in fxs and not player.ghost:
                for t in flow.quests.my_tasks(my_uid):
                    skip = set(t.get("skip") or ())
                    col = quest_ui.ICON_COLORS.get(t["pt_kind"], (255, 255, 255))
                    marks += [(px, py, col) for i, (px, py) in enumerate(qp.get(t["pt_kind"], ()))
                              if "%s:%d" % (t["pt_kind"], i) not in skip]
            mini_rect = minimap.draw(screen, view, (player.hitbox.centerx, player.hitbox.bottom), my_door_pt, dots,
                                     bool(flow and flow.is_night), marks)
        if flow and flow.phase in chat_phases or chat.msgs:
            _u = play_ui._metrics(W, H)[0]
            chat.draw(screen, (screen.get_height() - int(170 * _u)) if touch.enabled else
                      ((mini_rect.top - 10) if mini_rect else screen.get_height() - 12), player.ghost)
        if dup:
            night_ui.draw_hint(screen, "Akun ini aktif di tab/perangkat lain! Tutup salah satunya.", row=2)
        if dev:
            dev.draw_hint(screen)

        # --- HUD quest & kontrol sentuh
        if flow and not over_ui:
            if flow.quest_ui_on() and not player.ghost:
                qui.draw_bar(screen, flow, my_uid, touch.enabled)
                if scene != "village":
                    qui.draw_reminder(screen, flow, my_uid)
                else:
                    qui.draw_prompt(screen, touch.enabled)
                    qui.draw_near_hint(screen, touch.enabled)
            qui.draw_info(screen, flow)
        if touch.enabled and not hud.blocking and not over_ui and not picker:
            vis = touch.visible
            vis["act"] = bool(flow and not player.ghost and (flow.phase == "vote" or (flow.phase == "night" and flow.ability)))
            vis["work"] = qui.target is not None and not qui.target["task"]["blocked"]
            vis["info"] = bool(qui.near_bonfire and flow and flow.quest_ui_on())
            vis["quest"] = bool(flow and flow.quest_ui_on())
            vis["chat"] = bool(flow and flow.phase in chat_phases)
            touch.draw(screen)
        hud.draw(screen)
        if picker:
            picker.draw(screen)
        if dev:
            dev.draw(screen, flow)
        if over_ui and over_ui.xp_state == "wait":
            res = web_bridge.xp_result()
            if res and res.get("status") == "ok":
                over_ui.xp_state = "ok"
                over_ui.level = XP.level_info(res["xp"])
                ctx["stats"], ctx["stats_loaded"] = {"xp": res["xp"], "level": res["level"], "coins": res.get("coins", 0)}, True
            elif res and res.get("status") == "err":
                over_ui.xp_state = "err"
                ctx["stats_loaded"] = False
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
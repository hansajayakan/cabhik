"""
Menu utama CABHIK.

Alur: Menu utama (Play / Shop / Social / Settings)
        └─ Play  -> dialog "Room List"
                      ├─ klik sebuah room -> dialog Lobby (daftar pemain)
                      ├─ Create Room      -> dialog "Create Room" -> Lobby (sebagai host)
                      └─ Exit             -> kembali ke menu utama

Semua dialog digambar DI ATAS menu utama (bukan layar baru), mirip menu
multiplayer Minecraft. Layout dihitung dari ukuran layar, jadi ikut menyesuaikan
saat jendela browser di-resize.
"""
BUILD_VERSION = "2026-12-21-c"
import asyncio
import os
import re
import random
import time

import pygame

from core import web_bridge
from core import menu_ui as ui
from core import roles as R
from core import xp as XP
from core.audio import AUDIO
from core.friends import Friends
from core import shop as SH
from core import sprites
from core.play_ui import wrap_text as play_wrap
from core.lobby import LobbyManager, make_code
from core.network import NetworkManager
from core.player import Player
from core.houses import HouseRegistry
from core.gameflow import GameFlow
from core import maps

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SUPABASE_URL = "https://ckfhopanlonbqppseoqt.supabase.co"
SUPABASE_KEY = "sb_publishable_Xg6yvPiOqr7GRbtYLApeUQ_Z9U9RkhW"

MAX_PLAYERS_LIMIT = 10
# Minimal pemain & aturan role ada di core/roles.py (lihat TEST_MODE di sana).


class MenuScreen:
    def __init__(self, ctx, lobby):
        self.ctx = ctx
        self.lobby = lobby
        self.username = ctx.get("username", "")
        self.user_id = ctx.get("user_id") or f"user_{self.username}"

        self.bg = ui.MenuBackground()
        self.dialog = None            # None | "rooms" | "create" | "lobby"
        self.buttons = {}             # nama -> (Rect, enabled), diisi saat draw
        self.mouse = (0, 0)

        self.rooms = []
        self.room_scroll = 0
        self.lobby_scroll = 0
        self._touch_down, self._touch_drag = None, False
        self.room_rows = []           # [(Rect, room)]
        self.list_rect = pygame.Rect(0, 0, 0, 0)

        self.create_name = ui.TextField("", max_len=20)
        self.create_max = 6
        self.create_map = maps.valid_id(web_bridge.pref_get("map", maps.DEFAULT_ID))    # peta pilihan host
        self._map_img = {}            # (id, sisi) -> Surface pratinjau peta

        self.role_cfg = R.default_config()   # konfigurasi role (diatur host)

        self.room = None              # room yang sedang dimasuki
        self.connected = False
        self.members = []
        self.my_ready = False
        self._ready_lock = 0.0

        self.pending_start = None     # (roles, code) -> dibaca run_menu
        self.start_names = {}         # {user_id: username} semua pemain, dikirim host saat Start
        self.rejoin = False           # True = masuk kembali ke game yang sudah berjalan
        self.toast = ("", ui.WHITE, 0.0)
        self.stats = ctx.get("stats") or {"xp": 0, "level": 1}      # level/XP akun (dimuat dari server)
        self._stats_wait = False
        self._rename_wait = False
        self._prompt_wait = False
        self._prompt_for = None       # "rename" | "search": kotak input HTML sedang dipakai untuk apa

        self.fr = Friends()           # menu Social: teman & permintaan pertemanan
        self.social_tab = "friends"   # "friends" | "requests" | "search"
        self.social_scroll = 0
        self.social_list_rect = pygame.Rect(0, 0, 0, 0)

        self.shop = SH.Shop(ctx)      # menu Shop: skin karakter
        self.shop_scroll = 0
        self.shop_list_rect = pygame.Rect(0, 0, 0, 0)
        self._preview_cache = {}
        if not self.shop.loaded:
            self.shop.load()          # skin yang dipakai harus sudah diketahui sebelum game dimulai
        if not ctx.get("stats_loaded"):
            self._load_stats()
        self.m = (1.0, 2, 1, 3)       # (u, k, ks, px)

    # ------------------------------------------------------------ util
    def _metrics(self, W, H):
        u = max(0.75, min(2.0, min(W / 800.0, H / 600.0)))
        k = max(1, round(u * 2))
        ks = max(1, k - 1)
        px = max(2, k + 1)
        self.m = (u, k, ks, px)
        return self.m

    def _say(self, text, color=ui.WHITE, seconds=2.2):
        self.toast = (text, color, time.time() + seconds)

    def _reg(self, name, rect, enabled=True):
        self.buttons[name] = (pygame.Rect(rect), enabled)

    def _hover(self, name):
        item = self.buttons.get(name)
        return bool(item and item[0].collidepoint(self.mouse))

    # ------------------------------------------------------------ akun: level & ganti nama
    def _load_stats(self):
        if web_bridge.IS_WEB:
            self._stats_wait = True
            web_bridge.load_stats(self.user_id)

    def _rename(self):
        web_bridge.log("[CABHIK] klik ganti nama; web=%s menunggu=%s" % (web_bridge.IS_WEB, self._prompt_wait))
        if self._rename_wait:
            return
        if not web_bridge.IS_WEB:
            self._say("Ganti nama hanya tersedia di versi web.", ui.YELLOW)
            return
        if self._prompt_wait:
            return
        self._prompt_wait = web_bridge.prompt_start("Nama baru (3-16 karakter: huruf, angka, _)", self.username, 16)
        self._prompt_for = "rename"

    def _finish_rename(self, new):
        new = new.strip()
        web_bridge.log("[CABHIK] nama baru dari input: %r" % new)
        if new == self.username:
            return
        if not re.fullmatch(r"[A-Za-z0-9_]{3,16}", new):
            self._say("Nama harus 3-16 karakter: huruf, angka, atau _", ui.RED, 3.5)
            return
        self._rename_wait = True
        self._say("Mengganti nama...", ui.WHITE, 6.0)
        web_bridge.rename_user(self.user_id, new)

    def _poll_account(self):
        if self._prompt_wait:
            r = web_bridge.prompt_poll()
            if r:
                self._prompt_wait = False
                purpose, self._prompt_for = self._prompt_for, None
                if r[0] == "ok" and purpose == "rename":
                    self._finish_rename(r[1])
                elif r[0] == "ok" and purpose == "search":
                    self._do_search(r[1])
        if self._stats_wait:
            st = web_bridge.stats_result()
            if st is not None:
                self._stats_wait = False
                if not st.get("err"):
                    self.stats = st
                    self.ctx["stats"], self.ctx["stats_loaded"] = st, True
        if self._rename_wait:
            res = web_bridge.rename_result()
            if res and res.get("status") == "ok":
                self._rename_wait = False
                self.username = res["name"]
                self.ctx["username"] = res["name"]
                try:                                   # presence lobi memakai nama baru
                    self.lobby.unwatch()
                    self.lobby.username = res["name"]
                    self.lobby.watch()
                except Exception:
                    pass
                self._say("Nama diganti menjadi %s" % res["name"], ui.GREEN, 3.0)
            elif res and res.get("status") == "err":
                self._rename_wait = False
                self._say(res.get("msg", "Gagal mengganti nama"), ui.RED, 4.0)

    # ------------------------------------------------------------ social: teman
    def _open_social(self):
        self.dialog = "social"
        self.social_tab = "requests" if self.fr.incoming else "friends"
        self.social_scroll = 0
        self.fr.refresh()

    def _ask_search(self):
        if not self.fr.enabled:
            self._say("Social hanya tersedia di versi web.", ui.YELLOW)
            return
        if self._prompt_wait:
            return
        self._prompt_wait = web_bridge.prompt_start("Cari nama pemain (minimal 2 karakter)", self.fr.query, 16)
        self._prompt_for = "search"

    def _do_search(self, text):
        err = self.fr.search(text)
        if err:
            self._say(err, ui.RED, 3.0)
        self.social_tab = "search"
        self.social_scroll = 0

    def _friend_action(self, op, other_id):
        names = {e["id"]: e.get("username", "") for e in self.fr.entries}
        names.update({r["id"]: r.get("username", "") for r in (self.fr.results or [])})
        self.fr.act(op, other_id, names.get(other_id, ""))

    # ------------------------------------------------------------ shop: skin
    def _coins(self):
        try:
            return int(self.stats.get("coins", 0))
        except (TypeError, ValueError):
            return 0

    def _open_shop(self):
        self.dialog = "shop"
        self.shop_scroll = 0
        self.shop.confirm = (None, 0.0)
        self.shop.load()

    def _shop_buy(self, skin_id):
        known = "coins" in self.stats                     # saldo belum dimuat -> biar server yang memutuskan
        msg = self.shop.buy(skin_id, self._coins() if known else None)
        if msg:
            self._say(msg[0], ui.RED if msg[1] == "err" else ui.GREEN, 3.0)
        elif self.shop.confirming(skin_id):
            self._say("Tekan Yakin? untuk membeli seharga %s koin" % format(self.shop.price(skin_id), ","),
                      ui.YELLOW, SH.CONFIRM_SECONDS)

    # ------------------------------------------------------------ aksi
    def _back(self):
        if self.dialog == "create":
            self.dialog = "rooms"
        elif self.dialog in ("rooms", "settings", "social", "shop"):
            self.dialog = None
        elif self.dialog == "roles":
            self.dialog = "lobby"
        elif self.dialog == "lobby":
            self._leave_room()

    def _leave_room(self):
        self.lobby.leave()
        self.role_cfg = R.default_config()
        self.lobby_scroll = 0
        self.room = None
        self.connected = False
        self.members = []
        self.my_ready = False
        self.dialog = "rooms"

    def _do_create(self):
        name = self.create_name.text.strip()
        if not name:
            self._say("Nama room tidak boleh kosong!", ui.RED)
            return
        code = make_code(r.get("code") for r in self.rooms)
        room = {"code": code, "name": name, "host": self.username,
                "host_id": self.user_id, "max": self.create_max, "map": self.create_map}
        web_bridge.pref_set("map", self.create_map)
        maps.preload(self.ctx, self.create_map, BASE_DIR)      # mulai memuat peta sejak di lobby
        self.lobby.create_room(room)
        self.role_cfg = R.default_config()
        self.lobby.set_config(self.role_cfg)     # umumkan konfigurasi role awal
        self.room = dict(room)
        self.connected = False
        self.my_ready = False
        self.members = []
        self.dialog = "lobby"

    def _rejoin(self, room):
        """Masuk kembali ke game yang sedang berlangsung (khusus peserta room itu)."""
        roles = room.get("roles") or {}
        if self.user_id not in roles:
            self._say("Game ini sedang berlangsung dan kamu bukan pesertanya.", ui.YELLOW, 3.0)
            return
        if self.user_id in (room.get("left") or []):
            self._say("Kamu sudah keluar dari game ini, jadi tidak bisa masuk lagi.", ui.YELLOW, 3.5)
            return
        if room.get("over"):
            self._say("Game ini sudah selesai.", ui.YELLOW, 3.0)
            return
        self.room = dict(room)
        maps.preload(self.ctx, room.get("map"), BASE_DIR)
        self.start_names = room.get("names") or {}
        self.rejoin = True
        self.pending_start = (roles, room["code"])

    def _join(self, room):
        if room.get("started"):
            self._rejoin(room)
            return
        if room.get("count", 0) >= room.get("max", MAX_PLAYERS_LIMIT):
            self._say("Room sudah penuh!", ui.RED)
            return
        self.lobby.join_room(room)
        maps.preload(self.ctx, room.get("map"), BASE_DIR)      # peta room ini dimuat selagi menunggu Start
        self.room = dict(room)
        self.connected = False
        self.my_ready = False
        self.members = []
        self.dialog = "lobby"

    @staticmethod
    def _min_create():
        return max(2, R.min_players())

    def _others_ready(self):
        others = [m for m in self.members if not m.get("host")]
        return all(m.get("ready") for m in others)

    def _start_error(self):
        """Alasan Start belum boleh ditekan, atau None kalau siap."""
        if not self.connected:
            return "Belum terhubung ke room."
        _counts, err = R.resolve(self.role_cfg, len(self.members))
        if err:
            return err
        if not self._others_ready():
            return "Tunggu semua pemain Ready dulu."
        return None

    def _can_start(self):
        return self._start_error() is None

    def _start(self):
        if not self.dialog_is_host():
            return
        err = self._start_error()
        if err:
            self._say(err, ui.YELLOW, 3.0)
            return
        roles = R.assign(self.role_cfg, [m["id"] for m in self.members])
        self.start_names = {m["id"]: m.get("username", "") for m in self.members if m.get("id")}
        self.lobby.start_game(roles, self.start_names)
        self.pending_start = (roles, self.room["code"])

    # ---- konfigurasi role (host)
    def _set_role(self, rid, delta):
        if not self.dialog_is_host():
            return
        n = len(self.members)
        cfg = R.to_manual(self.role_cfg, n)
        if rid == "cindaku":
            cfg[rid] = max(1, min(cfg[rid] + delta, R.max_cindaku(n)))
        else:
            cfg[rid] = max(0, min(cfg[rid] + delta, 1))
        counts, _ = R.resolve(cfg, n)
        if counts["villager"] < 1 and delta > 0:
            return                              # Warga minimal 1
        self.role_cfg = cfg
        self.lobby.set_config(cfg)

    def _reset_roles(self):
        if not self.dialog_is_host():
            return
        self.role_cfg = R.default_config()
        self.lobby.set_config(self.role_cfg)

    def _shown_cfg(self):
        """Konfigurasi yang ditampilkan di header lobby (host: milik sendiri,
        anggota: yang diumumkan host lewat presence)."""
        if self.dialog_is_host():
            return self.role_cfg
        for m in self.members:
            if m.get("host") and m.get("cfg"):
                return m["cfg"]
        return None

    HOST_ONLY = ("lobby_roles", "roles_done", "roles_reset", "lobby_start")

    def _action(self, name):
        if name not in ("set_mute", "sfx_minus", "sfx_plus"):
            AUDIO.play("click")     # tombol suara: bunyi klik SETELAH pengaturan diterapkan (lihat di bawah)
        # Pengaturan room & Start HANYA untuk host (pemain biasa tidak boleh walau tombolnya entah bagaimana terklik)
        if (name in self.HOST_ONLY or name.startswith(("role_minus:", "role_plus:"))) and not self.dialog_is_host():
            return
        if name == "play":
            self.dialog = "rooms"
            self.room_scroll = 0
            self.lobby.refresh()          # sambung ulang supaya daftar room selalu segar
        elif name == "settings":
            self.dialog = "settings"
        elif name == "rename":
            self._rename()
        elif name == "set_quality":
            q = "low" if self.ctx.get("quality", "normal") == "normal" else "normal"
            self.ctx["quality"] = q
            web_bridge.pref_set("quality", q)
            web_bridge.reset_fit()
            self._say("Grafis: %s" % ("Rendah (lebih ringan)" if q == "low" else "Normal"), ui.WHITE)
        elif name == "mus_minus":
            AUDIO.set_music(AUDIO.vol_music - 1)
        elif name == "mus_plus":
            AUDIO.set_music(AUDIO.vol_music + 1)
        elif name == "sfx_minus":
            AUDIO.set_sfx(AUDIO.vol_sfx - 1)
            AUDIO.play("click")
        elif name == "sfx_plus":
            AUDIO.set_sfx(AUDIO.vol_sfx + 1)
            AUDIO.play("click")
        elif name == "set_mute":
            AUDIO.toggle_mute()
            AUDIO.play("click")     # hanya terdengar bila suara baru dinyalakan
        elif name == "set_close":
            self.dialog = None
        elif name == "shop":
            self._open_shop()
        elif name == "shop_close":
            self.dialog = None
        elif name.startswith("shop_buy:"):
            self._shop_buy(name.split(":", 1)[1])
        elif name.startswith("shop_eq:"):
            _p, role, sid = name.split(":", 2)
            self.shop.equip(role, sid or None)
        elif name == "social":
            self._open_social()
        elif name.startswith("soc_tab:"):
            self.social_tab = name.split(":", 1)[1]
            self.social_scroll = 0
        elif name in ("soc_query", "soc_query_btn"):
            self._ask_search()
        elif name == "soc_close":
            self.dialog = None
        elif name.startswith(("fr_add:", "fr_acc:", "fr_rej:")):
            op = {"fr_add": "add", "fr_acc": "accept", "fr_rej": "reject"}[name[:6]]
            self._friend_action(op, name[7:])
        elif name == "rooms_refresh":
            self.lobby.refresh()
            self._say("Menyegarkan daftar room...", ui.WHITE)
        elif name == "rooms_create":
            self.create_name.text = f"Room {self.username}"[:20]
            self.create_name.active = True
            self.dialog = "create"
        elif name == "rooms_exit":
            self.dialog = None
        elif name == "create_ok":
            self._do_create()
        elif name == "create_cancel":
            self.dialog = "rooms"
        elif name == "lobby_roles":
            self.dialog = "roles"
        elif name == "roles_done":
            self.dialog = "lobby"
        elif name == "roles_reset":
            self._reset_roles()
        elif name.startswith("role_minus:"):
            self._set_role(name.split(":", 1)[1], -1)
        elif name.startswith("role_plus:"):
            self._set_role(name.split(":", 1)[1], +1)
        elif name in ("map_prev", "map_next"):
            ids = [m["id"] for m in maps.MAPS]
            i = ids.index(maps.valid_id(self.create_map))
            self.create_map = ids[(i + (1 if name == "map_next" else -1)) % len(ids)]
        elif name == "max_minus":
            self.create_max = max(self._min_create(), self.create_max - 1)
        elif name == "max_plus":
            self.create_max = min(MAX_PLAYERS_LIMIT, self.create_max + 1)
        elif name == "lobby_exit":
            self._leave_room()
        elif name == "lobby_ready":
            self.my_ready = not self.my_ready
            self._ready_lock = time.time() + 0.8
            self.lobby.set_ready(self.my_ready)
        elif name == "lobby_start":
            self._start()

    # ------------------------------------------------------------ input
    SCROLLABLE = ("rooms", "lobby", "social", "shop")

    def _scroll_by(self, dy):
        if self.dialog == "rooms":
            self.room_scroll += dy
        elif self.dialog == "lobby":
            self.lobby_scroll += dy
        elif self.dialog == "social":
            self.social_scroll += dy
        elif self.dialog == "shop":
            self.shop_scroll += dy

    def _scroll_rect(self):
        if self.dialog == "rooms":
            return self.list_rect
        if self.dialog == "social":
            return self.social_list_rect
        if self.dialog == "shop":
            return self.shop_list_rect
        return getattr(self, "lobby_list_rect", None)

    def handle_event(self, ev):
        if ev.type == pygame.MOUSEMOTION:
            self.mouse = ev.pos
            if self._touch_down is not None and self.dialog in self.SCROLLABLE:
                if abs(ev.pos[1] - self._touch_down[1]) > int(8 * self.m[0]):
                    self._touch_drag = True
                if self._touch_drag:                      # geser jari = gulir daftar
                    self._scroll_by(-ev.rel[1])
                return
        if ev.type == pygame.MOUSEBUTTONUP and ev.button == 1 and self._touch_down is not None:
            pos, dragged = self._touch_down, self._touch_drag
            self._touch_down, self._touch_drag = None, False
            if not dragged:
                self._click(pos)
            return
        if ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE:
            self._back()
            return
        if self.dialog == "create":
            self.create_name.handle_event(ev)
            if ev.type == pygame.KEYDOWN and ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                self._do_create()
                return
        if ev.type == pygame.MOUSEWHEEL and self.dialog in self.SCROLLABLE:
            self._scroll_by(-ev.y * int(40 * self.m[0]))
            return
        if ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
            self.mouse = ev.pos
            lst = self._scroll_rect()
            if getattr(ev, "touch", False) and self.dialog in self.SCROLLABLE and lst is not None \
                    and lst.collidepoint(ev.pos):
                self._touch_down, self._touch_drag = ev.pos, False     # tunggu: tap = klik, geser = gulir
                return
            self._click(ev.pos)

    def _click(self, pos):
        for name, (rect, enabled) in self.buttons.items():
            if rect.collidepoint(pos):
                if enabled or name == "lobby_start":
                    self._action(name)
                return
        if self.dialog == "rooms" and self.list_rect.collidepoint(pos):
            for rect, room in self.room_rows:
                if rect.collidepoint(pos):
                    self._join(room)
                    return

    # ------------------------------------------------------------ update
    def update(self):
        self._poll_account()
        for text, kind in self.fr.tick(self.dialog == "social"):
            if kind == "new":
                AUDIO.play("popup")
            color = {"ok": ui.GREEN, "err": ui.RED, "new": ui.GOLD}.get(kind, ui.WHITE)
            self._say(text, color, 3.5)
        for text, kind in self.shop.tick():
            if kind == "ok":
                AUDIO.play("reward")
            self._say(text, ui.GREEN if kind == "ok" else ui.RED, 3.5)
        fresh, self.shop.fresh_coins = self.shop.fresh_coins, None
        if fresh is not None:
            self.stats = dict(self.stats, coins=fresh)             # saldo terbaru dari server (mis. setelah beli)
            self.ctx["stats"] = self.stats
        if self.dialog == "roles" and not self.dialog_is_host():
            self.dialog = "lobby"
        msg = self.ctx.pop("menu_toast", None)
        if msg:
            self._say(msg, ui.YELLOW, 4.0)
        self.rooms = self.lobby.get_rooms()
        if self.dialog in ("lobby", "roles"):
            self.members = self.lobby.get_members()
            if time.time() > self._ready_lock:
                mine = [m for m in self.members if m.get("id") == self.user_id]
                if mine:
                    self.my_ready = bool(mine[0].get("ready"))
        for ev in self.lobby.poll_events():
            kind = ev.get("type")
            if kind == "joined":
                self.connected = True
            elif kind in ("error", "closed"):
                if self.dialog in ("lobby", "roles") and self.pending_start is None:
                    self._say(ev.get("message", "Terjadi kesalahan"), ui.RED, 3.0)
                    self.room = None
                    self.connected = False
                    self.members = []
                    self.dialog = "rooms"
            elif kind == "start":
                if self.room and self.pending_start is None:
                    self.start_names = ev.get("names") or {}
                    self.pending_start = (ev.get("roles", {}), ev.get("code", self.room["code"]))

    # ------------------------------------------------------------ gambar
    def draw(self, screen):
        W, H = screen.get_size()
        u, k, ks, px = self._metrics(W, H)
        self.buttons = {}
        self.room_rows = []

        self.bg.draw(screen)
        self._draw_main(screen, W, H)
        if self.dialog:
            ui.draw_dim(screen, 150)
            if self.dialog == "settings":
                self._draw_settings(screen, W, H)
            elif self.dialog == "rooms":
                self._draw_rooms(screen, W, H)
            elif self.dialog == "create":
                self._draw_create(screen, W, H)
            elif self.dialog == "social":
                self._draw_social(screen, W, H)
            elif self.dialog == "shop":
                self._draw_shop(screen, W, H)
            elif self.dialog in ("lobby", "roles"):
                self._draw_lobby(screen, W, H)
                if self.dialog == "roles":
                    self.buttons = {}            # tombol lobby di belakang tidak boleh bisa diklik
                    ui.draw_dim(screen, 120)
                    self._draw_roles(screen, W, H)
        self._draw_toast(screen, W, H)
        ver = ui.text_surf("build " + BUILD_VERSION, 1, (110, 110, 110), ui.SHADOW)      # cek build terbaru ter-deploy
        screen.blit(ver, (6, H - ver.get_height() - 4))

    def _draw_main(self, screen, W, H):
        u, k, ks, px = self.m
        bw, bh, gap = int(300 * u), int(54 * u), int(14 * u)
        title = ui.text_surf("CABHIK", k * 3, ui.GOLD, ui.GOLD_SH)
        sub = ui.text_surf("Cindaku: Arena Hantu & Intrik Kampung", ks, ui.WHITE, ui.SHADOW)
        head_h = title.get_height() + int(8 * u) + sub.get_height()
        total = head_h + int(34 * u) + 4 * bh + 3 * gap
        y = max(int(12 * u), (int(H * 0.80) - total) // 2)

        screen.blit(title, title.get_rect(midtop=(W // 2, y)))
        screen.blit(sub, sub.get_rect(midtop=(W // 2, y + title.get_height() + int(8 * u))))
        y += head_h + int(34 * u)

        modal = self.dialog is not None
        for name, label in (("play", "Play"), ("shop", "Shop"),
                            ("social", "Social"), ("settings", "Settings")):
            rect = pygame.Rect(0, 0, bw, bh)
            rect.midtop = (W // 2, y)
            ui.draw_wood_button(screen, rect, label, k, hover=(not modal and rect.collidepoint(self.mouse)))
            if name == "social" and self.fr.incoming:     # ada yang meng-add friend -> titik merah
                r = max(5, int(9 * u))
                self._red_dot(screen, (rect.right - r // 2, rect.y + r // 2), r)
            if not modal:
                self._reg(name, rect)
            y += bh + gap

        self._draw_account(screen, modal)

    @staticmethod
    def _red_dot(screen, center, r):
        pygame.draw.circle(screen, ui.OUTLINE, center, r + 2)
        pygame.draw.circle(screen, (225, 40, 40), center, r)
        pygame.draw.circle(screen, (255, 140, 140), (center[0] - r // 3, center[1] - r // 3), max(1, r // 3))

    def _draw_account(self, screen, modal):
        """Kiri atas: nama + ikon pensil (ganti nama) + level dan bar XP."""
        u, k, ks, px = self.m
        x, y = int(12 * u), int(10 * u)
        name = ui.text_surf("Pemain: %s" % self.username, ks, ui.WHITE, ui.SHADOW)
        screen.blit(name, (x, y))
        s = max(int(ui.text_h(ks) * 1.5), int(22 * u))
        pen = pygame.Rect(x + name.get_width() + int(8 * u), y + (name.get_height() - s) // 2, s, s)
        hov = (not modal) and pen.collidepoint(self.mouse)
        pygame.draw.rect(screen, (0, 0, 0), pen)
        pygame.draw.rect(screen, (230, 190, 90) if hov else (120, 120, 120), pen, 2)
        c, a = pen.center, s // 4                                       # pensil miring: badan, ujung, penghapus
        col = (255, 220, 120) if hov else (235, 200, 70)
        w = max(3, s // 6)
        pygame.draw.line(screen, col, (c[0] - a + 2, c[1] + a - 2), (c[0] + a, c[1] - a), w)
        pygame.draw.polygon(screen, (240, 225, 200), [(c[0] - a - 3, c[1] + a + 3), (c[0] - a - 1, c[1] + a - 4), (c[0] - a + 4, c[1] + a + 1)])
        pygame.draw.line(screen, (230, 120, 130), (c[0] + a - 1, c[1] - a + 1), (c[0] + a + 2, c[1] - a - 2), w)
        if not modal:
            self._reg("rename", pen)
        lvl, into, need = XP.level_info(self.stats.get("xp", 0))
        lv = ui.text_surf("Lv %d" % lvl, ks, ui.GOLD, ui.SHADOW)
        y2 = y + name.get_height() + int(6 * u)
        screen.blit(lv, (x, y2))
        bar = pygame.Rect(x + lv.get_width() + int(8 * u), y2 + lv.get_height() // 4, int(110 * u), max(6, lv.get_height() // 2))
        pygame.draw.rect(screen, (0, 0, 0), bar.inflate(4, 4))
        pygame.draw.rect(screen, (60, 45, 30), bar)
        pygame.draw.rect(screen, (110, 200, 110), (bar.x, bar.y, int(bar.w * into / float(need)), bar.h))
        xs = ui.text_surf("%d/%d XP" % (into, need), ks, ui.WHITE, ui.SHADOW)
        screen.blit(xs, (bar.right + int(8 * u), y2 + (lv.get_height() - xs.get_height()) // 2))
        cn = ui.text_surf("Koin: %s" % format(int(self.stats.get("coins", 0)), ","), ks, ui.GOLD, ui.SHADOW)
        screen.blit(cn, (x, y2 + lv.get_height() + int(6 * u)))

    def _dialog_rect(self, W, H, want_w, want_h):
        u = self.m[0]
        mg = int(16 * u)
        r = pygame.Rect(0, 0, min(W - 2 * mg, int(want_w * u)), min(H - 2 * mg, int(want_h * u)))
        r.center = (W // 2, H // 2)
        return r

    def _footer_buttons(self, screen, footer, specs):
        """specs = [(nama, label, enabled, warna_teks)] -> deretan tombol rata di footer."""
        u, k, ks, px = self.m
        bh = int(38 * u)
        gap = int(14 * u)
        n = len(specs)
        bw = min(int(250 * u), (footer.w - gap * (n + 1)) // n)
        total = n * bw + (n - 1) * gap
        x = footer.centerx - total // 2
        y = footer.y + (footer.h - bh) // 2
        kf = k                                   # satu skala teks untuk semua tombol: yang terpanjang menentukan
        while kf > 1 and any(ui.text_width(lb, kf) > bw - (max(2, kf)) * 4 for _n, lb, _e, _c in specs):
            kf -= 1
        for name, label, enabled, color in specs:
            rect = pygame.Rect(x, y, bw, bh)
            ui.draw_mc_button(screen, rect, label, kf, hover=self._hover(name) and enabled,
                              enabled=enabled, color=color)
            self._reg(name, rect, enabled)
            x += bw + gap

    # ---- dialog: daftar room
    def _draw_rooms(self, screen, W, H):
        u, k, ks, px = self.m
        rect = self._dialog_rect(W, H, 660, 500)
        th = ui.text_h(k)
        header_h = th + int(30 * u)
        footer_h = int(38 * u) + int(28 * u)
        area, footer = ui.draw_dialog_frame(screen, rect, px, header_h, footer_h)
        ui.draw_text(screen, "Room List", k, ui.WHITE, (rect.centerx, rect.y + header_h // 2), "center")

        row_h = max(int(60 * u), th + ui.text_h(ks) + px * 7)       # cukup untuk dua baris teks di layar kecil
        sbw = px * 3
        inner = area.inflate(-px * 2, -px * 2)
        content_h = len(self.rooms) * row_h
        max_scroll = max(0, content_h - inner.h)
        self.room_scroll = max(0, min(self.room_scroll, max_scroll))
        self.list_rect = area

        screen.set_clip(inner)
        if not self.rooms:
            ui.draw_text(screen, "Belum ada room aktif.", k, ui.GRAY, (inner.centerx, inner.centery - th // 2), "center")
            ui.draw_text(screen, "Tekan Create Room untuk membuat yang baru.", ks, ui.GRAY,
                         (inner.centerx, inner.centery + th), "center")
        for i, room in enumerate(self.rooms):
            row = pygame.Rect(inner.x, inner.y + i * row_h - self.room_scroll,
                              inner.w - sbw - px, row_h - px)
            if row.bottom < inner.y or row.y > inner.bottom:
                continue
            self.room_rows.append((row, room))
            hovered = row.collidepoint(self.mouse) and inner.collidepoint(self.mouse)
            playing = bool(room.get("started"))
            full = (not playing) and room.get("count", 0) >= room.get("max", MAX_PLAYERS_LIMIT)
            pygame.draw.rect(screen, (52, 44, 40) if hovered else (36, 30, 28), row)
            if hovered:
                pygame.draw.rect(screen, ui.WHITE, row, 2)
            icon = pygame.Rect(row.x + px * 2, row.y + px * 2, row.h - px * 4, row.h - px * 4)
            ui.draw_room_icon(screen, icon)
            tx = icon.right + px * 3
            right_w = int(110 * u)
            name = ui.clip_text(room.get("name", "?"), k, row.right - tx - right_w - px * 2)
            ui.draw_text(screen, name, k, ui.WHITE, (tx, row.y + px * 2))
            info = ui.clip_text(f"Host: {room.get('host', '?')}  |  {maps.get(room.get('map'))['name']}  |  Kode: {room.get('code', '?')}",
                                ks, row.right - tx - right_w - px * 2)
            ui.draw_text(screen, info, ks, ui.GRAY, (tx, row.y + px * 3 + th))
            ui.draw_text(screen, f"{room.get('count', 0)}/{room.get('max', MAX_PLAYERS_LIMIT)}", k,
                         ui.RED if full else ui.WHITE, (row.right - px * 3, row.y + px * 2), "topright")
            status = "Sedang bermain" if playing else ("Penuh" if full else "Menunggu")
            ui.draw_text(screen, status, ks, (110, 170, 255) if playing else (ui.RED if full else ui.GREEN),
                         (row.right - px * 3, row.y + px * 3 + th), "topright")
        screen.set_clip(None)

        track = pygame.Rect(inner.right - sbw, inner.y, sbw, inner.h)
        ui.draw_scrollbar(screen, track, content_h, inner.h, self.room_scroll)

        self._footer_buttons(screen, footer, [
            ("rooms_create", "Create Room", True, None),
            ("rooms_refresh", "Refresh", True, None),
            ("rooms_exit", "Exit", True, None)])

    # ---- dialog: shop (skin karakter)
    def _preview(self, role, skin, box_w, box_h):
        """Frame diam karakter, diperbesar pas ke kotak (di-cache per ukuran)."""
        key = (role, skin, box_w, box_h)
        img = self._preview_cache.get(key)
        if img is None:
            src = sprites.get(role, skin).idle_frame("right")
            f = min(box_w / float(src.get_width()), box_h / float(src.get_height()))
            img = pygame.transform.scale(src, (max(1, int(src.get_width() * f)), max(1, int(src.get_height() * f))))
            if len(self._preview_cache) > 64:
                self._preview_cache.clear()
            self._preview_cache[key] = img
        return img

    def _draw_shop(self, screen, W, H):
        u, k, ks, px = self.m
        rect = self._dialog_rect(W, H, 700, 560)
        th, ths = ui.text_h(k), ui.text_h(ks)
        header_h = th + int(30 * u)
        footer_h = int(38 * u) + int(28 * u)
        area, footer = ui.draw_dialog_frame(screen, rect, px, header_h, footer_h)
        ui.draw_text(screen, "Shop", k, ui.WHITE, (rect.centerx, rect.y + header_h // 2), "center")
        coins = ui.text_surf("Koin: %s" % format(self._coins(), ","), ks, ui.GOLD, ui.SHADOW)
        screen.blit(coins, coins.get_rect(midright=(rect.right - px * 5, rect.y + header_h // 2)))
        shop = self.shop
        lst = area.inflate(-px * 2, -px * 2)

        note = ""
        if not shop.enabled:
            note = "Shop hanya tersedia di versi web."
        elif not shop.loaded:
            note = shop.error or "Memuat..."
        if note:
            ui.draw_text(screen, ui.clip_text(note, ks, lst.w - px * 4), ks, ui.YELLOW if shop.error else ui.GRAY,
                         (lst.centerx, lst.y + px), "midtop")
            lst = pygame.Rect(lst.x, lst.y + ths + px * 3, lst.w, lst.h - ths - px * 3)
        self.shop_list_rect = lst
        can_act = shop.enabled and shop.loaded

        gap = px * 2
        card_h = max(int(96 * u), th + ths * 2 + int(38 * u) + px * 6)
        row_h = ths + px * 3 + card_h + gap * 2
        sbw = px * 3
        content_h = len(SH.ROLE_ORDER) * row_h
        max_scroll = max(0, content_h - lst.h)
        self.shop_scroll = max(0, min(self.shop_scroll, max_scroll))
        row_w = lst.w - (sbw + px if max_scroll else 0)
        # Ukuran font nama skin & tombol dipilih SEKALI untuk semua kartu (bukan per kartu), supaya
        # nama panjang seperti "Maung Bodas" tidak tampil lebih kecil dari nama lain di layar HP.
        cw0 = (row_w - gap) // 2
        tw0 = cw0 - int(card_h * 0.62) - px * 7
        names = [SH.DEFAULT_NAME] + [c[2] for r in SH.ROLE_ORDER for c in SH.skins_of(r)]
        kn = k if all(ui.text_width(n, k) <= tw0 for n in names) else ks
        kb = k if all(ui.text_width(b, k) <= tw0 - px * 6 for b in ("Dipakai", "Pakai", "Yakin?", "Beli")) else ks

        screen.set_clip(lst)
        for i, role in enumerate(SH.ROLE_ORDER):
            ry = lst.y + i * row_h - self.shop_scroll
            if ry + row_h < lst.y or ry > lst.bottom:
                continue
            info = R.ROLES.get(role, {})
            ui.draw_text(screen, info.get("name", role), ks, info.get("color", ui.WHITE), (lst.x + px, ry))
            cy = ry + ths + px * 3
            cw = (row_w - gap) // 2
            options = [(None, SH.DEFAULT_NAME)] + [(c[0], c[2]) for c in SH.skins_of(role)]
            for j, (sid, label) in enumerate(options[:2]):
                card = pygame.Rect(lst.x + j * (cw + gap), cy, cw, card_h)
                worn = shop.is_equipped(role, sid)
                pygame.draw.rect(screen, (48, 40, 34) if worn else (34, 28, 26), card)
                pygame.draw.rect(screen, ui.GOLD if worn else ui.OUTLINE, card, 2)
                box = pygame.Rect(card.x + px * 2, card.y + px * 2, int(card_h * 0.62), card_h - px * 4)
                pygame.draw.rect(screen, (24, 20, 18), box)
                img = self._preview(role, sid, box.w - px * 2, box.h - px * 2)
                screen.blit(img, img.get_rect(center=box.center))

                tx = box.right + px * 3
                tw = card.right - tx - px * 2
                ui.draw_text(screen, ui.clip_text(label, kn, tw), kn, ui.WHITE, (tx, card.y + px * 2))
                owned = sid is None or sid in shop.owned
                if worn:
                    status, scol = "Sedang dipakai", ui.GOLD
                elif owned:
                    status, scol = "Dimiliki", ui.GREEN
                else:
                    status, scol = "%s koin" % format(shop.price(sid), ","), ui.YELLOW
                ui.draw_text(screen, ui.clip_text(status, ks, tw), ks, scol, (tx, card.y + px * 3 + th))

                bh = int(34 * u)
                btn = pygame.Rect(tx, card.bottom - px * 2 - bh, tw, bh)
                if worn:
                    bname, blabel, enabled, bcol = "shop_x:%s:%s" % (role, sid or ""), "Dipakai", False, None
                elif owned:
                    bname, blabel, enabled, bcol = "shop_eq:%s:%s" % (role, sid or ""), "Pakai", True, ui.GREEN
                elif shop.confirming(sid):
                    bname, blabel, enabled, bcol = "shop_buy:" + sid, "Yakin?", True, ui.YELLOW
                else:
                    bname, blabel, enabled, bcol = "shop_buy:" + sid, "Beli", True, ui.GOLD
                enabled = enabled and can_act and not shop.busy()
                if shop.busy() and not worn:
                    blabel = "..."
                visible = btn.top >= lst.y and btn.bottom <= lst.bottom       # hanya tombol yang utuh terlihat
                ui.draw_mc_button(screen, btn, blabel, kb, hover=self._hover(bname) and enabled and visible,
                                  enabled=enabled, color=bcol)
                if visible:
                    self._reg(bname, btn, enabled)
        screen.set_clip(None)
        if max_scroll:
            ui.draw_scrollbar(screen, pygame.Rect(lst.right - sbw, lst.y, sbw, lst.h),
                              content_h, lst.h, self.shop_scroll)

        self._footer_buttons(screen, footer, [("shop_close", "Tutup", True, None)])

    # ---- dialog: social (teman / permintaan / cari pemain)
    def _draw_social(self, screen, W, H):
        u, k, ks, px = self.m
        rect = self._dialog_rect(W, H, 640, 520)
        th = ui.text_h(k)
        header_h = th + int(30 * u)
        footer_h = int(38 * u) + int(28 * u)
        area, footer = ui.draw_dialog_frame(screen, rect, px, header_h, footer_h)
        ui.draw_text(screen, "Social", k, ui.WHITE, (rect.centerx, rect.y + header_h // 2), "center")
        fr = self.fr
        inner = area.inflate(-px * 2, -px * 2)

        # tab
        tabs = [("friends", "Teman (%d)" % len(fr.friends)),
                ("requests", "Permintaan (%d)" % len(fr.incoming)),
                ("search", "Cari Pemain")]
        gap = px * 2
        tab_h = int(36 * u)
        tw = (inner.w - gap * (len(tabs) - 1)) // len(tabs)
        kt = ks if any(ui.text_width(lb, k) > tw - px * 6 for _t, lb in tabs) else k
        for i, (tid, label) in enumerate(tabs):
            tr = pygame.Rect(inner.x + i * (tw + gap), inner.y, tw, tab_h)
            active = self.social_tab == tid
            nm = "soc_tab:" + tid
            ui.draw_mc_button(screen, tr, label, kt, hover=self._hover(nm) and not active,
                              color=ui.GOLD if active else None)
            if active:
                pygame.draw.rect(screen, ui.GOLD, tr, 2)
            if tid == "requests" and fr.incoming:
                r = max(4, int(7 * u))
                self._red_dot(screen, (tr.right - r, tr.y + r), r)
            self._reg(nm, tr)
        y = inner.y + tab_h + px * 3

        # kolom cari (membuka kotak input HTML: aman di iframe dan memunculkan keyboard di HP)
        if self.social_tab == "search":
            box_h = int(38 * u)
            btn_w = max(int(90 * u), ui.text_width("Cari", k) + px * 8)
            box = pygame.Rect(inner.x, y, inner.w - btn_w - gap, box_h)
            hov = self._hover("soc_query")
            pygame.draw.rect(screen, (0, 0, 0), box)
            pygame.draw.rect(screen, ui.WHITE if hov else (150, 150, 150), box, max(2, ks))
            shown = fr.query or "Ketik nama pemain..."
            ui.draw_text(screen, ui.clip_text(shown, k, box.w - px * 6), k,
                         ui.WHITE if fr.query else ui.DARK_GRAY, (box.x + px * 3, box.centery), "midleft")
            self._reg("soc_query", box)
            find = pygame.Rect(box.right + gap, y, btn_w, box_h)
            ui.draw_mc_button(screen, find, "Cari", k, hover=self._hover("soc_query_btn"), color=ui.GREEN)
            self._reg("soc_query_btn", find)
            y += box_h + px * 3

        # isi daftar: (nama, keterangan, warna, [(tombol, label, aktif, warna)])
        rows, empty = [], ""
        if self.social_tab == "friends":
            for e in fr.friends:
                rows.append((e.get("username", "?"), "Teman", ui.GREEN, []))
            for e in fr.sent:
                rows.append((e.get("username", "?"), "Menunggu dijawab", ui.GRAY, []))
            empty = "Belum punya teman. Cari pemain di tab Cari Pemain."
        elif self.social_tab == "requests":
            for e in fr.incoming:
                busy = e["id"] in fr.busy
                rows.append((e.get("username", "?"), "Ingin berteman denganmu", ui.YELLOW,
                             [("fr_acc:" + e["id"], "Terima", not busy, ui.GREEN),
                              ("fr_rej:" + e["id"], "Tolak", not busy, ui.RED)]))
            empty = "Tidak ada permintaan pertemanan."
        else:
            for r in fr.results or []:
                busy, rel = r["id"] in fr.busy, r.get("rel")
                if rel == "friend":
                    btn = ("fr_x:" + r["id"], "Teman", False, None)
                elif rel == "sent":
                    btn = ("fr_x:" + r["id"], "Terkirim", False, None)
                elif rel == "incoming":
                    btn = ("fr_acc:" + r["id"], "Terima", not busy, ui.GREEN)
                else:
                    btn = ("fr_add:" + r["id"], "Add", not busy, ui.GREEN)
                rows.append((r.get("username", "?"), "", ui.GRAY, [btn]))
            if fr.searching:
                empty = "Mencari..."
            elif fr.results is None:
                empty = "Ketik nama pemain lalu tekan Cari."
            else:
                empty = 'Tidak ada pemain bernama "%s".' % fr.query
        if not fr.enabled:
            rows, empty = [], "Social hanya tersedia di versi web."
        elif not fr.loaded and self.social_tab != "search":
            rows, empty = [], (fr.error or "Memuat...")

        lst = pygame.Rect(inner.x, y, inner.w, inner.bottom - y)
        self.social_list_rect = lst
        row_h = max(int(50 * u), th + ui.text_h(ks) + px * 7)
        sbw = px * 3
        content_h = len(rows) * row_h
        max_scroll = max(0, content_h - lst.h)
        self.social_scroll = max(0, min(self.social_scroll, max_scroll))
        row_w = lst.w - (sbw + px if max_scroll else 0)
        if not rows:
            for i, line in enumerate(play_wrap(empty, ks, lst.w - px * 8)):
                ui.draw_text(screen, ui.clip_text(line, ks, lst.w - px * 4), ks, ui.GRAY,
                             (lst.centerx, lst.y + int(30 * u) + i * (ui.text_h(ks) + px)), "midtop")
        screen.set_clip(lst)
        bh = row_h - px * 5
        for i, (name, sub, sub_col, btns) in enumerate(rows):
            row = pygame.Rect(lst.x, lst.y + i * row_h - self.social_scroll, row_w, row_h - px)
            if row.bottom < lst.y or row.y > lst.bottom:
                continue
            pygame.draw.rect(screen, (36, 30, 28), row)
            av = pygame.Rect(row.x + px * 2, row.y + px * 2, row.h - px * 4, row.h - px * 4)
            pygame.draw.rect(screen, ui.OUTLINE, av)
            pygame.draw.rect(screen, ui.WOOD, av.inflate(-4, -4))
            ui.draw_text(screen, name[:1].upper(), k, ui.GOLD, av.center, "center")
            # tombol di kanan
            bx = row.right - px * 2
            visible = row.y >= lst.y and row.bottom <= lst.bottom      # hanya baris utuh yang bisa diklik
            for bname, label, enabled, color in reversed(btns):
                bw = max(int(84 * u), ui.text_width(label, ks) + px * 8)
                br = pygame.Rect(bx - bw, row.centery - bh // 2, bw, bh)
                bx = br.x - px * 2
                ui.draw_mc_button(screen, br, label, ks, hover=self._hover(bname) and enabled and visible,
                                  enabled=enabled, color=color)
                if visible:
                    self._reg(bname, br, enabled)
            tx = av.right + px * 3
            text_w = bx - tx - px * 2
            if sub:
                ui.draw_text(screen, ui.clip_text(name, k, text_w), k, ui.WHITE, (tx, row.y + px * 2))
                ui.draw_text(screen, ui.clip_text(sub, ks, text_w), ks, sub_col, (tx, row.y + px * 3 + th))
            else:
                ui.draw_text(screen, ui.clip_text(name, k, text_w), k, ui.WHITE, (tx, row.centery), "midleft")
        screen.set_clip(None)
        if max_scroll:
            ui.draw_scrollbar(screen, pygame.Rect(lst.right - sbw, lst.y, sbw, lst.h),
                              content_h, lst.h, self.social_scroll)

        self._footer_buttons(screen, footer, [("soc_close", "Tutup", True, None)])

    # ---- dialog: pengaturan
    def _draw_settings(self, screen, W, H):
        u, k, ks, px = self.m
        rect = self._dialog_rect(W, H, 460, 380)
        th = ui.text_h(k)
        header_h = th + int(30 * u)
        footer_h = int(38 * u) + int(28 * u)
        area, footer = ui.draw_dialog_frame(screen, rect, px, header_h, footer_h)
        ui.draw_text(screen, "Settings", k, ui.WHITE, (rect.centerx, rect.y + header_h // 2), "center")
        pad = int(20 * u)
        low = self.ctx.get("quality", "normal") == "low"
        rh, gap = int(40 * u), int(12 * u)
        y = area.y + pad
        lab_w = int(area.w * 0.34)
        ctl_x, ctl_w = area.x + pad + lab_w, area.w - pad * 2 - lab_w

        def row(label):
            ui.draw_text(screen, label, ks, ui.GRAY, (area.x + pad, y + rh // 2 - ui.text_h(ks) // 2))

        row("Grafis")
        btn = pygame.Rect(ctl_x, y, ctl_w, rh)
        ui.draw_mc_button(screen, btn, "Rendah (ringan)" if low else "Normal", ks, hover=self._hover("set_quality"))
        self._reg("set_quality", btn)
        y += rh + gap
        for key, label, val in (("mus", "Musik", AUDIO.vol_music), ("sfx", "Efek suara", AUDIO.vol_sfx)):
            row(label)
            sq = rh
            minus = pygame.Rect(ctl_x, y, sq, sq)
            plus = pygame.Rect(ctl_x + ctl_w - sq, y, sq, sq)
            ui.draw_mc_button(screen, minus, "-", k, hover=self._hover(key + "_minus"))
            ui.draw_mc_button(screen, plus, "+", k, hover=self._hover(key + "_plus"))
            self._reg(key + "_minus", minus, val > 0)
            self._reg(key + "_plus", plus, val < 10)
            bar = pygame.Rect(minus.right + int(10 * u), y + rh // 2 - int(6 * u), plus.x - minus.right - int(20 * u), int(12 * u))
            pygame.draw.rect(screen, (0, 0, 0), bar.inflate(4, 4))
            pygame.draw.rect(screen, (60, 45, 30), bar)
            pygame.draw.rect(screen, (110, 200, 110) if not AUDIO.mute else (120, 120, 120), (bar.x, bar.y, int(bar.w * val / 10.0), bar.h))
            y += rh + gap
        row("Suara")
        btn = pygame.Rect(ctl_x, y, ctl_w, rh)
        ui.draw_mc_button(screen, btn, "Mati" if AUDIO.mute else "Nyala", ks, hover=self._hover("set_mute"))
        self._reg("set_mute", btn)
        self._footer_buttons(screen, footer, [("set_close", "Tutup", True, None)])

    # ---- dialog: buat room
    def _map_preview(self, map_id, side):
        """Gambar pratinjau peta (assets/maps/previews), diperbesar/diperkecil pas ke kotak `side`."""
        key = (map_id, side)
        img = self._map_img.get(key)
        if img is None:
            try:
                raw = pygame.image.load(os.path.join(BASE_DIR, "assets", "maps", maps.get(map_id)["preview"]))
                img = pygame.transform.smoothscale(raw, (side, side))
            except (pygame.error, FileNotFoundError, OSError):
                img = pygame.Surface((side, side))
                img.fill((40, 34, 30))
            self._map_img = {k_: v for k_, v in self._map_img.items() if k_[0] != map_id}
            self._map_img[key] = img
        return img

    def _draw_map_picker(self, screen, box):
        """Pilih peta: [<] nama [>], pratinjau besar, keterangan singkat."""
        u, k, ks, px = self.m
        th = ui.text_h(k)
        entry = maps.get(self.create_map)
        x, y, w = box.x, box.y, box.w
        ui.draw_text(screen, "Peta", k, ui.GRAY, (x, y))
        y += th + int(8 * u)
        sq = int(42 * u)
        many = len(maps.MAPS) > 1
        prev_r, next_r = pygame.Rect(x, y, sq, sq), pygame.Rect(x + w - sq, y, sq, sq)
        ui.draw_mc_button(screen, prev_r, "<", k, hover=self._hover("map_prev") and many, enabled=many)
        ui.draw_mc_button(screen, next_r, ">", k, hover=self._hover("map_next") and many, enabled=many)
        self._reg("map_prev", prev_r, many)
        self._reg("map_next", next_r, many)
        ui.draw_text(screen, ui.clip_text(entry["name"], k, next_r.x - prev_r.right - px * 4), k, ui.YELLOW,
                     ((prev_r.right + next_r.x) // 2, prev_r.centery), "center")
        y += sq + int(10 * u)
        desc = play_wrap(entry.get("desc", ""), ks, w)[:2]
        desc_h = len(desc) * (ui.text_h(ks) + int(4 * u))
        side = min(w, box.bottom - y - desc_h - int(8 * u))
        if side >= int(48 * u):
            img = self._map_preview(entry["id"], side)
            r = img.get_rect(midtop=(box.centerx, y))
            pygame.draw.rect(screen, ui.OUTLINE, r.inflate(px * 2, px * 2))
            screen.blit(img, r)
            pygame.draw.rect(screen, ui.GOLD, r.inflate(px * 2, px * 2), max(2, px // 2))
            y = r.bottom + int(8 * u)
        for line in desc:
            ui.draw_text(screen, line, ks, ui.GRAY, (box.centerx, y), "midtop")
            y += ui.text_h(ks) + int(4 * u)

    def _draw_create(self, screen, W, H):
        u, k, ks, px = self.m
        rect = self._dialog_rect(W, H, 820, 470)
        th = ui.text_h(k)
        header_h = th + int(30 * u)
        footer_h = int(38 * u) + int(28 * u)
        area, footer = ui.draw_dialog_frame(screen, rect, px, header_h, footer_h)
        ui.draw_text(screen, "Create Room", k, ui.WHITE, (rect.centerx, rect.y + header_h // 2), "center")

        pad = int(20 * u)
        inner = area.inflate(-pad * 2, -pad * 2)
        two = inner.w >= int(600 * u)                     # layar lebar: pengaturan kiri, peta kanan
        if two:
            lw = int(inner.w * 0.44)
            left = pygame.Rect(inner.x, inner.y, lw, inner.h)
            right = pygame.Rect(left.right + pad, inner.y, inner.right - left.right - pad, inner.h)
        else:
            left = inner
        x, w, y = left.x, left.w, left.y
        ui.draw_text(screen, "Nama Room", k, ui.GRAY, (x, y))
        y += th + int(8 * u)
        self.create_name.draw(screen, pygame.Rect(x, y, w, int(42 * u)), k)
        y += int(42 * u) + int(26 * u)

        ui.draw_text(screen, "Maksimal Pemain", k, ui.GRAY, (x, y))
        y += th + int(8 * u)
        sq = int(42 * u)
        minus = pygame.Rect(x, y, sq, sq)
        plus = pygame.Rect(x + w - sq, y, sq, sq)
        ui.draw_mc_button(screen, minus, "-", k, hover=self._hover("max_minus"),
                          enabled=self.create_max > self._min_create())
        ui.draw_mc_button(screen, plus, "+", k, hover=self._hover("max_plus"),
                          enabled=self.create_max < MAX_PLAYERS_LIMIT)
        self._reg("max_minus", minus, self.create_max > self._min_create())
        self._reg("max_plus", plus, self.create_max < MAX_PLAYERS_LIMIT)
        ui.draw_text(screen, str(self.create_max), k, ui.WHITE, ((minus.right + plus.x) // 2, minus.centery), "center")
        y += sq + int(26 * u)

        if not two:
            right = pygame.Rect(x, y, w, inner.bottom - y)
        self._draw_map_picker(screen, right)

        self._footer_buttons(screen, footer, [
            ("create_ok", "Create", True, ui.GREEN),
            ("create_cancel", "Cancel", True, None)])

    # ---- dialog: lobby room
    def _draw_lobby(self, screen, W, H):
        u, k, ks, px = self.m
        room = self.room or {}
        rect = self._dialog_rect(W, H, 600, 600)
        th = ui.text_h(k)
        header_h = th * 2 + ui.text_h(ks) + int(50 * u)
        footer_h = int(38 * u) + int(28 * u)
        area, footer = ui.draw_dialog_frame(screen, rect, px, header_h, footer_h)

        title = ui.clip_text(room.get("name", "Room"), k, rect.w - px * 8)
        ui.draw_text(screen, title, k, ui.WHITE, (rect.centerx, rect.y + int(14 * u)), "midtop")
        count = len(self.members)
        ui.draw_text(screen, ui.clip_text(f"Kode: {room.get('code', '-----')}   Pemain: {count}/{room.get('max', '?')}   "
                                          f"Peta: {maps.get(room.get('map'))['name']}", k, rect.w - px * 8),
                     k, ui.YELLOW, (rect.centerx, rect.y + int(14 * u) + th + int(10 * u)), "midtop")
        cfg = self._shown_cfg()
        if cfg is not None and count:
            line = ui.clip_text("Role: " + R.summary(cfg, count), ks, rect.w - px * 8)
            ui.draw_text(screen, line, ks, ui.GRAY,
                         (rect.centerx, rect.y + int(14 * u) + th * 2 + int(24 * u)), "midtop")

        inner = area.inflate(-px * 2, -px * 2)
        row_h = int(46 * u)
        sbw = px * 3
        content_h = len(self.members) * row_h
        max_scroll = max(0, content_h - inner.h)
        self.lobby_scroll = max(0, min(self.lobby_scroll, max_scroll))
        self.lobby_list_rect = inner
        row_w = inner.w - (sbw + px if max_scroll else 0)
        if not self.connected or not self.members:
            ui.draw_text(screen, "Menghubungkan...", k, ui.GRAY, inner.center, "center")
        screen.set_clip(inner)
        for i, m in enumerate(self.members):
            row = pygame.Rect(inner.x, inner.y + i * row_h - self.lobby_scroll, row_w, row_h - px)
            if row.bottom < inner.y or row.y > inner.bottom:
                continue
            mine = m.get("id") == self.user_id
            pygame.draw.rect(screen, (50, 44, 38) if mine else (36, 30, 28), row)
            av = pygame.Rect(row.x + px * 2, row.y + px * 2, row.h - px * 4, row.h - px * 4)
            pygame.draw.rect(screen, ui.OUTLINE, av)
            pygame.draw.rect(screen, ui.GOLD if m.get("host") else ui.WOOD, av.inflate(-4, -4))
            label = m.get("username", "?") + ("  (Kamu)" if mine else "")
            r = ui.draw_text(screen, ui.clip_text(label, k, row.w // 2), k, ui.WHITE,
                             (av.right + px * 3, row.centery), "midleft")
            if m.get("host"):
                tag = pygame.Rect(r.right + px * 3, 0, ui.text_surf("HOST", ks, ui.WHITE).get_width() + px * 4,
                                  ui.text_h(ks) + px * 2)
                tag.centery = row.centery
                pygame.draw.rect(screen, ui.OUTLINE, tag)
                pygame.draw.rect(screen, ui.WOOD, tag.inflate(-4, -4))
                ui.draw_text(screen, "HOST", ks, ui.GOLD, tag.center, "center")
                status, color = "Host", ui.GOLD
            elif m.get("ready"):
                status, color = "READY", ui.GREEN
            else:
                status, color = "Belum", ui.GRAY
            ui.draw_text(screen, status, k, color, (row.right - px * 3, row.centery), "midright")
        screen.set_clip(None)
        if max_scroll:
            ui.draw_scrollbar(screen, pygame.Rect(inner.right - sbw, inner.y, sbw, inner.h),
                              content_h, inner.h, self.lobby_scroll)

        if self.dialog_is_host():
            start_ok = self._can_start()
            specs = [("lobby_exit", "Exit", True, None),
                     ("lobby_roles", "Roles", self.connected, ui.YELLOW),
                     ("lobby_start", "Start", start_ok, ui.GREEN)]
        else:
            specs = [("lobby_exit", "Exit", True, None),
                     ("lobby_ready", "Unready" if self.my_ready else "Ready", self.connected, ui.GREEN)]
        self._footer_buttons(screen, footer, specs)

    def dialog_is_host(self):
        """Host sungguhan = yang MEMBUAT room ini di sesi ini (lobby.is_host) DAN id-nya tercatat sebagai host."""
        return bool(self.room) and bool(getattr(self.lobby, "is_host", False)) \
            and self.room.get("host_id") == self.user_id

    # ---- dialog: atur role (host)
    def _draw_roles(self, screen, W, H):
        u, k, ks, px = self.m
        n = len(self.members)
        rect = self._dialog_rect(W, H, 580, 620)
        th = ui.text_h(k)
        header_h = th + int(30 * u)
        footer_h = int(38 * u) + int(28 * u)
        area, footer = ui.draw_dialog_frame(screen, rect, px, header_h, footer_h)
        ui.draw_text(screen, "Atur Role", k, ui.WHITE, (rect.centerx, rect.y + header_h // 2), "center")

        inner = area.inflate(-px * 2, -px * 2)
        counts, err = R.resolve(self.role_cfg, n)
        ui.draw_text(screen, f"Pemain: {n}    Total role: {sum(counts.values())}", ks, ui.GRAY,
                     (inner.centerx, inner.y + px), "midtop")

        row_h = max(int(50 * u), th + ui.text_h(ks) + px * 6)   # cukup untuk nama + deskripsi
        sq = int(32 * u)
        ctrl_w = sq * 2 + int(46 * u)
        y = inner.y + ui.text_h(ks) + px * 4
        for rid in R.ROLE_ORDER:
            info = R.ROLES[rid]
            row = pygame.Rect(inner.x, y, inner.w, row_h - px)
            y += row_h
            pygame.draw.rect(screen, (36, 30, 28), row)
            icon = pygame.Rect(row.x + px * 2, row.y + px * 2, row.h - px * 4, row.h - px * 4)
            pygame.draw.rect(screen, ui.OUTLINE, icon)
            pygame.draw.rect(screen, info["color"], icon.inflate(-4, -4))

            tx = icon.right + px * 3
            text_w = row.right - tx - ctrl_w - px * 4
            ui.draw_text(screen, ui.clip_text(info["name"], k, text_w), k, ui.WHITE, (tx, row.y + px * 2))
            ui.draw_text(screen, ui.clip_text(info["desc"], ks, text_w), ks, ui.GRAY,
                         (tx, row.y + px * 3 + th))

            cx = row.right - px * 2 - ctrl_w
            if rid == "villager":
                ui.draw_text(screen, str(counts["villager"]), k,
                             ui.RED if counts["villager"] < 1 else ui.WHITE,
                             (row.right - px * 3, row.y + px * 2), "topright")
                ui.draw_text(screen, "otomatis", ks, ui.GRAY, (row.right - px * 3, row.y + px * 3 + th), "topright")
                continue

            value = counts[rid]
            has_room = counts["villager"] >= 2        # menambah 1 role -> Warga masih >= 1
            if rid == "cindaku":
                can_minus = value > 1
                can_plus = value < R.max_cindaku(n) and has_room
            else:
                can_minus = value > 0
                can_plus = value < 1 and has_room
            minus = pygame.Rect(cx, row.centery - sq // 2, sq, sq)
            plus = pygame.Rect(row.right - px * 2 - sq, row.centery - sq // 2, sq, sq)
            nm, npl = f"role_minus:{rid}", f"role_plus:{rid}"
            ui.draw_mc_button(screen, minus, "-", k, hover=self._hover(nm) and can_minus, enabled=can_minus)
            ui.draw_mc_button(screen, plus, "+", k, hover=self._hover(npl) and can_plus, enabled=can_plus)
            self._reg(nm, minus, can_minus)
            self._reg(npl, plus, can_plus)
            ui.draw_text(screen, str(value), k, ui.WHITE, ((minus.right + plus.x) // 2, row.centery), "center")

        notes = []
        if err:
            notes.append((err, ui.RED))
        if n < R.TWO_CINDAKU_MIN_PLAYERS:
            notes.append((f"Cindaku ke-2 hanya bisa jika pemain minimal {R.TWO_CINDAKU_MIN_PLAYERS}.", ui.YELLOW))
        for text, color in notes:
            ui.draw_text(screen, ui.clip_text(text, ks, inner.w - px * 4), ks, color, (inner.x + px * 2, y + px * 2))
            y += ui.text_h(ks) + px * 2

        self._footer_buttons(screen, footer, [
            ("roles_reset", "Reset", True, None),
            ("roles_done", "Selesai", True, ui.GREEN)])

    def _draw_toast(self, screen, W, H):
        text, color, until = self.toast
        if not text or time.time() > until:
            return
        u, k, ks, px = self.m
        surf = ui.text_surf(text, k, color, ui.SHADOW)
        box = surf.get_rect().inflate(px * 8, px * 5)
        box.midbottom = (W // 2, H - int(18 * u))
        pygame.draw.rect(screen, (0, 0, 0), box)
        pygame.draw.rect(screen, (90, 90, 90), box, 2)
        screen.blit(surf, surf.get_rect(center=box.center))


def _draw_loading(map_name):
    """Layar 'Memuat peta...' selagi peta room dimuat (biasanya sudah dimuat sejak di lobby)."""
    screen = pygame.display.get_surface()
    if screen is None:
        return
    W, H = screen.get_size()
    u = max(0.75, min(2.0, min(W / 800.0, H / 600.0)))
    k = max(1, round(u * 2))
    ui.draw_dim(screen, 200)
    ui.draw_text(screen, "Memuat peta %s..." % map_name, k, ui.WHITE, (W // 2, H // 2), "center")
    pygame.display.flip()


async def _begin_game(menu, ctx, lobby, username, user_id):
    roles, code = menu.pending_start
    role = roles.get(user_id, "villager")
    map_id = maps.valid_id((menu.room or {}).get("map"))
    web_bridge.log("run_menu: mulai game, room", code, "role", role, "peta", map_id)
    lobby.finish()
    if ctx.get("map_id") != map_id or ctx.get("game_map") is None:
        _draw_loading(maps.get(map_id)["name"])
    if not await maps.use(ctx, map_id, BASE_DIR):
        ctx["menu_toast"] = "Gagal memuat peta. Coba lagi."
        menu.pending_start = None
        return

    network = NetworkManager(SUPABASE_URL, SUPABASE_KEY, room_id=code)
    network.my_id = f"user_{username}"
    network.display_name = username      # nama di atas kepala = username saat daftar
    ctx["flow"] = None
    await network.connect(username)
    network.my_id = user_id              # id jaringan = id pemain di daftar role/rumah (agar serangan bisa menemukan targetnya)
    player = Player(100, 100, network_manager=network, role=role, skins=ctx.get("skins"))   # skin dari Shop
    # Rumah tiap pemain: diacak deterministik dari kode room + daftar pemain (sama di semua klien)
    houses = HouseRegistry(code, roles.keys())
    ctx["houses"] = houses
    ctx["my_house"] = houses.house_of(user_id)
    game_map = ctx.get("game_map")
    if game_map is not None:
        # mulai di depan pintu rumah sendiri; kalau tidak ada rumah -> titik muncul bebas tabrakan
        if not (ctx["my_house"] and game_map.place_at_door(player, ctx["my_house"])):
            game_map.place_player(player, user_id)

    # Alur siang/malam: host room = juru acara; semua pemain menerapkan snapshot-nya
    names = {m.get("id"): m.get("username") for m in getattr(menu, "members", []) if m.get("id")}
    names.update({k: v for k, v in (getattr(menu, "start_names", None) or {}).items() if v})
    names[user_id] = username
    host_id = (menu.room or {}).get("host_id") or user_id
    rejoin = bool(getattr(menu, "rejoin", False))
    ctx["flow"] = GameFlow(user_id, host_id, roles, names, network.send_event, rejoin=rejoin)

    # Tetap tampilkan room di daftar sebagai "Sedang bermain" supaya pemain yang terputus bisa masuk kembali
    room = menu.room or {}
    ad = {"code": code, "name": room.get("name", "Room"), "host": room.get("host", ""),
          "host_id": host_id, "max": room.get("max", len(roles)), "count": len(roles),
          "started": True, "roles": roles, "names": names, "map": map_id, "left": list(room.get("left") or []), "ts": int(time.time() * 1000)}
    ctx["game_ad"] = ad
    lobby.advertise_game(ad)

    ctx["network"] = network
    ctx["player"] = player
    ctx["state"] = "PLAYING"


async def run_menu(screen, ctx):
    web_bridge.log("run_menu: masuk")
    username = ctx.get("username", "")
    user_id = ctx.get("user_id") or f"user_{username}"
    ctx["user_id"] = user_id

    AUDIO.music("day")                                  # lagu menu = lagu siang
    lobby = LobbyManager(username, user_id)
    lobby.watch()
    menu = MenuScreen(ctx, lobby)
    if ctx.pop("open_dialog", None) == "rooms":     # kembali dari game lewat tombol Exit
        menu.dialog = "rooms"
    clock = pygame.time.Clock()
    try:
        pygame.key.set_repeat(400, 40)   # tahan Backspace di kolom nama room
    except Exception:
        pass

    while True:
        clock.tick(60)
        screen = pygame.display.get_surface() or screen
        screen = web_bridge.fit_screen(screen, ctx)
        ctx["WIDTH"], ctx["HEIGHT"] = screen.get_size()

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                lobby.leave()
                lobby.unwatch()
                ctx["state"] = "QUIT"
                return
            elif event.type == pygame.VIDEORESIZE:
                screen = web_bridge.handle_resize(event, ctx, screen)
            menu.handle_event(event)

        menu.update()
        menu.draw(screen)
        pygame.display.flip()

        if menu.pending_start:
            try:
                pygame.key.set_repeat()
            except Exception:
                pass
            await _begin_game(menu, ctx, lobby, ctx.get("username", username), user_id)
            return

        await asyncio.sleep(0)
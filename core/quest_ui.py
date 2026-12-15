"""
Tampilan & interaksi quest malam: quest bar (kiri, bisa dibuka/tutup), pengingat keluar rumah,
api unggun (gambar + bar persen melayang + panel info [I]), penanda titik quest, dan tombol kerja [F] (ditahan).

Ikon item memakai PNG di assets/quests/<jenis>.png bila ada (ganti dengan sprite Anda), kalau tidak
digambar lewat kode. Lihat assets/quests/README.txt.
"""
import math
import os
import time

import pygame

from . import menu_ui as ui
from . import quests as Q
from .play_ui import _metrics, wrap_text

ICON_COLORS = {
    "wood": (150, 100, 55), "twig": (120, 160, 70), "water": (90, 160, 235), "straw": (235, 205, 95),
    "flint": (170, 175, 190), "herb": (90, 210, 110), "amulet": (190, 120, 235), "lantern": (255, 175, 70),
    "mappiece": (225, 200, 150), "pouch": (170, 120, 80), "bonfire": (255, 130, 50),
}
HOLD_SFX = {"wood": "chop", "water": "splash", "twig": "rustle", "straw": "rustle", "herb": "rustle", "flint": "spark"}


def done_sfx(task):
    """Efek suara saat satu tugas selesai."""
    if task["what"] == "sabotage":
        return "sabotage"
    if task["what"] == "deliver":
        return "ignite" if "Nyalakan" in task["label"] else "deliver"
    if task["what"] == "get":
        return HOLD_SFX.get(task["pt_kind"], "pickup")
    return "pickup"


BONFIRE_SCALE = 2          # sama dengan MAP_SCALE peta


def _draw_icon(kind, size):
    s = pygame.Surface((size, size), pygame.SRCALPHA)
    c, h = ICON_COLORS.get(kind, (255, 255, 255)), size // 2
    pygame.draw.circle(s, (0, 0, 0, 170), (h, h), h)
    pygame.draw.circle(s, c, (h, h), h, 2)
    k = size / 24.0

    def P(x, y):
        return (int(x * k), int(y * k))
    if kind == "wood":
        pygame.draw.rect(s, c, (*P(6, 9), int(12 * k), int(6 * k)))
        pygame.draw.circle(s, (230, 190, 130), P(18, 12), max(2, int(3 * k)))
    elif kind == "twig":
        pygame.draw.line(s, c, P(6, 18), P(17, 6), 2)
        pygame.draw.line(s, c, P(11, 13), P(17, 15), 2)
        pygame.draw.line(s, c, P(9, 15), P(6, 8), 2)
    elif kind == "water":
        pygame.draw.polygon(s, c, [P(12, 4), P(17, 13), P(7, 13)])
        pygame.draw.circle(s, c, P(12, 14), max(3, int(5 * k)))
    elif kind == "straw":
        for dx in (-4, 0, 4):
            pygame.draw.line(s, c, P(12 + dx, 19), P(12 + dx * 2, 6), 2)
    elif kind == "flint":
        pygame.draw.polygon(s, c, [P(12, 4), P(19, 12), P(12, 20), P(5, 12)])
    elif kind == "herb":
        pygame.draw.ellipse(s, c, (*P(6, 6), int(12 * k), int(12 * k)))
        pygame.draw.line(s, (20, 80, 30), P(8, 16), P(16, 8), 2)
    elif kind == "amulet":
        pygame.draw.circle(s, c, P(12, 13), max(3, int(5 * k)), 2)
        pygame.draw.line(s, c, P(12, 8), P(12, 4), 2)
    elif kind == "lantern":
        pygame.draw.rect(s, c, (*P(8, 7), int(8 * k), int(11 * k)), 2)
        pygame.draw.rect(s, (255, 240, 150), (*P(10, 10), int(4 * k), int(5 * k)))
    elif kind == "mappiece":
        pygame.draw.polygon(s, c, [P(5, 7), P(12, 5), P(19, 8), P(18, 18), P(11, 19), P(6, 17)])
        pygame.draw.line(s, (120, 80, 40), P(8, 10), P(15, 14), 1)
    elif kind == "pouch":
        pygame.draw.circle(s, c, P(12, 14), max(4, int(6 * k)))
        pygame.draw.rect(s, (90, 60, 35), (*P(9, 6), int(6 * k), int(3 * k)))
    elif kind == "bonfire":
        pygame.draw.polygon(s, c, [P(12, 3), P(18, 14), P(14, 20), P(10, 20), P(6, 14)])
        pygame.draw.polygon(s, (255, 230, 120), [P(12, 10), P(15, 16), P(12, 20), P(9, 16)])
    return s


class QuestUI:
    def __init__(self, base_dir):
        self.base_dir = base_dir
        self.bar_open = False         # popup quest (Q); tertutup di awal
        self.info_open = False
        self.hold_t = 0.0
        self.target = None            # {"task", "pt", "pos"}: titik yang sedang dalam jangkauan
        self._lock = False            # tombol kerja harus dilepas dulu setelah satu tugas selesai
        self.near_bonfire = False
        self._icons = {}
        self._glow = {}
        self._frames = None
        self.toasts = []
        self.sfx = []                 # nama efek suara yang menunggu diputar layar game
        self._tick = 0.0

    # ------------------------------------------------------------ gambar bantu
    def icon(self, kind, size):
        key = (kind, size)
        img = self._icons.get(key)
        if img is None:
            path = os.path.join(self.base_dir, "assets", "quests", kind + ".png")
            img = None
            if os.path.exists(path):
                try:
                    img = pygame.transform.scale(pygame.image.load(path).convert_alpha(), (size, size))
                except Exception:
                    img = None
            self._icons[key] = img = img or _draw_icon(kind, size)
        return img

    def _load_frames(self):
        if self._frames is not None:
            return self._frames
        folder = os.path.join(self.base_dir, "assets", "maps", "tilesets")
        out = {"base": [], "fire": []}
        for key, name, h in (("base", "Bonfire_02-Sheet.png", 32), ("fire", "Fire_01-Sheet.png", 48)):
            try:
                sheet = pygame.image.load(os.path.join(folder, name)).convert_alpha()
                for i in range(sheet.get_width() // 32):
                    fr = sheet.subsurface((i * 32, 0, 32, h)).copy()
                    out[key].append(pygame.transform.scale(fr, (32 * BONFIRE_SCALE, h * BONFIRE_SCALE)))
            except Exception:
                pass
        self._frames = out
        return out

    def _glow_surf(self, r):
        g = self._glow.get(r)
        if g is None:
            g = pygame.Surface((r * 2, r * 2))
            for d in range(r, 0, -3):
                f = 1.0 - d / r
                v = int(150 * f * f)
                pygame.draw.circle(g, (v, int(v * 0.6), int(v * 0.2)), (r, r), d)
            self._glow.clear()
            self._glow[r] = g
        return g

    # ------------------------------------------------------------ dunia (koordinat kanvas dunia)
    def draw_bonfire(self, canvas, cam, pos, pct, lit, now, flame_only=False):
        """Api unggun di titik `pos` (kaki). Nyala bertahap menurut pct (0-100)."""
        fr = self._load_frames()
        x, y = pos[0] + cam[0], pos[1] + cam[1]
        i = int(now * 8) % 4
        if not flame_only and fr["base"]:
            b = fr["base"][i % len(fr["base"])]
            canvas.blit(b, (x - b.get_width() // 2, y - b.get_height() + 8))
        if pct > 0 and fr["fire"]:
            f = fr["fire"][i % len(fr["fire"])]
            k = 0.45 + 0.55 * pct / 100.0
            f = pygame.transform.scale(f, (int(f.get_width() * k), int(f.get_height() * k)))
            canvas.blit(f, (x - f.get_width() // 2, y - f.get_height() - 4))

    def draw_glow(self, canvas, cam, pos, pct):
        if pct <= 0:
            return
        r = int(36 + pct * 0.9)
        g = self._glow_surf(r)
        canvas.blit(g, (pos[0] + cam[0] - r, pos[1] + cam[1] - r - 10), special_flags=pygame.BLEND_RGB_ADD)

    def draw_world_bar(self, canvas, cam, pos, pct, font_surf_fn):
        """Bar persen melayang di atas api unggun."""
        w, h = 56, 7
        x, y = pos[0] + cam[0] - w // 2, pos[1] + cam[1] - 96
        pygame.draw.rect(canvas, (0, 0, 0), (x - 1, y - 1, w + 2, h + 2))
        pygame.draw.rect(canvas, (60, 40, 30), (x, y, w, h))
        pygame.draw.rect(canvas, (255, 170, 50), (x, y, int(w * pct / 100.0), h))
        t = font_surf_fn("%d%%" % pct)
        canvas.blit(t, (x + w // 2 - t.get_width() // 2, y - t.get_height() - 1))

    def draw_markers(self, canvas, cam, points, tasks, now):
        """Ikon di titik quest yang relevan bagi pemain (melayang naik-turun)."""
        seen = set()
        for t in tasks:
            kind = t["pt_kind"]
            if kind in seen:
                continue
            seen.add(kind)
            skip = set(t.get("skip") or ())
            blocked = bool(t.get("blocked"))
            for i, (px, py) in enumerate(points.get(kind, ())):
                if "%s:%d" % (kind, i) in skip or kind == "bonfire":
                    continue
                bob = int(math.sin(now * 3 + i) * 2)
                ic = self.icon(kind, 20)
                canvas.blit(ic, (px + cam[0] - 10, py + cam[1] - 30 + bob))

    # ------------------------------------------------------------ interaksi
    def update(self, flow, me, points, foot, dt, work_down, can_work):
        """Hitung target kerja terdekat & kemajuan tahan tombol. Return list pesan toast."""
        msgs = []
        self.target = None
        self.near_bonfire = False
        if not flow or not flow.quest_ui_on():
            self.hold_t, self._lock = 0.0, False
            return msgs
        fx, fy = foot
        bf = Q.nearest_point(points, "bonfire", fx, fy, Q.INTERACT_RANGE * 1.8)
        self.near_bonfire = bf is not None
        best, best_d = None, 1e12
        if can_work:
            tasks = flow.quests.my_tasks(me) if flow.has_quests() else []
            if flow.can_sabotage():
                tasks = tasks + [flow.quests.sab_task(flow.clock())]
            for task in tasks:
                rng = Q.INTERACT_RANGE * (1.5 if task["pt_kind"] == "bonfire" else 1.0)
                hit = Q.nearest_point(points, task["pt_kind"], fx, fy, rng, skip=set(task.get("skip") or ()))
                if hit is None:
                    continue
                d = (hit[1][0] - fx) ** 2 + (hit[1][1] - fy) ** 2 + (10 ** 7 if task["blocked"] else 0)    # yang bisa dikerjakan didahulukan
                if d < best_d:
                    best, best_d = {"task": task, "pt": hit[0], "pos": hit[1]}, d
        self.target = best
        if best is None or not work_down:
            self.hold_t = 0.0
            if not work_down:
                self._lock = False
            return msgs
        task = best["task"]
        if self._lock:
            return msgs
        if task["blocked"]:
            self.hold_t = 0.0
            if not self.toasts or time.time() > self.toasts[-1][1]:
                msgs.append(task["blocked"])
                self.toasts.append((task["blocked"], time.time() + 2.0))
            return msgs
        self.hold_t += dt
        self._tick -= dt
        if self._tick <= 0 and task["pt_kind"] in ("wood", "water", "twig", "straw", "herb", "flint"):
            self._tick = 0.55 if task["pt_kind"] == "wood" else 0.8
            self.sfx.append(HOLD_SFX.get(task["pt_kind"], "rustle"))        # bunyi selama menahan tombol kerja
        if self.hold_t >= task["hold"]:
            self.hold_t = 0.0
            self._lock = True
            self.sfx.append(done_sfx(task))
            flow.quest_act(task["what"], task["key"], best["pt"])
            msgs.append("Sabotase dilakukan." if task["what"] == "sabotage" else "%s: selesai." % task["label"])
        return msgs

    # ------------------------------------------------------------ HUD
    @property
    def modal(self):
        """Ada popup (quest / info api) yang terbuka: input permainan dikunci."""
        return self.bar_open or self.info_open

    def close_all(self):
        self.bar_open = self.info_open = False

    def toggle_bar(self):
        self.bar_open = not self.bar_open

    def _panel(self, screen, rect, px, border=(90, 90, 90), alpha=185):
        bg = pygame.Surface(rect.size, pygame.SRCALPHA)
        bg.fill((0, 0, 0, alpha))
        screen.blit(bg, rect.topleft)
        pygame.draw.rect(screen, border, rect, 2)

    def draw_bar(self, screen, flow, me, touch):
        """Daftar quest: popup di tengah (tombol Q), seperti menu burger. Tertutup: hanya chip kecil di kiri."""
        if not flow or not flow.quest_ui_on():
            return None
        W, H = screen.get_size()
        u, k, ks, px = _metrics(W, H)
        qs = flow.quests
        x, y = int(12 * u), int((176 if touch else 82) * u)
        if not self.bar_open:
            if touch:
                return None                           # di HP tombol Q yang membukanya
            s = ui.text_surf("Quest [Q]", ks, ui.GOLD, ui.SHADOW)
            r = s.get_rect().inflate(px * 6, px * 4)
            r.topleft = (x, y)
            self._panel(screen, r, px)
            screen.blit(s, s.get_rect(center=r.center))
            return r
        w = min(W - int(24 * u), int(280 * u))
        lines = []            # (teks, warna, skala)
        pct = qs.percent()
        lines.append((("API UNGGUN" if flow.can_sabotage() else "QUEST MALAM") + ("" if touch else "  [Q] tutup"), ui.GOLD, ks))
        lines.append(("Api unggun: %d%%" % pct, (255, 190, 90) if not qs.lit() else ui.GREEN, ks))
        if flow.can_sabotage():
            st, sec = qs.sab_state(flow.clock())
            lines.append(("Sabotase: %d/%d" % (qs.sab_n, Q.SAB_MAX), ui.GRAY, ks))
            lines.append(({"ok": "Siap: tahan [F] di api unggun", "cooldown": "Jeda %d dtk" % sec,
                           "empty": "Belum ada bahan di api", "used": "Jatah habis"}[st],
                          ui.GREEN if st == "ok" else ui.YELLOW, ks))
        mine = qs.my_items(me)
        if mine:
            lines.append(("Utama (untuk tim):", ui.GRAY, ks))
            lines.append(("Setiap setoran menambah api unggun dan memperluas pandangan semua warga. Air, kayu, ranting, "
                          "jerami = bahan api; batu api menyalakannya.", ui.GRAY, ks))
            for i in mine:
                it = qs.items[i]
                info = Q.PART[it["k"]]
                if it["done"]:
                    lines.append(("[x] %s disetor" % info["name"], ui.GREEN, ks))
                elif it["got"]:
                    lines.append(("[ ] Nyalakan api unggun" if it["k"] == "flint" else
                                  "[ ] Setor %s ke api" % info["name"].lower(), ui.YELLOW, ks))
                else:
                    lines.append(("[ ] %s" % info["task"], ui.WHITE, ks))
        sd = qs.side.get(str(me))
        if sd:
            info = Q.SIDE[sd["t"]]
            lines.append(("Sampingan (untukmu):", ui.GRAY, ks))
            if sd["done"]:
                lines.append(("[x] %s" % info["name"], ui.GREEN, ks))
                lines.append(("Aktif: %s" % info["reward"], ui.GREEN, ks))
                lines.append((info["desc"], ui.GRAY, ks))
            else:
                lines.append(("[ ] %s %d/%d" % (info["name"], Q.QuestState.side_n(sd), info["need"]), ui.WHITE, ks))
                lines.append(("Hadiah: %s" % info["reward"], (150, 190, 255), ks))
                lines.append((info["desc"], ui.GRAY, ks))
        pad, lh = int(8 * u), ui.text_h(ks) + int(4 * u)
        wrapped = []
        for text, col, sc in lines:
            for part in wrap_text(text, sc, w - pad * 2):
                wrapped.append((part, col, sc))
        r = pygame.Rect(0, 0, w, len(wrapped) * lh + pad * 2 + int(8 * u))
        r.center = (W // 2, H // 2)
        ui.draw_dim(screen, 140)
        self._panel(screen, r, px, (150, 120, 60), 235)
        yy = r.y + pad
        for text, col, sc in wrapped:
            screen.blit(ui.text_surf(text, sc, col, ui.SHADOW), (r.x + pad, yy))
            yy += lh
        # bar persen kecil
        bar = pygame.Rect(r.x + pad, r.bottom - int(5 * u) - pad // 2, r.w - pad * 2, int(4 * u))
        pygame.draw.rect(screen, (60, 40, 30), bar)
        pygame.draw.rect(screen, (255, 170, 50), (bar.x, bar.y, int(bar.w * pct / 100.0), bar.h))
        return r

    def draw_reminder(self, screen, flow, me):
        """Pengingat berkedip (kanan atas) saat malam dan pemain masih di dalam rumah."""
        if not flow or not flow.has_quests() or flow.quests.main_done(me):
            return
        W, H = screen.get_size()
        u, k, ks, px = _metrics(W, H)
        if (pygame.time.get_ticks() // 500) % 2 == 0:
            col, brd = ui.YELLOW, (230, 180, 60)
        else:
            col, brd = ui.WHITE, (150, 150, 150)
        text = "Keluar rumah! Selesaikan quest untuk menyalakan api unggun dan dapatkan hadiahmu."
        w = int(250 * u)
        lines = wrap_text(text, ks, w - int(16 * u))
        lh = ui.text_h(ks) + int(4 * u)
        r = pygame.Rect(0, 0, w, len(lines) * lh + int(14 * u))
        r.topright = (W - int(12 * u), int(62 * u))
        self._panel(screen, r, px, brd, 215)
        for i, ln in enumerate(lines):
            screen.blit(ui.text_surf(ln, ks, col, ui.SHADOW), (r.x + int(8 * u), r.y + int(7 * u) + i * lh))

    def draw_prompt(self, screen, touch):
        """Petunjuk kerja di bawah layar: nama tugas + bar tahan tombol."""
        t = self.target
        if not t:
            return
        W, H = screen.get_size()
        u, k, ks, px = _metrics(W, H)
        task = t["task"]
        key = "Kerja" if touch else "[F]"
        label = "%s %s" % (key, task["label"])
        if task["blocked"]:
            label = task["blocked"]
        s = ui.text_surf(ui.clip_text(label, ks, W - int(40 * u)), ks, ui.WHITE, ui.SHADOW)
        r = s.get_rect().inflate(px * 6, px * 4)
        r.midbottom = (W // 2, H - int(66 * u))
        self._panel(screen, r, px)
        screen.blit(s, s.get_rect(center=r.center))
        if self.hold_t > 0:
            bw = r.w
            bar = pygame.Rect(r.x, r.bottom + int(3 * u), bw, int(6 * u))
            pygame.draw.rect(screen, (0, 0, 0), bar.inflate(2, 2))
            pygame.draw.rect(screen, (90, 230, 120), (bar.x, bar.y, int(bar.w * min(1.0, self.hold_t / task["hold"])), bar.h))

    def draw_near_hint(self, screen, touch):
        if not self.near_bonfire or self.info_open:
            return
        W, H = screen.get_size()
        u, k, ks, px = _metrics(W, H)
        s = ui.text_surf("Api unggun: tekan %s untuk info" % ("tombol i" if touch else "[I]"), ks, ui.WHITE, ui.SHADOW)
        r = s.get_rect().inflate(px * 6, px * 4)
        r.midbottom = (W // 2, H - int(110 * u))
        self._panel(screen, r, px)
        screen.blit(s, s.get_rect(center=r.center))

    def draw_info(self, screen, flow):
        """Panel informasi api unggun (tekan I / Esc untuk menutup)."""
        if not self.info_open or not flow:
            return
        W, H = screen.get_size()
        u, k, ks, px = _metrics(W, H)
        qs = flow.quests
        ui.draw_dim(screen, 140)
        w = min(W - int(24 * u), int(330 * u))
        rows = qs.bonfire_lines()
        lh = ui.text_h(ks) + int(8 * u)
        h = int(120 * u) + len(rows) * lh + lh * 2
        r = pygame.Rect(0, 0, w, h)
        r.center = (W // 2, H // 2)
        self._panel(screen, r, px, (230, 170, 70), 235)
        ui.draw_text(screen, "API UNGGUN", k, ui.GOLD, (r.centerx, r.y + int(18 * u)), "center")
        pct = qs.percent()
        bar = pygame.Rect(r.x + int(18 * u), r.y + int(46 * u), r.w - int(36 * u), int(16 * u))
        pygame.draw.rect(screen, (0, 0, 0), bar.inflate(4, 4))
        pygame.draw.rect(screen, (60, 40, 30), bar)
        pygame.draw.rect(screen, (255, 170, 50) if not qs.lit() else (110, 230, 120), (bar.x, bar.y, int(bar.w * pct / 100.0), bar.h))
        ui.draw_text(screen, "%d%%" % pct, ks, ui.WHITE, bar.center, "center")
        y = bar.bottom + int(14 * u)
        for name, st in rows:
            col = {"Sudah": ui.GREEN, "Dibawa": ui.YELLOW}.get(st, ui.GRAY)
            screen.blit(ui.text_surf(name, ks, ui.WHITE, ui.SHADOW), (r.x + int(22 * u), y))
            sv = ui.text_surf(st, ks, col, ui.SHADOW)
            screen.blit(sv, (r.right - int(22 * u) - sv.get_width(), y))
            y += lh
        note = "Api hanya bisa dinyalakan setelah %d bahan lain disetor. Tiap bahan memperluas pandangan warga." % Q.IGNITE_NEEDS
        for ln in wrap_text(note, ks, r.w - int(36 * u)):
            screen.blit(ui.text_surf(ln, ks, ui.GRAY, ui.SHADOW), (r.x + int(18 * u), y + int(4 * u)))
            y += ui.text_h(ks) + int(3 * u)
        ui.draw_text(screen, "[I] / [Esc] tutup", ks, ui.GRAY, (r.centerx, r.bottom - int(14 * u)), "center")

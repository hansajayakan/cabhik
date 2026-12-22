"""
UI untuk layar permainan:
  * DialogBox  : dialog bergaya RPG 2D (teks berjalan huruf demi huruf)
  * GameMenu   : tombol hamburger + dialog "Menu Game" (Settings, Exit)
  * PlayHUD    : gabungan keduanya + badge peran di pojok kiri atas

Semua digambar lewat kode (memakai core/menu_ui.py), tanpa aset tambahan.
"""
import time

import pygame

from . import menu_ui as ui
from . import roles as R


class NoKeys:
    """Pengganti pygame.key.get_pressed() saat input dikunci (dialog/menu terbuka).
    Player.move() tetap dipanggil supaya heartbeat jaringan jalan terus."""

    def __getitem__(self, _key):
        return False


# Isi prolog. Tambah tuple baru untuk menambah dialog berikutnya.
PROLOGUE = [
    ("Pak Kades", "Selamat pagi para warga! Mari kita jaga ketertiban dan selesaikan pekerjaan hari ini dengan baik."),
]

TEXT_DARK = (52, 36, 22)
PAPER = (250, 240, 214)


def _metrics(W, H):
    u = max(0.75, min(2.0, min(W / 800.0, H / 600.0)))
    k = max(1, round(u * 2))
    ks = max(1, k - 1)
    px = max(2, k + 1)
    return u, k, ks, px


def wrap_text(text, scale, max_w):
    lines, cur = [], ""
    for word in text.split(" "):
        trial = word if not cur else cur + " " + word
        if cur and ui.text_width(trial, scale) > max_w:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


# ======================================================================
# Dialog teks berjalan
# ======================================================================
class DialogBox:
    def __init__(self, lines, cps=32):
        self.lines = list(lines)
        self.cps = cps              # karakter per detik
        self.idx = 0
        self.t0 = time.time()
        self.reveal_all = False

    @property
    def active(self):
        return self.idx < len(self.lines)

    def start(self):
        self.idx = 0
        self.t0 = time.time()
        self.reveal_all = False

    def _chars(self):
        if self.reveal_all:
            return 10 ** 9
        return int((time.time() - self.t0) * self.cps)

    def handle_event(self, ev):
        """Klik kiri / Spasi / Enter: tampilkan semua teks, lalu lanjut ke dialog berikutnya."""
        if not self.active:
            return False
        pressed = (ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1) or (
            ev.type == pygame.KEYDOWN and ev.key in (pygame.K_SPACE, pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_z))
        if not pressed:
            return False
        text = self.lines[self.idx][1]
        if self._chars() < len(text):
            self.reveal_all = True
        else:
            self.idx += 1
            self.t0 = time.time()
            self.reveal_all = False
        return True

    def draw(self, screen):
        if not self.active:
            return
        W, H = screen.get_size()
        u, k, ks, px = _metrics(W, H)
        speaker, text = self.lines[self.idx]
        th = ui.text_h(k)
        mg, pad, gap = int(18 * u), int(18 * u), int(8 * u)

        bw = min(W - 2 * mg, int(900 * u))
        text_w = bw - px * 2 - pad * 2
        wrapped = wrap_text(text, k, text_w)
        n = max(2, len(wrapped))
        bh = pad * 2 + th * n + gap * (n - 1)

        box = pygame.Rect(0, 0, bw, bh)
        box.midbottom = (W // 2, H - mg)
        pygame.draw.rect(screen, ui.OUTLINE, box)
        inner = box.inflate(-px * 2, -px * 2)
        pygame.draw.rect(screen, PAPER, inner)
        pygame.draw.rect(screen, ui.WOOD, inner, px)

        shown = self._chars()
        offset = 0
        y = box.y + pad
        for line in wrapped:
            part = line[:max(0, shown - offset)]
            if part:
                screen.blit(ui.text_surf(part, k, TEXT_DARK), (inner.x + px + pad, y))
            offset += len(line) + 1
            y += th + gap

        # papan nama pembicara (menempel di atas kiri kotak)
        name = ui.text_surf(speaker, k, ui.GOLD, ui.GOLD_SH)
        plate = pygame.Rect(0, 0, name.get_width() + px * 6, th + px * 4)
        plate.bottomleft = (box.x + pad, box.y + px)
        pygame.draw.rect(screen, ui.OUTLINE, plate)
        pygame.draw.rect(screen, ui.WOOD, plate.inflate(-px * 2, -px * 2))
        screen.blit(name, name.get_rect(center=plate.center))

        # panah "lanjut" berkedip setelah teks selesai
        if shown >= len(text) and (pygame.time.get_ticks() // 400) % 2 == 0:
            s = int(12 * u)
            ax, ay = inner.right - px - pad - s, inner.bottom - px - pad // 2 - s
            pygame.draw.polygon(screen, ui.OUTLINE, [(ax, ay), (ax + s, ay), (ax + s // 2, ay + int(s * 0.8))])


# ======================================================================
# Hamburger menu + dialog menu game
# ======================================================================
class GameMenu:
    BASE_ITEMS = [("resume", "Kembali ke Game"), ("settings", "Settings"), ("exit", "Exit")]

    @property
    def ITEMS(self):
        items = list(self.BASE_ITEMS)
        if self.sound_cb:
            items.insert(1, ("sound", self.sound_label()))
        if self.full_cb:
            items.insert(len(items) - 1, ("full", "Layar penuh / tab baru"))
        return items

    def __init__(self):
        self.open = False
        self.btn = pygame.Rect(0, 0, 0, 0)
        self.skip_btn = pygame.Rect(0, 0, 0, 0)
        self.panel = pygame.Rect(0, 0, 0, 0)
        self.buttons = {}
        self.m = (1.0, 2, 1, 3)
        self.toast = ("", 0.0)
        self.quality_cb = None        # dipasang layar game: ganti kualitas grafis, return label sekarang
        self.quality_label = lambda: "Settings"
        self.skip_ok = None           # () -> bool: tampilkan item "Usul percepat voting"
        self.skip_cb = None
        self.skip_text = lambda: "Percepat Voting"
        self.full_cb = None           # layar penuh / buka di tab baru (web)
        self.sound_cb = None          # ganti nyala/mati suara; sound_label() -> teks
        self.sound_label = lambda: "Suara"
        self.exit_armed = 0.0         # Exit butuh dua klik (konfirmasi) supaya tidak keluar tak sengaja

    def say(self, text, seconds=2.2):
        self.toast = (text, time.time() + seconds)

    def _layout(self, W, H):
        u, k, ks, px = self.m = _metrics(W, H)
        mg, s = int(12 * u), int(40 * u)
        self.btn = pygame.Rect(W - mg - s, mg, s, s)
        sw = int(176 * u)
        self.skip_btn = pygame.Rect(W - mg - sw, mg + s + int(8 * u), sw, int(34 * u))

        th = ui.text_h(k)
        pw = min(W - 2 * mg, int(380 * u))
        bh, gap, head = int(40 * u), int(12 * u), th + int(34 * u)
        n = len(self.ITEMS)
        ph = head + n * bh + (n - 1) * gap + int(24 * u)
        self.panel = pygame.Rect(0, 0, pw, ph)
        self.panel.center = (W // 2, H // 2)

        self.buttons = {}
        y = self.panel.y + head
        bw = pw - int(48 * u)
        for name, _label in self.ITEMS:
            r = pygame.Rect(0, 0, bw, bh)
            r.midtop = (self.panel.centerx, y)
            self.buttons[name] = r
            y += bh + gap

    def handle_event(self, ev, size):
        """Return (consumed, action). action = "exit" kalau pemain menekan Exit."""
        self._layout(*size)
        if ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE:
            self.open = not self.open
            return True, None
        if ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
            if self.btn.collidepoint(ev.pos):
                self.open = not self.open
                return True, None
            if not self.open and self.skip_ok and self.skip_ok() and self.skip_btn.collidepoint(ev.pos):
                if self.skip_cb:
                    self.skip_cb()
                return True, None
            if self.open:
                for name, rect in self.buttons.items():
                    if rect.collidepoint(ev.pos):
                        if name == "resume":
                            self.open = False
                        elif name == "skip":
                            self.open = False
                            if self.skip_cb:
                                self.skip_cb()
                        elif name == "full":
                            self.open = False
                            if self.full_cb:
                                self.full_cb()
                        elif name == "sound":
                            if self.sound_cb:
                                self.say(self.sound_cb(), 2.0)
                        elif name == "settings":
                            if self.quality_cb:
                                self.say(self.quality_cb(), 2.5)
                            else:
                                self.say("Settings belum tersedia (segera hadir).")
                        elif name == "exit":
                            if time.time() < self.exit_armed:
                                self.open = False
                                self.exit_armed = 0.0
                                return True, "exit"
                            self.exit_armed = time.time() + 3.0
                            self.say("Klik Exit sekali lagi untuk keluar dari game.", 3.0)
                        return True, None
                if not self.panel.collidepoint(ev.pos):
                    self.open = False        # klik di luar dialog = tutup
                return True, None
        return self.open, None               # saat menu terbuka, semua input ditelan

    def draw(self, screen):
        W, H = screen.get_size()
        self._layout(W, H)
        u, k, ks, px = self.m
        mouse = pygame.mouse.get_pos()

        # tombol hamburger
        ui.draw_mc_button(screen, self.btn, "", k, hover=self.btn.collidepoint(mouse))
        bar_w, bar_h = int(self.btn.w * 0.5), max(2, self.btn.h // 10)
        total = bar_h * 5
        y = self.btn.centery - total // 2
        for i in range(3):
            r = pygame.Rect(0, 0, bar_w, bar_h)
            r.centerx = self.btn.centerx
            r.y = y + i * bar_h * 2
            pygame.draw.rect(screen, ui.WHITE, r)

        if not self.open and self.skip_ok and self.skip_ok():
            ui.draw_mc_button(screen, self.skip_btn, self.skip_text(), ks, hover=self.skip_btn.collidepoint(mouse))

        if self.open:
            ui.draw_dim(screen, 150)
            p = self.panel
            pygame.draw.rect(screen, (0, 0, 0), p.inflate(px * 2, px * 2))
            screen.blit(ui.dirt_surface(p.w, p.h, (64, 48, 40), max(4, px * 2)), p.topleft)
            pygame.draw.rect(screen, (96, 76, 62), p, px)
            ui.draw_text(screen, "Menu Game", k, ui.WHITE, (p.centerx, p.y + int(26 * u)), "center")
            for name, label in self.ITEMS:
                r = self.buttons[name]
                if name == "exit" and time.time() < self.exit_armed:
                    label = "Yakin keluar?"
                elif name == "settings":
                    label = self.quality_label()
                elif name == "sound":
                    label = self.sound_label()
                ui.draw_mc_button(screen, r, label, k, hover=r.collidepoint(mouse))

        text, until = self.toast
        if text and time.time() < until:
            surf = ui.text_surf(text, k, ui.YELLOW, ui.SHADOW)
            box = surf.get_rect().inflate(px * 8, px * 5)
            box.midtop = (W // 2, int(12 * u))
            pygame.draw.rect(screen, (0, 0, 0), box)
            pygame.draw.rect(screen, (90, 90, 90), box, 2)
            screen.blit(surf, surf.get_rect(center=box.center))


# ======================================================================
# Gabungan
# ======================================================================
class PlayHUD:
    def __init__(self, role):
        self.role = role
        self.dialog = DialogBox(PROLOGUE)
        self.menu = GameMenu()

    def say(self, lines):
        """Tampilkan dialog: lines = [(pembicara, teks), ...]. Bila masih ada dialog yang tampil, baris baru
        DIANTREKAN di belakangnya (tidak menimpa), jadi mis. hasil voting lalu pengantar malam terbaca semua."""
        if self.dialog.active:
            self.dialog.lines.extend(lines)
            return
        self.dialog = DialogBox(lines)
        self.dialog.start()

    def begin(self):
        """Panggil sekali saat game siap (peta sudah dimuat): mulai prolog."""
        self.dialog.start()

    @property
    def blocking(self):
        """True kalau gerak pemain harus dikunci (prolog tampil / menu terbuka)."""
        return self.menu.open or self.dialog.active

    badge_hidden = False                 # tetap tersimpan selama sesi (tidak reset tiap pindah layar)

    def _badge_layout(self, W, H):
        u, k, ks, px = _metrics(W, H)
        pad = int(8 * u)
        info = R.ROLES.get(self.role, R.ROLES["villager"])
        label = ui.text_surf("Peran" if not PlayHUD.badge_hidden else "Peran: tampilkan", ks, ui.GRAY, ui.SHADOW)
        name = ui.text_surf(info["name"], k, info["color"], ui.SHADOW)
        if PlayHUD.badge_hidden:
            box = pygame.Rect(int(12 * u), int(12 * u), label.get_width() + pad * 2, label.get_height() + pad * 2)
        else:
            tip = ui.text_surf("sembunyikan", ks, ui.GRAY, ui.SHADOW)
            box = pygame.Rect(int(12 * u), int(12 * u),
                              max(label.get_width() + tip.get_width() + pad * 3, name.get_width() + pad * 2),
                              label.get_height() + name.get_height() + pad * 2)
        return box, label, name, pad

    def handle_event(self, ev, size):
        """Return "exit" kalau pemain memilih Exit, selain itu None."""
        # tombol hide/unhide badge peran: klik kotaknya, atau tekan H
        if not self.menu.open and not self.dialog.active:
            toggle = False
            if ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
                toggle = self._badge_layout(*size)[0].collidepoint(ev.pos)
            elif ev.type == pygame.KEYDOWN and ev.key == pygame.K_h:
                toggle = True
            if toggle:
                PlayHUD.badge_hidden = not PlayHUD.badge_hidden
                return None
        consumed, action = self.menu.handle_event(ev, size)
        if action:
            return action
        if not consumed:
            self.dialog.handle_event(ev)
        return None

    def _draw_badge(self, screen):
        W, H = screen.get_size()
        box, label, name, pad = self._badge_layout(W, H)
        pygame.draw.rect(screen, (0, 0, 0), box)
        pygame.draw.rect(screen, (90, 90, 90), box, 2)
        screen.blit(label, (box.x + pad, box.y + pad))
        if not PlayHUD.badge_hidden:
            u, k, ks, px = _metrics(W, H)
            tip = ui.text_surf("sembunyikan", ks, (120, 120, 120), ui.SHADOW)
            screen.blit(tip, (box.right - pad - tip.get_width(), box.y + pad))
            screen.blit(name, (box.x + pad, box.y + pad + label.get_height()))

    def draw(self, screen):
        self._draw_badge(screen)
        self.menu.draw(screen)          # tombol hamburger + menu game (sebelumnya tidak pernah digambar -> tombol Exit hilang)
        self.dialog.draw(screen)

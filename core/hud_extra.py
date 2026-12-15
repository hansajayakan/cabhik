"""
HUD tambahan di layar permainan: minimap (pojok kiri-bawah) dan chat room (siang & voting).
Semua digambar lewat kode, memakai helper di core/menu_ui.py.
"""
import time

import pygame

from . import menu_ui as ui
from .play_ui import _metrics

CHAT_MAX_LEN = 80
CHAT_MIN_GAP = 0.7        # detik antar pesan (anti-spam)
CHAT_SHOW_FOR = 12.0      # detik pesan terakhir tetap tampil bila kotak chat tidak sedang dibuka


# ======================================================================
# Minimap
# ======================================================================
class Minimap:
    """Gambar peta desa dirender SEKALI (diperkecil), lalu tiap frame hanya menempel + titik penanda."""
    BASE = 256

    def __init__(self, game_map):
        self.map_w, self.map_h = game_map.width, game_map.height
        self.visible = True
        self.touch = False          # mode sentuh: minimap pindah ke kanan-atas (kiri-bawah dipakai joystick)
        full = pygame.Surface((self.map_w, self.map_h))
        full.fill((30, 30, 30))
        whole = pygame.Rect(0, 0, self.map_w, self.map_h)
        for key in ("below", "same", "above"):
            game_map.draw(key, full, whole)
        k = self.BASE / max(self.map_w, self.map_h)
        self.base = pygame.transform.smoothscale(full, (max(1, int(self.map_w * k)), max(1, int(self.map_h * k))))
        del full
        self._scaled = {}

    def _image(self, side):
        img = self._scaled.get(side)
        if img is None:
            self._scaled.clear()
            k = side / max(self.map_w, self.map_h)
            img = self._scaled[side] = pygame.transform.smoothscale(
                self.base, (max(1, int(self.map_w * k)), max(1, int(self.map_h * k))))
        return img

    def rect(self, screen):
        W, H = screen.get_size()
        u = _metrics(W, H)[0]
        side = int(150 * u)
        k = side / max(self.map_w, self.map_h)
        w, h = max(1, int(self.map_w * k)), max(1, int(self.map_h * k))
        if self.touch:
            return pygame.Rect(W - w - int(12 * u), int(64 * u), w, h)
        return pygame.Rect(int(12 * u), H - h - int(12 * u), w, h)

    def draw(self, screen, view, me, my_door, others, night, marks=()):
        """view = Rect dunia yang terlihat; me = (x, y) kaki pemain; my_door = (x, y) atau None;
        others = [(x, y)] titik pemain lain (sudah disaring aturan siapa boleh dilihat)."""
        if not self.visible:
            return None
        W, H = screen.get_size()
        u, k, ks, px = _metrics(W, H)
        r = self.rect(screen)
        img = self._image(max(r.w, r.h))
        pygame.draw.rect(screen, (0, 0, 0), r.inflate(px * 2, px * 2))
        screen.blit(img, r.topleft)
        if night:
            dim = pygame.Surface(r.size)
            dim.fill((90, 100, 160))
            screen.blit(dim, r.topleft, special_flags=pygame.BLEND_MULT)
        pygame.draw.rect(screen, (150, 150, 150), r.inflate(px * 2, px * 2), 2)

        sx, sy = r.w / self.map_w, r.h / self.map_h

        def pt(p):
            return r.x + int(p[0] * sx), r.y + int(p[1] * sy)

        vw = pygame.Rect(r.x + int(view.x * sx), r.y + int(view.y * sy), max(2, int(view.w * sx)), max(2, int(view.h * sy)))
        screen.set_clip(r)
        pygame.draw.rect(screen, (255, 255, 255), vw, 1)           # area yang sedang terlihat di layar
        if my_door:
            x, y = pt(my_door)
            pygame.draw.rect(screen, (255, 215, 80), (x - 2, y - 2, 5, 5))
            pygame.draw.rect(screen, (0, 0, 0), (x - 2, y - 2, 5, 5), 1)
        for mx, my, col in marks:                                    # titik quest (hadiah "peta")
            x, y = pt((mx, my))
            pygame.draw.rect(screen, (0, 0, 0), (x - 3, y - 3, 7, 7))
            pygame.draw.rect(screen, col, (x - 2, y - 2, 5, 5))
        for o in others:
            x, y = pt(o)
            pygame.draw.circle(screen, (0, 0, 0), (x, y), 3)
            pygame.draw.circle(screen, (235, 235, 235), (x, y), 2)
        x, y = pt(me)
        pygame.draw.circle(screen, (0, 0, 0), (x, y), 4)
        pygame.draw.circle(screen, (110, 255, 120), (x, y), 3)
        screen.set_clip(None)
        lbl = ui.text_surf("M", ks, ui.GRAY, ui.SHADOW)
        screen.blit(lbl, (r.right - lbl.get_width() - 2, r.y + 1))
        return r


# ======================================================================
# Chat room
# ======================================================================
class ChatBox:
    def __init__(self):
        self.msgs = []          # (nama, teks, hantu, waktu)
        self.open = False
        self.buf = ""
        self.last_sent = 0.0

    def clear(self):
        self.msgs.clear()
        self.open = False
        self.buf = ""

    def add(self, name, text, ghost=False):
        self.msgs.append((str(name), str(text)[:CHAT_MAX_LEN], bool(ghost), time.time()))
        del self.msgs[:-30]

    def start(self):
        self.open, self.buf = True, ""

    def handle_event(self, ev):
        """Saat kotak terbuka semua tombol ditelan. Return teks bila pemain menekan Enter (bisa kosong),
        None bila belum. Esc = batal."""
        if ev.type != pygame.KEYDOWN:
            return None
        if ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            text, self.open, self.buf = self.buf.strip(), False, ""
            return text
        if ev.key == pygame.K_ESCAPE:
            self.open, self.buf = False, ""
        elif ev.key == pygame.K_BACKSPACE:
            self.buf = self.buf[:-1]
        else:
            ch = ev.unicode
            if ch and 32 <= ord(ch[0]) < 127 and len(self.buf) < CHAT_MAX_LEN:
                self.buf += ch[0]
        return None

    def can_send(self):
        return time.time() - self.last_sent >= CHAT_MIN_GAP

    def draw(self, screen, bottom, ghost_view):
        """Gambar log + baris input, rata kiri, dengan dasar kotak di y=`bottom`."""
        W, H = screen.get_size()
        u, k, ks, px = _metrics(W, H)
        now = time.time()
        recent = [m for m in self.msgs if (ghost_view or not m[2]) and (self.open or now - m[3] < CHAT_SHOW_FOR)]
        recent = recent[-7:]
        if not recent and not self.open:
            return
        bw = min(W - int(24 * u), int(340 * u))
        lh = ui.text_h(ks) + int(4 * u)
        rows = len(recent) + (1 if self.open else 0)
        bh = rows * lh + int(10 * u)
        box = pygame.Rect(int(12 * u), bottom - bh, bw, bh)
        bg = pygame.Surface(box.size, pygame.SRCALPHA)
        bg.fill((0, 0, 0, 170))
        screen.blit(bg, box.topleft)
        y = box.y + int(5 * u)
        for name, text, g, _t in recent:
            tag = "[Hantu] " if g else ""
            line = ui.clip_text("%s%s: %s" % (tag, name, text), ks, box.w - int(12 * u))
            col = (150, 190, 255) if g else ui.WHITE
            screen.blit(ui.text_surf(line, ks, col, ui.SHADOW), (box.x + int(6 * u), y))
            y += lh
        if self.open:
            caret = "_" if (pygame.time.get_ticks() // 400) % 2 == 0 else " "
            line = ui.clip_text("> " + self.buf + caret, ks, box.w - int(12 * u))
            screen.blit(ui.text_surf(line, ks, ui.YELLOW, ui.SHADOW), (box.x + int(6 * u), y))
        pygame.draw.rect(screen, (90, 90, 90), box, 2)
"""
Panel developer (khusus roles.DEBUG_MODE = True). Buka/tutup dengan F7.

Isi panel:
  * lompat langsung ke Pagi/Siang, Voting, atau Malam
  * tambah / kurangi sisa waktu fase yang sedang berjalan
  * jeda / lanjutkan jam
  * buka serangan sekarang (lewati jendela Hansip di awal malam), ulang malam, fase berikutnya
  * atur durasi siang / voting / malam (berlaku untuk fase berikutnya)

Pemain bukan host juga bisa memakai panel: perintahnya dikirim ke host (lihat GameFlow.debug_cmd).
Tombol bisa diklik/disentuh; saat panel terbuka angka 1-9 juga jadi pintasan.
"""
import pygame

from . import menu_ui as ui
from . import gameflow as gf
from .play_ui import _metrics

BG = (12, 12, 18)
BORDER = (255, 90, 90)
BTN = (40, 40, 56)
BTN_ON = (120, 50, 50)
DIM = (170, 170, 170)

# (tombol pintasan, label, perintah, argumen)
ACTIONS = [
    [(pygame.K_1, "1 Pagi", "goto", "day"), (pygame.K_2, "2 Voting", "goto", "vote"),
     (pygame.K_3, "3 Malam", "goto", "night")],
    [(pygame.K_4, "4 -%dd" % gf.DEBUG_ADD_STEP, "add", -gf.DEBUG_ADD_STEP),
     (pygame.K_5, "5 +%dd" % gf.DEBUG_ADD_STEP, "add", gf.DEBUG_ADD_STEP),
     (pygame.K_6, "6 Jeda", "pause", None)],
    [(pygame.K_7, "7 Serang", "strike", None), (pygame.K_8, "8 Ulang mlm", "renight", None),
     (pygame.K_9, "9 Lanjut", "next", None)],
]
DURS = [("day", "Siang"), ("vote", "Voting"), ("night", "Malam")]


class DevPanel:
    def __init__(self):
        self.open = False
        self._buttons = []          # (rect, cmd, arg) dari gambar terakhir
        self._rect = pygame.Rect(0, 0, 0, 0)

    def toggle(self):
        self.open = not self.open

    # ------------------------------------------------------------------
    def _layout(self, W, H):
        u, k, ks, px = _metrics(W, H)
        bw, bh, gap = int(92 * u), int(24 * u), int(5 * u)
        pad = int(8 * u)
        line = int(16 * u)
        w = pad * 2 + bw * 3 + gap * 2
        h = pad * 2 + line * 2 + (bh + gap) * 3 + line + (bh + gap) * 3
        r = pygame.Rect(int(10 * u), int(60 * u), w, h)
        if r.bottom > H - int(20 * u):
            r.top = max(0, H - int(20 * u) - h)
        return u, ks, px, r, bw, bh, gap, pad, line

    def handle_event(self, ev, size, flow):
        """Return pesan (str) bila sebuah perintah dijalankan, True bila event dipakai panel, None bila tidak."""
        if ev.type == pygame.KEYDOWN and ev.key == pygame.K_F7:
            self.toggle()
            return True
        if not self.open or not flow:
            return None
        if ev.type == pygame.KEYDOWN:
            for row in ACTIONS:
                for key, _lbl, cmd, arg in row:
                    if ev.key == key:
                        return flow.debug_cmd(cmd, arg) or True
            return None
        pos = None
        if ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1 and not getattr(ev, "touch", False):
            pos = ev.pos
        elif ev.type == pygame.FINGERDOWN:
            pos = (int(ev.x * size[0]), int(ev.y * size[1]))
        if pos is None or not self._rect.collidepoint(pos):
            return None
        for rect, cmd, arg in self._buttons:
            if rect.collidepoint(pos):
                return flow.debug_cmd(cmd, arg) or True
        return True                     # klik di area panel: jangan diteruskan ke game

    # ------------------------------------------------------------------
    def draw_hint(self, screen):
        W, H = screen.get_size()
        u = _metrics(W, H)[0]
        s = ui.text_surf("DEBUG  F7: panel waktu  F9: fase berikutnya  F10: ulang malam", 1, BORDER, (0, 0, 0))
        screen.blit(s, (int(8 * u), H - int(14 * u)))

    def draw(self, screen, flow):
        self._buttons = []
        if not self.open or not flow:
            self._rect = pygame.Rect(0, 0, 0, 0)
            return
        W, H = screen.get_size()
        u, ks, px, r, bw, bh, gap, pad, line = self._layout(W, H)
        self._rect = r
        bg = pygame.Surface(r.size, pygame.SRCALPHA)
        bg.fill(BG + (225,))
        screen.blit(bg, r.topleft)
        pygame.draw.rect(screen, BORDER, r, 2)

        x, y = r.x + pad, r.y + pad
        who = "host" if flow.is_host else "via host"
        screen.blit(ui.text_surf("DEV PANEL (F7)  [%s]" % who, ks, BORDER, ui.SHADOW), (x, y))
        y += line
        left = flow.time_left()
        if flow.phase in ("day", "vote", "night") and left is not None:
            st = "%s  sisa %d:%02d" % ((flow.label(),) + divmod(int(left + 0.99), 60))
            if flow.phase == "night":
                el = flow.night_elapsed() or 0
                st += "  (lewat %ds)" % int(el)
            if flow.paused:
                st += "  JEDA"
        else:
            st = "Fase: %s" % flow.phase
        screen.blit(ui.text_surf(st, ks, ui.YELLOW if not flow.paused else (255, 170, 90), ui.SHADOW), (x, y))
        y += line + gap

        for row in ACTIONS:
            bx = x
            for _key, lbl, cmd, arg in row:
                rect = pygame.Rect(bx, y, bw, bh)
                on = (cmd == "pause" and flow.paused) or (cmd == "goto" and flow.phase == arg)
                if cmd == "pause" and flow.paused:
                    lbl = "6 Lanjut jam"
                self._button(screen, rect, lbl, ks, on)
                self._buttons.append((rect, cmd, arg))
                bx += bw + gap
            y += bh + gap

        screen.blit(ui.text_surf("Durasi fase berikutnya:", ks, DIM, ui.SHADOW), (x, y))
        y += line
        sb = int(30 * u)
        for phase, name in DURS:
            sec = int(flow.dur.get(phase, 0))
            step = gf.DEBUG_DUR_STEP[phase]
            screen.blit(ui.text_surf("%-7s %d:%02d" % ((name,) + divmod(sec, 60)), ks, ui.WHITE, ui.SHADOW),
                        (x, y + (bh - ui.text_surf("0", ks, ui.WHITE).get_height()) // 2))
            minus = pygame.Rect(r.right - pad - sb * 2 - gap, y, sb, bh)
            plus = pygame.Rect(r.right - pad - sb, y, sb, bh)
            self._button(screen, minus, "-", ks, False)
            self._button(screen, plus, "+", ks, False)
            self._buttons.append((minus, "dur", (phase, -step)))
            self._buttons.append((plus, "dur", (phase, step)))
            y += bh + gap

    @staticmethod
    def _button(screen, rect, label, ks, on):
        pygame.draw.rect(screen, BTN_ON if on else BTN, rect)
        pygame.draw.rect(screen, (110, 110, 130), rect, 1)
        s = ui.text_surf(label, ks, ui.WHITE, ui.SHADOW)
        screen.blit(s, s.get_rect(center=rect.center))

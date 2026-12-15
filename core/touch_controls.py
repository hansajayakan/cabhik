"""
Kontrol sentuh untuk HP/tablet: joystick virtual (kiri) + tombol bulat (kanan).

  * Joystick "melayang": sentuh di mana saja di separuh kiri-bawah layar, pusatnya mengikuti titik sentuh.
  * Memakai event FINGER* supaya bisa multi-sentuh (jalan sambil lompat / bekerja).
  * Event mouse hasil sintesis sentuhan (event.touch=True) yang jatuh di atas tombol ditelan
    supaya tidak menekan UI di bawahnya.
Hanya tampil di perangkat sentuh (atau setelah jari pertama menyentuh layar, atau tekan F8 di PC untuk uji).
"""
import pygame

from . import menu_ui as ui
from .play_ui import _metrics

# nama tombol -> (label, offset_x dari kanan, offset_y dari bawah, radius) dalam satuan u (skala UI)
BTN = {
    "jump": ("Lompat", 60, 120, 36),
    "act":  ("E", 140, 110, 32),
    "work": ("Kerja", 60, 205, 36),
    "info": ("i", 140, 195, 28),
}
# tombol di sudut atas (offset dari kiri/kanan atas)
TOP = {
    "quest": ("Q", "left", 30, 104, 22),
    "chat": ("Chat", "right", 112, 32, 24),
}
TS = 1.3                          # tombol sentuh dibuat lebih besar dari UI biasa (layar logis HP kecil)
EDGE = ("jump", "act", "info", "quest", "chat")   # sekali tekan; "work" = ditahan


class TouchControls:
    def __init__(self, enabled=False):
        self.enabled = enabled
        self.fingers = {}            # finger_id -> "stick" | nama tombol
        self.stick_id = None
        self.stick_c = None          # pusat joystick (px layar)
        self.stick_p = None          # posisi jari
        self.edge = set()
        self.visible = {"jump": True, "act": False, "work": False, "info": False, "quest": True, "chat": False}
        self.pending_label = {"work": "Kerja", "act": "E"}
        self._geom = {}
        self._cache = {}

    # ------------------------------------------------------------ geometri
    def layout(self, W, H):
        u = _metrics(W, H)[0] * TS
        g = {}
        for name, (_l, ox, oy, r) in BTN.items():
            g[name] = ((W - int(ox * u), H - int(oy * u)), int(r * u))
        for name, (_l, side, ox, oy, r) in TOP.items():
            cx = int(ox * u) if side == "left" else W - int(ox * u)
            g[name] = ((cx, int(oy * u)), int(r * u))
        self._geom = g
        self._u = u
        return g

    def default_stick(self, W, H):
        u = _metrics(W, H)[0] * TS
        return (int(100 * u), H - int(100 * u))

    def _hit_button(self, pos):
        for name, ((cx, cy), r) in self._geom.items():
            if self.visible.get(name) and (pos[0] - cx) ** 2 + (pos[1] - cy) ** 2 <= (r * 1.15) ** 2:
                return name
        return None

    # ------------------------------------------------------------ input
    def reset(self):
        self.fingers.clear()
        self.stick_id = self.stick_c = self.stick_p = None
        self.edge.clear()

    def handle_event(self, ev, size):
        """Return True bila event ditelan (milik tombol/joystick). Panggil hanya saat game tidak terblokir."""
        W, H = size
        if ev.type in (pygame.FINGERDOWN, pygame.FINGERMOTION, pygame.FINGERUP):
            if not self.enabled:
                if ev.type == pygame.FINGERDOWN:
                    self.enabled = True
                else:
                    return False
            self.layout(W, H)
            pos = (ev.x * W, ev.y * H)
            fid = ev.finger_id
            if ev.type == pygame.FINGERDOWN:
                btn = self._hit_button(pos)
                if btn:
                    self.fingers[fid] = btn
                    if btn in EDGE:
                        self.edge.add(btn)
                    return True
                if self.stick_id is None and pos[0] < W * 0.5 and pos[1] > H * 0.3:
                    self.stick_id, self.fingers[fid] = fid, "stick"
                    self.stick_c = self._clamp_center(pos, W, H)
                    self.stick_p = pos
                    return True
                return False
            if fid not in self.fingers:
                return False
            if ev.type == pygame.FINGERMOTION:
                if self.fingers[fid] == "stick":
                    self.stick_p = pos
                return True
            kind = self.fingers.pop(fid)               # FINGERUP
            if kind == "stick":
                self.stick_id = self.stick_c = self.stick_p = None
            return True
        if ev.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP, pygame.MOUSEMOTION) and getattr(ev, "touch", False):
            if not self.enabled:
                return False
            self.layout(W, H)
            if self._hit_button(ev.pos):
                return True
            if ev.pos[0] < W * 0.5 and ev.pos[1] > H * 0.3 and (self.stick_id is not None or ev.type == pygame.MOUSEBUTTONDOWN):
                return True         # area joystick: jangan tembus ke UI di bawahnya
        return False

    def _clamp_center(self, pos, W, H):
        u = _metrics(W, H)[0] * TS
        r = int(70 * u)
        return (max(r, min(W // 2, pos[0])), max(int(H * 0.3) + r, min(H - r, pos[1])))

    # ------------------------------------------------------------ keadaan
    def release_all(self):
        """Lepas joystick & semua tombol tahan (dipanggil bila input terblokir / pindah scene)."""
        self.fingers.clear()
        self.stick_id = self.stick_c = self.stick_p = None

    def axis(self, size):
        """(ax, ay) -1..1 dari joystick, atau None."""
        if self.stick_id is None or self.stick_c is None or self.stick_p is None:
            return None
        u = _metrics(*size)[0] * TS
        rad = 60 * u
        dx, dy = self.stick_p[0] - self.stick_c[0], self.stick_p[1] - self.stick_c[1]
        mag = (dx * dx + dy * dy) ** 0.5
        if mag < rad * 0.18:
            return None
        k = min(1.0, mag / rad) / mag
        return (dx * k, dy * k)

    def pressed(self, name):
        """True sekali setelah tombol ditekan."""
        if name in self.edge:
            self.edge.discard(name)
            return True
        return False

    def held(self, name):
        return name in self.fingers.values()

    # ------------------------------------------------------------ gambar
    def _disc(self, r, fill, ring, ring_w):
        """Lingkaran semi-transparan kecil (di-cache) -- jauh lebih ringan daripada lapisan penuh layar."""
        key = (r, fill, ring, ring_w)
        surf = self._cache.get(key)
        if surf is None:
            surf = pygame.Surface((r * 2 + 2, r * 2 + 2), pygame.SRCALPHA)
            c = (r + 1, r + 1)
            pygame.draw.circle(surf, fill, c, r)
            if ring_w:
                pygame.draw.circle(surf, ring, c, r, ring_w)
            self._cache[key] = surf
        return surf

    def draw(self, screen):
        if not self.enabled:
            return
        W, H = screen.get_size()
        g = self.layout(W, H)
        u = self._u
        rw = max(2, int(3 * u))
        c = self.stick_c or self.default_stick(W, H)
        base_r = int(60 * u)
        active = self.stick_id is not None
        d = self._disc(base_r, (255, 255, 255, 70 if active else 40), (255, 255, 255, 110), rw)
        screen.blit(d, d.get_rect(center=c))
        kp = c
        if self.stick_p is not None and active:
            dx, dy = self.stick_p[0] - c[0], self.stick_p[1] - c[1]
            mag = (dx * dx + dy * dy) ** 0.5
            if mag > base_r:
                dx, dy = dx * base_r / mag, dy * base_r / mag
            kp = (int(c[0] + dx), int(c[1] + dy))
        d = self._disc(int(26 * u), (255, 230, 150, 170), None, 0)
        screen.blit(d, d.get_rect(center=kp))
        k = max(1, round(u * 2)) - 1 or 1
        for name, ((cx, cy), r) in g.items():
            if not self.visible.get(name):
                continue
            down = self.held(name)
            d = self._disc(r, (110, 85, 30, 190) if down else (0, 0, 0, 150), (255, 220, 120, 230 if down else 150), rw)
            screen.blit(d, d.get_rect(center=(cx, cy)))
            label = self.pending_label.get(name) or (BTN.get(name) or TOP.get(name))[0]
            s = ui.fit_label(label, k, ui.WHITE, ui.SHADOW, int(r * 1.7))
            screen.blit(s, s.get_rect(center=(cx, cy)))

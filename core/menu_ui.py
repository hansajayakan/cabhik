"""
Komponen UI bergaya pixel-art untuk menu CABHIK.

Semua digambar lewat kode (tanpa file gambar/font tambahan), jadi aman untuk
pygbag dan tidak menambah ukuran build.
"""
import random

import pygame

# ---------------------------------------------------------------- warna
OUTLINE = (40, 24, 12)
WOOD = (168, 112, 62)
WOOD_HI = (214, 158, 98)
WOOD_LO = (118, 74, 38)
GRAIN = (146, 94, 50)
GOLD = (255, 216, 98)
GOLD_SH = (86, 50, 12)
WHITE = (255, 255, 255)
GRAY = (160, 160, 160)
DARK_GRAY = (96, 96, 96)
YELLOW = (255, 255, 85)
GREEN = (100, 230, 110)
RED = (255, 110, 110)
SHADOW = (36, 36, 36)

# ---------------------------------------------------------------- teks
_FONT = None
_TEXT_CACHE = {}


def _font():
    global _FONT
    if _FONT is None:
        _FONT = pygame.font.Font(None, 20)   # 18 membuat huruf "t" mirip angka "1"
    return _FONT


def _render_scaled(text, scale, color):
    raw = _font().render(text if text else " ", False, color)
    w, h = raw.get_size()
    big = pygame.transform.scale(raw, (w * scale, h * scale))
    try:
        big = big.convert_alpha()
    except pygame.error:
        pass
    return big


def text_surf(text, scale, color, shadow=None):
    """Teks 'pixel': dirender tanpa antialias lalu diperbesar tanpa blur."""
    key = (text, scale, color, shadow)
    cached = _TEXT_CACHE.get(key)
    if cached is not None:
        return cached
    big = _render_scaled(text, scale, color)
    if shadow is not None:
        sh = _render_scaled(text, scale, shadow)
        out = pygame.Surface((big.get_width() + scale, big.get_height() + scale), pygame.SRCALPHA)
        out.blit(sh, (scale, scale))
        out.blit(big, (0, 0))
        big = out
    if len(_TEXT_CACHE) > 600:
        _TEXT_CACHE.clear()
    _TEXT_CACHE[key] = big
    return big


def text_width(text, scale):
    """Lebar teks tanpa membuat surface (untuk word-wrap)."""
    return _font().size(text if text else " ")[0] * scale


def text_h(scale):
    return text_surf("Ag", scale, WHITE).get_height()


def clip_text(text, scale, max_w):
    if text_surf(text, scale, WHITE).get_width() <= max_w:
        return text
    while len(text) > 1 and text_surf(text + "..", scale, WHITE).get_width() > max_w:
        text = text[:-1]
    return text + ".."


def draw_text(surf, text, scale, color, pos, anchor="topleft", shadow=True):
    s = text_surf(text, scale, color, SHADOW if shadow else None)
    r = s.get_rect(**{anchor: pos})
    surf.blit(s, r)
    return r


# ---------------------------------------------------------------- tombol
def fit_label(label, scale, color, shadow, max_w):
    """Surface teks yang pasti muat di lebar `max_w`: skala diturunkan, lalu dipotong dengan '...'."""
    sc = scale
    while sc > 1 and text_width(label, sc) > max_w:
        sc -= 1
    if text_width(label, sc) > max_w:
        label = clip_text(label, sc, max_w)
    return text_surf(label, sc, color, shadow)


def draw_wood_button(surf, rect, label, scale, hover=False, enabled=True):
    """Tombol papan kayu (menu utama)."""
    r = pygame.Rect(rect)
    px = scale + 1
    base = WOOD_HI if (hover and enabled) else WOOD
    if not enabled:
        base = (112, 92, 72)
    hi = tuple(min(255, v + 28) for v in base)
    lo = tuple(max(0, v - 42) for v in base)
    grain = tuple(max(0, v - 18) for v in base)

    pygame.draw.rect(surf, OUTLINE, r)
    inner = r.inflate(-px * 2, -px * 2)
    pygame.draw.rect(surf, base, inner)
    for i in range(1, 4):
        y = inner.y + inner.h * i // 4
        pygame.draw.line(surf, grain, (inner.x + px, y), (inner.right - px - 1, y), 1)
    pygame.draw.rect(surf, hi, (inner.x, inner.y, inner.w, px))
    pygame.draw.rect(surf, lo, (inner.x, inner.bottom - px, inner.w, px))
    for nx in (inner.x + px * 2, inner.right - px * 3):
        pygame.draw.rect(surf, OUTLINE, (nx, inner.centery - px // 2, px, px))

    color = GOLD if enabled else (170, 150, 120)
    t = fit_label(label, scale, color, GOLD_SH, r.w - px * 8)
    surf.blit(t, t.get_rect(center=r.center))


def draw_mc_button(surf, rect, label, scale, hover=False, enabled=True, color=None):
    """Tombol abu-abu ala Minecraft (dialog)."""
    r = pygame.Rect(rect)
    px = max(2, scale)
    if not enabled:
        base, hi, lo = (70, 70, 70), (90, 90, 90), (48, 48, 48)
        txt = (130, 130, 130)
    elif hover:
        base, hi, lo = (122, 134, 188), (160, 172, 226), (70, 80, 128)
        txt = YELLOW
    else:
        base, hi, lo = (112, 112, 112), (176, 176, 176), (58, 58, 58)
        txt = WHITE
    if color is not None and enabled and not hover:
        txt = color
    pygame.draw.rect(surf, (0, 0, 0), r)
    inner = r.inflate(-px * 2, -px * 2)
    pygame.draw.rect(surf, base, inner)
    pygame.draw.rect(surf, hi, (inner.x, inner.y, inner.w, px))
    pygame.draw.rect(surf, hi, (inner.x, inner.y, px, inner.h))
    pygame.draw.rect(surf, lo, (inner.x, inner.bottom - px, inner.w, px))
    pygame.draw.rect(surf, lo, (inner.right - px, inner.y, px, inner.h))
    t = fit_label(label, scale, txt, SHADOW if enabled else None, r.w - px * 4)
    surf.blit(t, t.get_rect(center=r.center))


# ---------------------------------------------------------------- dialog
_DIRT = {}
_DIM = {}


def dirt_surface(w, h, base, block):
    key = (w, h, base, block)
    s = _DIRT.get(key)
    if s is not None:
        return s
    if len(_DIRT) > 12:
        _DIRT.clear()
    s = pygame.Surface((w, h))
    s.fill(base)
    rng = random.Random(7)
    for y in range(0, h, block):
        for x in range(0, w, block):
            d = rng.choice((-10, -6, -3, 0, 0, 0, 4, 8))
            if d:
                c = tuple(max(0, min(255, v + d)) for v in base)
                pygame.draw.rect(s, c, (x, y, block, block))
    _DIRT[key] = s
    return s


def draw_dim(surf, alpha=150):
    size = surf.get_size()
    ov = _DIM.get((size, alpha))
    if ov is None:
        if len(_DIM) > 4:
            _DIM.clear()
        ov = pygame.Surface(size, pygame.SRCALPHA)
        ov.fill((0, 0, 0, alpha))
        _DIM[(size, alpha)] = ov
    surf.blit(ov, (0, 0))


def draw_dialog_frame(surf, rect, px, header_h, footer_h):
    """Panel dialog. Mengembalikan (area_daftar, area_footer)."""
    rect = pygame.Rect(rect)
    pygame.draw.rect(surf, (0, 0, 0), rect.inflate(px * 2, px * 2))
    surf.blit(dirt_surface(rect.w, rect.h, (64, 48, 40), max(4, px * 2)), rect.topleft)
    pygame.draw.rect(surf, (96, 76, 62), rect, px)

    margin = px * 2
    area = pygame.Rect(rect.x + margin, rect.y + header_h,
                       rect.w - margin * 2, rect.h - header_h - footer_h)
    pygame.draw.rect(surf, (0, 0, 0), area.inflate(px, px))
    pygame.draw.rect(surf, (22, 18, 16), area)
    pygame.draw.rect(surf, (10, 8, 8), (area.x, area.y, area.w, px))
    pygame.draw.rect(surf, (10, 8, 8), (area.x, area.bottom - px, area.w, px))
    footer = pygame.Rect(rect.x, area.bottom, rect.w, footer_h)
    return area, footer


def draw_scrollbar(surf, track, content_h, view_h, offset):
    pygame.draw.rect(surf, (0, 0, 0), track)
    if content_h <= view_h:
        return
    thumb_h = max(int(track.h * view_h / content_h), 24)
    max_off = content_h - view_h
    ty = track.y + int((track.h - thumb_h) * offset / max_off)
    pygame.draw.rect(surf, (110, 110, 110), (track.x, ty, track.w, thumb_h))
    pygame.draw.rect(surf, (190, 190, 190), (track.x, ty, track.w - 2, thumb_h - 2))


def draw_room_icon(surf, rect):
    r = pygame.Rect(rect)
    pygame.draw.rect(surf, OUTLINE, r)
    inner = r.inflate(-4, -4)
    pygame.draw.rect(surf, (88, 150, 96), inner)
    cx = inner.centerx
    body = pygame.Rect(0, 0, inner.w * 6 // 10, inner.h * 4 // 10)
    body.midbottom = (cx, inner.bottom - inner.h // 8)
    pygame.draw.rect(surf, WOOD, body)
    pygame.draw.polygon(surf, (150, 52, 40), [
        (body.x - 3, body.y), (body.right + 3, body.y), (cx, body.y - inner.h * 3 // 10)])
    door = pygame.Rect(0, 0, max(3, body.w // 4), max(4, body.h * 6 // 10))
    door.midbottom = (cx, body.bottom)
    pygame.draw.rect(surf, WOOD_LO, door)


# ---------------------------------------------------------------- input teks
class TextField:
    def __init__(self, text="", max_len=20):
        self.text = text
        self.max_len = max_len
        self.active = True
        self.rect = pygame.Rect(0, 0, 0, 0)

    def handle_event(self, ev):
        if ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
            self.active = self.rect.collidepoint(ev.pos)
        elif ev.type == pygame.KEYDOWN and self.active:
            if ev.key == pygame.K_BACKSPACE:
                self.text = self.text[:-1]
            elif ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_ESCAPE, pygame.K_TAB):
                pass
            elif ev.unicode and ev.unicode.isprintable() and len(self.text) < self.max_len:
                self.text += ev.unicode

    def draw(self, surf, rect, scale):
        self.rect = pygame.Rect(rect)
        pygame.draw.rect(surf, (0, 0, 0), self.rect)
        border = WHITE if self.active else (150, 150, 150)
        pygame.draw.rect(surf, border, self.rect, max(2, scale))
        pad = max(6, scale * 4)
        shown = clip_text(self.text, scale, self.rect.w - pad * 2 - scale * 8)
        r = draw_text(surf, shown, scale, WHITE, (self.rect.x + pad, self.rect.centery), "midleft")
        if self.active and (pygame.time.get_ticks() // 500) % 2 == 0:
            cur = pygame.Rect(r.right + scale * 2 if self.text else self.rect.x + pad,
                              self.rect.centery - text_h(scale) // 2,
                              scale * 2, text_h(scale))
            pygame.draw.rect(surf, WHITE, cur)


# ---------------------------------------------------------------- latar menu
class MenuBackground:
    """Langit + pohon pinus + tanah, digambar low-res lalu di-scale (pixel look)."""
    P = 4

    def __init__(self):
        self.size = None
        self.static = None
        self.clouds = []

    @staticmethod
    def _pine(low, cx, base_y, s, c1, c2):
        trunk_w = max(2, s // 8)
        trunk_h = max(2, s // 6)
        pygame.draw.rect(low, (96, 70, 52), (cx - trunk_w // 2, base_y - trunk_h, trunk_w, trunk_h))
        for i in range(3):
            y_bot = base_y - trunk_h - int(i * s * 0.26)
            hw = int(s * 0.30 * (1 - i * 0.22))
            th = int(s * 0.42)
            pygame.draw.polygon(low, c1 if i % 2 == 0 else c2,
                                [(cx - hw, y_bot), (cx + hw, y_bot), (cx, y_bot - th)])

    @staticmethod
    def _cloud(w, h):
        s = pygame.Surface((w, h), pygame.SRCALPHA)
        shade = (214, 232, 242)
        white = (255, 255, 255)
        for col, dy in ((shade, 1), (white, 0)):
            pygame.draw.ellipse(s, col, (0, h // 2 + dy, w * 6 // 10, h // 2 - 1))
            pygame.draw.ellipse(s, col, (w // 5, dy, w * 5 // 10, h * 6 // 10))
            pygame.draw.ellipse(s, col, (w * 4 // 10, h // 3 + dy, w * 6 // 10, h // 2))
        return s

    def _build(self, W, H):
        P = self.P
        w, h = W // P + 2, H // P + 2
        low = pygame.Surface((w, h))
        gy = int(h * 0.80)
        top, bot = (104, 190, 236), (188, 230, 240)
        band = 6
        for y in range(gy):
            t = min(1.0, (y // band * band) / max(1, gy))
            col = tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3))
            pygame.draw.line(low, col, (0, y), (w, y))

        rng = random.Random(3)
        c1, c2 = (92, 172, 112), (112, 192, 132)
        for fx, fs in ((0.07, 0.30), (0.13, 0.22), (0.19, 0.34), (0.80, 0.24), (0.88, 0.34), (0.95, 0.22)):
            self._pine(low, int(w * fx), gy, int(h * fs), c1, c2)

        pygame.draw.rect(low, (112, 192, 72), (0, gy, w, 3))
        pygame.draw.rect(low, (70, 140, 50), (0, gy, w, 1))
        dirt = (118, 80, 62)
        pygame.draw.rect(low, dirt, (0, gy + 3, w, h - gy - 3))
        for _ in range(int(w * (h - gy) / 14)):
            x = rng.randrange(0, w)
            y = rng.randrange(gy + 3, h)
            pygame.draw.rect(low, (92, 60, 48), (x, y, rng.choice((1, 2, 3)), 1))
        for _ in range(int(w * (h - gy) / 40)):
            x = rng.randrange(0, w)
            y = rng.randrange(gy + 3, h)
            pygame.draw.rect(low, (140, 98, 74), (x, y, 2, 1))

        self.static = pygame.transform.scale(low, (w * P, h * P))
        self.clouds = []
        for fy, cw, speed, off in ((0.10, 22, 7, 0.1), (0.22, 30, 11, 0.55), (0.06, 18, 5, 0.8), (0.32, 24, 9, 0.35)):
            cs = self._cloud(cw, max(6, cw // 3))
            self.clouds.append((pygame.transform.scale(cs, (cs.get_width() * P, cs.get_height() * P)),
                                int(H * fy), speed, off))
        self.size = (W, H)

    def draw(self, surf):
        W, H = surf.get_size()
        if self.size != (W, H):
            self._build(W, H)
        surf.blit(self.static, (0, 0))
        t = pygame.time.get_ticks() / 1000.0
        for img, y, speed, off in self.clouds:
            span = W + img.get_width()
            x = int((off * span + t * speed * 4) % span) - img.get_width()
            surf.blit(img, (x, y))
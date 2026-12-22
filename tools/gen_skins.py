"""
Buat sprite skin alternatif (untuk Shop) dari strip sprite default di assets/sprites/.

    python tools/gen_skins.py            # semua skin
    python tools/gen_skins.py seer mayor # role tertentu saja

Hasil: assets/sprites/char_<role>_<skin>.png -- ukuran, jumlah frame, alpha dan titik kaki SAMA PERSIS
dengan versi default; yang berubah hanya warna pakaian. Karena warna baru mengikuti terang-gelap piksel
aslinya (bukan motif tempelan), animasi jalan tetap semulus versi default.

Cara kerja per frame:
  1. tiap piksel diberi nama bagian (baju, sarung, bulu, ...) lewat fungsi classify milik role itu,
  2. opsional: kulit "ditumbuhkan" dari piksel kulit terang supaya tangan/wajah tidak ikut tercat,
  3. aturan warna per bagian dijalankan.
"""
import colorsys
import os
import sys
from collections import deque

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
import pygame  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPRITES = os.path.join(ROOT, "assets", "sprites")
N4 = ((1, 0), (-1, 0), (0, 1), (0, -1))


# ---------------------------------------------------------------- warna
def clamp(v, a=0.0, b=1.0):
    return a if v < a else b if v > b else v


def hsv(c):
    h, s, v = colorsys.rgb_to_hsv(c[0] / 255.0, c[1] / 255.0, c[2] / 255.0)
    return h * 360.0, s, v


def lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def ramp(stops, t):
    """stops: [(t, rgb), ...] menaik -> warna pada posisi t (0..1)."""
    t = clamp(t)
    for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
        if t <= t1:
            return lerp(c0, c1, (t - t0) / max(1e-6, t1 - t0))
    return stops[-1][1]


def hue_shift(c, dh=0.0, sat=1.0, val=1.0):
    h, s, v = colorsys.rgb_to_hsv(c[0] / 255.0, c[1] / 255.0, c[2] / 255.0)
    r, g, b = colorsys.hsv_to_rgb((h + dh / 360.0) % 1.0, clamp(s * sat), clamp(v * val))
    return int(r * 255), int(g * 255), int(b * 255)


def by_value(stops, lo, span):
    """Aturan: warnai ulang mengikuti kecerahan asli (v - lo) / span pada gradasi `stops`."""
    return lambda F, c, x, y: ramp(stops, (hsv(c)[2] - lo) / span)


# ---------------------------------------------------------------- frame + bagian
class Frame:
    def __init__(self, surf, classify, skin=None, grow_steps=3):
        self.surf = surf
        self.w, self.h = surf.get_size()
        self.px = [[surf.get_at((x, y)) for x in range(self.w)] for y in range(self.h)]
        self.cls = [[classify(self.px[y][x], x, y) if self.px[y][x].a >= 10 else None
                     for x in range(self.w)] for y in range(self.h)]
        if skin:
            self._grow_skin(*skin, grow_steps)
        self._dist = {}

    def _grow_skin(self, seed, grow, steps):
        q = deque()
        for y in range(self.h):
            for x in range(self.w):
                if self.cls[y][x] is not None and seed(self.px[y][x]):
                    self.cls[y][x] = "skin"
                    q.append((x, y, 0))
        while q:
            x, y, d = q.popleft()
            if d >= steps:
                continue
            for dx, dy in N4:
                nx, ny = x + dx, y + dy
                if 0 <= nx < self.w and 0 <= ny < self.h and self.cls[ny][nx] not in (None, "skin") \
                        and grow(self.px[ny][nx]):
                    self.cls[ny][nx] = "skin"
                    q.append((nx, ny, d + 1))

    def part(self, x, y):
        return self.cls[y][x] if 0 <= x < self.w and 0 <= y < self.h else None

    def neighbors(self, x, y):
        return {self.part(x + dx, y + dy) for dx, dy in N4}

    def dist(self, part, cap=4):
        """Jarak tiap piksel `part` ke tepi bagiannya (1 = tepi), dibatasi cap."""
        if part not in self._dist:
            D = [[0] * self.w for _ in range(self.h)]
            q = deque()
            for y in range(self.h):
                for x in range(self.w):
                    if self.cls[y][x] == part and any(self.part(x + dx, y + dy) != part for dx, dy in N4):
                        D[y][x] = 1
                        q.append((x, y))
            while q:
                x, y = q.popleft()
                for dx, dy in N4:
                    nx, ny = x + dx, y + dy
                    if self.part(nx, ny) == part and D[ny][nx] == 0:
                        D[ny][nx] = min(cap, D[y][x] + 1)
                        q.append((nx, ny))
            self._dist[part] = D
        return self._dist[part]

    def render(self, rules):
        out = self.surf.copy()
        for y in range(self.h):
            for x in range(self.w):
                fn = rules.get(self.cls[y][x])
                if fn:
                    c = self.px[y][x]
                    nc = fn(self, c, x, y)
                    if nc is not None:
                        out.set_at((x, y), (nc[0], nc[1], nc[2], c.a))
        return out


def skin_seed(c):
    h, s, v = hsv(c)
    return 14 <= h <= 36 and 0.33 <= s <= 0.62 and v > 0.72


def skin_grow(c):
    h, s, v = hsv(c)
    return 4 <= h <= 38 and 0.22 <= s <= 0.68 and v > 0.28


def seer_seed(c):
    h, s, v = hsv(c)
    return 22 <= h <= 33 and 0.40 <= s <= 0.56 and v > 0.6


def seer_grow(c):
    h, s, v = hsv(c)
    return 5 <= h <= 34 and 0.25 <= s <= 0.62 and v > 0.15


# ---------------------------------------------------------------- dukun: pangsi putih + iket batik
def seer_cls(c, x, y):
    h, s, v = hsv(c)
    if v < 0.13:
        if y < 27:
            return "hair"
        return "baju" if y < 47 else "dark_low"      # bagian gelap sarung/sandal tidak diubah
    if y <= 12 or (x <= 4 and y <= 17):
        return "headcloth"
    if y < 27:
        return "face"
    return "feet" if y >= 57 else "sarong" if y >= 46 else "selendang"


WHITE_CLOTH = [(0.0, (128, 122, 112)), (0.35, (196, 190, 176)), (0.65, (228, 224, 212)), (1.0, (246, 243, 234))]


def seer_baju(F, c, x, y):
    nb = F.neighbors(x, y)
    if None in nb or "skin" in nb:
        return (70, 60, 52)                     # garis tepi tetap gelap
    return ramp(WHITE_CLOTH, 0.18 * F.dist("baju")[y][x] + hsv(c)[2] / 0.13 * 0.25 - 0.1)


# ---------------------------------------------------------------- cindaku: maung bodas (harimau putih)
def cindaku_cls(c, x, y):
    h, s, v = hsv(c)
    if 12 <= h <= 48 and s > 0.42 and v > 0.3:
        return "fur"
    if 25 <= h <= 60 and s <= 0.42 and v > 0.6:
        return "cream"
    return "other"


def cindaku_fringe(F, c, x, y):
    """Garis luar cokelat di tepi bulu -> abu dingin, supaya tidak ada pinggiran oranye."""
    if not ({"fur", "cream"} & F.neighbors(x, y)):
        return None
    h, s, v = hsv(c)
    if 5 <= h <= 50 and s > 0.2 and v > 0.12:
        g = int(v * 255 * 0.85)
        return (g, g, min(255, g + 10))
    return None


# ---------------------------------------------------------------- warga: kaos merah + sarung hijau
def villager_cls(c, x, y):
    h, s, v = hsv(c)
    if v < 0.13:
        return "dark"
    if y >= 22 and s < 0.22 and v > 0.3:
        return "shirt"
    if 30 <= y <= 60 and (h <= 45 or h >= 340):
        return "sarong"
    return "other"


# ---------------------------------------------------------------- bodyguard: seragam hitam (jawara)
def bodyguard_cls(c, x, y):
    h, s, v = hsv(c)
    return "uniform" if 55 <= h <= 170 and s > 0.25 and v > 0.08 else "other"


# ---------------------------------------------------------------- hunter: topi & kemeja cokelat kemerahan
def hunter_cls(c, x, y):
    h, s, v = hsv(c)
    return "olive" if 38 <= h <= 85 and s > 0.3 and v > 0.1 else "other"


# ---------------------------------------------------------------- kepala desa: beskap putih + celana hitam
MAYOR_PANTS_Y = 56


def mayor_cls(c, x, y):
    h, s, v = hsv(c)
    if v < 0.13:
        return "dark"
    if 34 <= h <= 75 and s > 0.3 and v > 0.18:
        return "pants" if y >= MAYOR_PANTS_Y else "khaki"
    if h <= 40 and s > 0.3 and 0.1 <= v < 0.32 and y >= 28:
        return "edge_low" if y >= MAYOR_PANTS_Y else "edge"
    return "other"


# role -> (skin id, file default, jumlah frame, classify, (seed, grow) kulit atau None, aturan per bagian)
SKINS = {
    "seer": ("putih", "char_seer.png", 17, seer_cls, (seer_seed, seer_grow), {"baju": seer_baju}),
    "cindaku": ("bodas", "char_cindaku.png", 22, cindaku_cls, None, {
        "fur": by_value([(0.0, (118, 122, 136)), (0.4, (190, 194, 204)), (0.75, (228, 230, 236)),
                         (1.0, (250, 250, 252))], 0.3, 0.7),
        "cream": by_value([(0.0, (200, 200, 206)), (1.0, (255, 255, 255))], 0.6, 0.4),
        "other": cindaku_fringe}),
    "villager": ("merah", "char_villager.png", 19, villager_cls, (skin_seed, skin_grow), {
        "shirt": by_value([(0.0, (92, 14, 18)), (0.45, (168, 30, 34)), (0.8, (210, 48, 46)),
                           (1.0, (232, 74, 66))], 0.3, 0.7),
        "sarong": lambda F, c, x, y: hue_shift(c, dh=110, sat=0.62, val=0.92)}),
    "bodyguard": ("jawara", "char_bodyguard.png", 17, bodyguard_cls, None, {
        "uniform": by_value([(0.0, (14, 14, 18)), (0.4, (36, 36, 42)), (0.75, (64, 64, 74)),
                             (1.0, (92, 92, 104))], 0.08, 0.42)}),
    "hunter": ("rimba", "char_hunter.png", 17, hunter_cls, None, {
        "olive": by_value([(0.0, (52, 16, 14)), (0.4, (104, 34, 28)), (0.75, (150, 58, 44)),
                           (1.0, (178, 84, 62))], 0.1, 0.45)}),
    "mayor": ("beskap", "char_mayor.png", 17, mayor_cls, (skin_seed, skin_grow), {
        "khaki": by_value([(0.0, (150, 144, 132)), (0.4, (206, 201, 188)), (0.75, (234, 231, 222)),
                           (1.0, (250, 248, 242))], 0.2, 0.4),
        "edge": by_value([(0.0, (70, 64, 58)), (1.0, (128, 122, 112))], 0.1, 0.22),
        "pants": by_value([(0.0, (16, 16, 20)), (0.5, (38, 38, 44)), (1.0, (66, 66, 74))], 0.18, 0.4),
        "edge_low": lambda F, c, x, y: (12, 12, 15)}),
}


def build(role):
    skin_id, fname, count, classify, skin, rules = SKINS[role]
    sheet = pygame.image.load(os.path.join(SPRITES, fname)).convert_alpha()
    fw, fh = sheet.get_width() // count, sheet.get_height()
    out = pygame.Surface(sheet.get_size(), pygame.SRCALPHA)
    for i in range(count):
        fr = pygame.Surface((fw, fh), pygame.SRCALPHA)
        fr.blit(sheet, (0, 0), (i * fw, 0, fw, fh))
        out.blit(Frame(fr, classify, skin).render(rules), (i * fw, 0))
    path = os.path.join(SPRITES, "char_%s_%s.png" % (role, skin_id))
    pygame.image.save(out, path)
    return path


def main(roles):
    pygame.init()
    pygame.display.set_mode((1, 1))
    for role in roles or SKINS:
        print("ditulis:", os.path.relpath(build(role), ROOT))


if __name__ == "__main__":
    main(sys.argv[1:])

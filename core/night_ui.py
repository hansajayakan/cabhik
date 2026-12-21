"""
Tampilan khusus siang/malam: jam, hitung mundur, teks dialog, warna malam, vision (penglihatan
terbatas), daftar pilih nama, dan tombol kemampuan. Semua digambar lewat kode.
"""
import pygame

from . import menu_ui as ui
from . import gameflow as gf
from .play_ui import _metrics
from .houses import NIGHT_SHELTER_SECONDS

NARATOR = "Pak Kades"

# ---- penglihatan malam (piksel dunia = piksel kanvas logis) ----
VISION_R = 140            # radius pandang pemain biasa
VISION_R_CINDAKU = 160    # Cindaku melihat lebih jauh (agar seimbang saat berburu)
DARK_ALPHA = 244          # gelapnya area di luar jangkauan pandang (0-255)

# ---- dialog saat malam tiba ----
NIGHT_INTRO = {
    "bodyguard": ("Hansip", "Malam tiba. Segera pilih SATU nama yang ingin kamu lindungi (tekan E). Waktumu hanya "
                            "%d detik di awal malam, sebelum Cindaku dan Pemburu mulai beraksi. Orang itu selamat dari "
                            "serangan mereka sampai pagi." % gf.PROTECT_SECONDS),
    "seer": ("Dukun", "Malam tiba. Kamu boleh keluar rumah. Tekan E untuk memilih SATU nama yang ingin kamu "
                      "terawang. Kamu akan tahu perannya. Hanya sekali semalam, dan boleh tidak dipakai."),
    "hunter": ("Pemburu", "Malam tiba. Setelah %d detik pertama, kejar orang yang kamu curigai lalu tekan E saat dia "
                          "dekat untuk menembaknya. Peluru hanya satu semalam, dan yang kena akan tewas (kecuali "
                          "dilindungi). Pikirkan baik-baik!" % gf.PROTECT_SECONDS),
    "cindaku": ("Cindaku", "Malam tiba. Waktunya berburu. Setelah %d detik pertama, kejar warga yang sendirian lalu "
                           "tekan E saat dia dekat untuk menerkamnya. Hanya SATU terkaman semalam untuk semua Cindaku."
                           % gf.PROTECT_SECONDS),
}
GENERIC_NIGHT = "Malam tiba. Pandanganmu terbatas, berhati-hatilah di luar rumah."
HOUSE_RULE = ("Ingat: rumah hanya aman %d detik tiap malam (dihitung setelah Cindaku mulai berburu). Setelah itu kamu "
              "harus keluar dan pintumu terkunci sampai pagi. Manfaatkan waktu di luar untuk menyalakan api unggun!"
              % NIGHT_SHELTER_SECONDS)
GHOST_INTRO = ("Arwah", "Kamu sudah tewas dan menjadi hantu. Kamu bebas melayang ke mana saja dan menembus apa pun. "
                        "Hanya sesama hantu yang bisa melihatmu. Saksikan semuanya dan jangan bocorkan lewat chat!")

ACTION_LABEL = {"bodyguard": "Lindungi", "seer": "Terawang", "hunter": "Tembak", "cindaku": "Terkam"}


def night_intro(role, first=False):
    sp, tx = NIGHT_INTRO.get(role, (NARATOR, GENERIC_NIGHT))
    return [(sp, tx)] + ([(NARATOR, HOUSE_RULE)] if first else [])


def dawn_lines(dead_names):
    if not dead_names:
        return [(NARATOR, "Pagi telah tiba. Syukurlah, tidak ada korban semalam.")]
    return [(NARATOR, "Pagi telah tiba... Kabar buruk, " + ", ".join(dead_names) + " ditemukan tewas semalam.")]


def vote_lines(name, votes, why=None, need=0, spared=None):
    if name:
        extra = " Kepala Desa menyetujuinya." if why == "ok" else ""
        return [(NARATOR, "Warga telah memutuskan: %s dikeluarkan dari desa dengan %d suara.%s" % (name, votes, extra))]
    if why == "veto":
        return [(NARATOR, "Kepala Desa menolak hasil voting! %s selamat dan tidak jadi dikeluarkan." % (spared or "Pemain itu"))]
    if why == "tie":
        return [(NARATOR, "Suara seri. Tidak ada yang dikeluarkan hari ini.")]
    if why == "minor":
        return [(NARATOR, "Tidak ada yang mendapat lebih dari separuh suara. Tidak ada yang dikeluarkan hari ini.")]
    return [(NARATOR, "Tidak ada yang memilih. Tidak ada yang dikeluarkan hari ini.")]


def seer_lines(name, role_name):
    return [("Dukun", "Penglihatanmu jelas: %s adalah %s." % (name, role_name))]


def result_text(res, name):
    """Pesan singkat (toast) hasil memakai kemampuan."""
    role, ok = res.get("role"), res.get("ok")
    if role == "bodyguard":
        return "Kamu melindungi %s malam ini." % name
    if role in ("hunter", "cindaku"):
        verb = "Tembakanmu" if role == "hunter" else "Terkamanmu"
        return "%s mengenai %s!" % (verb, name) if ok else "%s gagal! Ada kekuatan yang melindungi %s." % (verb, name)
    return ""


# ----------------------------------------------------------------------
# suasana malam
# ----------------------------------------------------------------------
def night_tint(t, in_house):
    """Warna pengali (multiply) untuk peta. t = 0 siang ... 1 malam penuh."""
    full = (150, 150, 190) if in_house else (70, 82, 140)
    return tuple(int(255 + (c - 255) * t) for c in full)


def apply_tint(canvas, t, in_house):
    if t <= 0.01:
        return
    canvas.fill(night_tint(t, in_house), special_flags=pygame.BLEND_MULT)


_mask_cache = {}
_OUT = (255 - DARK_ALPHA,) * 3


def _mask(radius):
    """Kotak (2R x 2R) pengali (multiply): tengah terang (255), tepi = _OUT. Dipakai dengan BLEND_MULT yang sama
    dengan area luar, supaya tidak ada tepi kotak yang terlihat (pembulatan alpha-blend berbeda dari multiply)."""
    m = _mask_cache.get(radius)
    if m is None:
        size = radius * 2
        m = pygame.Surface((size, size))
        m.fill(_OUT)
        inner = int(radius * 0.35)
        for d in range(radius, inner - 1, -1):          # lingkaran konsentris dari luar ke dalam
            f = (d - inner) / max(1, radius - inner)
            f = f * f * f * (f * (f * 6 - 15) + 10)       # smootherstep: tepi sangat halus
            v = 255 - int(round(DARK_ALPHA * f))
            pygame.draw.circle(m, (v, v, v), (radius, radius), d)
        _mask_cache.clear()
        _mask_cache[radius] = m
    return m


def draw_vision(canvas, cx, cy, radius, tint=None):
    """Gelapkan seluruh kanvas kecuali lingkaran pandang di (cx, cy). `tint` (RGB) ikut digabung di sini
    supaya tidak perlu satu pass perkalian layar penuh terpisah."""
    W, H = canvas.get_size()
    m = _mask(radius)
    r = pygame.Rect(cx - radius, cy - radius, radius * 2, radius * 2)
    out = _OUT
    if tint is not None:
        out = tuple(o * t // 255 for o, t in zip(_OUT, tint))
        canvas.fill(tint, r.clip(canvas.get_rect()), special_flags=pygame.BLEND_MULT)
    for rect in (pygame.Rect(0, 0, W, r.top), pygame.Rect(0, r.bottom, W, H - r.bottom),
                 pygame.Rect(0, r.top, r.left, r.h), pygame.Rect(r.right, r.top, W - r.right, r.h)):
        rect = rect.clip(canvas.get_rect())
        if rect.w > 0 and rect.h > 0:
            canvas.fill(out, rect, special_flags=pygame.BLEND_MULT)
    canvas.blit(m, r, special_flags=pygame.BLEND_MULT)


# ----------------------------------------------------------------------
# HUD
# ----------------------------------------------------------------------
def _box(screen, rect, px, border=(90, 90, 90)):
    pygame.draw.rect(screen, (0, 0, 0), rect)
    pygame.draw.rect(screen, border, rect, 2)


def draw_clock(screen, flow):
    W, H = screen.get_size()
    u, k, ks, px = _metrics(W, H)
    left = flow.time_left()
    if flow.phase not in ("day", "vote", "night") or left is None:
        return
    col = {"day": ui.YELLOW, "vote": (255, 170, 90), "night": (150, 170, 255)}[flow.phase]
    text = "%s  %d:%02d" % ((flow.label(),) + divmod(int(left + 0.99), 60))
    s = ui.text_surf(text, ks, col, ui.SHADOW)
    r = s.get_rect().inflate(px * 6, px * 4)
    r.midtop = (W // 2, int(10 * u))
    _box(screen, r, px)
    screen.blit(s, s.get_rect(center=r.center))


def draw_countdown(screen, flow, in_village):
    """Sisa <= COUNTDOWN_FROM detik sebelum malam: angka besar + peringatan masuk rumah."""
    left = flow.dusk_left()
    if left is None or left > gf.COUNTDOWN_FROM:
        return
    W, H = screen.get_size()
    u, k, ks, px = _metrics(W, H)
    n = int(left + 0.99)
    big = ui.text_surf(str(n), k * 4, (255, 120, 90), ui.SHADOW)
    screen.blit(big, big.get_rect(center=(W // 2, int(H * 0.26))))
    msg = "Hari akan berganti malam! Segera masuk ke rumahmu!" if in_village else "Hari akan berganti malam..."
    s = ui.text_surf(msg, k, ui.YELLOW, ui.SHADOW)
    if s.get_width() + px * 8 > W - 8:
        s = ui.text_surf(msg, ks, ui.YELLOW, ui.SHADOW)
    r = s.get_rect().inflate(px * 8, px * 6)
    r.midtop = (W // 2, int(H * 0.26) + big.get_height() // 2 + int(8 * u))
    _box(screen, r, px, (200, 150, 60))
    screen.blit(s, s.get_rect(center=r.center))


def draw_hint(screen, text, row=0):
    """Petunjuk kecil di bawah layar (row > 0 = naik satu baris)."""
    W, H = screen.get_size()
    u, k, ks, px = _metrics(W, H)
    s = ui.text_surf(text, ks, ui.WHITE, ui.SHADOW)
    r = s.get_rect().inflate(px * 6, px * 4)
    r.midbottom = (W // 2, H - int(14 * u) - row * int(36 * u))
    _box(screen, r, px)
    screen.blit(s, s.get_rect(center=r.center))


def action_button_rect(screen):
    W, H = screen.get_size()
    u, k, ks, px = _metrics(W, H)
    w, h = int(168 * u), int(44 * u)
    return pygame.Rect(W - w - int(14 * u), H - h - int(14 * u), w, h)


def draw_banner(screen, text, age, total=3.0):
    """Tulisan besar di tengah atas ("Malam ke-2"): muncul, tahan, lalu memudar."""
    if age >= total:
        return
    W, H = screen.get_size()
    u, k, ks, px = _metrics(W, H)
    a = 255 if age < total - 0.8 else int(255 * (total - age) / 0.8)
    s = ui.text_surf(text, k * 3, ui.WHITE, ui.SHADOW)
    if s.get_width() > W - 20:
        s = ui.text_surf(text, k * 2, ui.WHITE, ui.SHADOW)
    s = s.copy()
    s.set_alpha(a)
    screen.blit(s, s.get_rect(center=(W // 2, int(H * 0.32))))


def draw_action_button(screen, role, enabled, used, label=None):
    """Tombol kemampuan di kanan-bawah. Return rect-nya (untuk deteksi klik)."""
    W, H = screen.get_size()
    u, k, ks, px = _metrics(W, H)
    r = action_button_rect(screen)
    if label is None:
        label = ("%s [E]" % ACTION_LABEL.get(role, "Aksi")) if not used else "Sudah dipakai"
    elif used:
        label = "Sudah memilih"
    ui.draw_mc_button(screen, r, label, ks, hover=enabled and r.collidepoint(pygame.mouse.get_pos()), enabled=enabled)
    return r


class PickList:
    """Dialog daftar nama (Dukun / Hansip). Panah atas/bawah + Enter, atau klik. Esc = batal."""

    def __init__(self, title, items):
        self.title = title
        self.items = list(items)        # [(uid, nama)]
        self.sel = 0
        self.rows = []
        self.panel = pygame.Rect(0, 0, 0, 0)

    def _layout(self, W, H):
        u, k, ks, px = _metrics(W, H)
        th = ui.text_h(k)
        n = max(1, len(self.items))
        rh, gap = int(32 * u), int(6 * u)
        pw = min(W - 16, max(int(360 * u), ui.text_width(self.title, k) + int(36 * u)))
        head = th + int(30 * u)
        ph = min(H - 16, head + n * (rh + gap) + int(46 * u))
        self.panel = pygame.Rect(0, 0, pw, ph)
        self.panel.center = (W // 2, H // 2)
        # kalau terlalu banyak, perkecil tinggi baris
        avail = ph - head - int(46 * u)
        rh = max(int(22 * u), min(rh, avail // n - gap))
        self.rows = []
        y = self.panel.y + head
        for i in range(len(self.items)):
            self.rows.append(pygame.Rect(self.panel.x + int(20 * u), y, pw - int(40 * u), rh))
            y += rh + gap
        self.cancel = pygame.Rect(0, 0, int(140 * u), int(30 * u))
        self.cancel.midbottom = (self.panel.centerx, self.panel.bottom - int(10 * u))

    def handle_event(self, ev, size):
        """Return ("pick", uid) / ("cancel", None) / None. Semua input ditelan selagi terbuka."""
        self._layout(*size)
        if ev.type == pygame.KEYDOWN:
            if ev.key in (pygame.K_ESCAPE, pygame.K_e):
                return ("cancel", None)
            if ev.key in (pygame.K_UP, pygame.K_w):
                self.sel = (self.sel - 1) % max(1, len(self.items))
            elif ev.key in (pygame.K_DOWN, pygame.K_s):
                self.sel = (self.sel + 1) % max(1, len(self.items))
            elif ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE) and self.items:
                return ("pick", self.items[self.sel][0])
        elif ev.type == pygame.MOUSEMOTION:
            for i, r in enumerate(self.rows):
                if r.collidepoint(ev.pos):
                    self.sel = i
        elif ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
            if self.cancel.collidepoint(ev.pos):
                return ("cancel", None)
            for i, r in enumerate(self.rows):
                if r.collidepoint(ev.pos):
                    return ("pick", self.items[i][0])
        return None

    def draw(self, screen):
        W, H = screen.get_size()
        self._layout(W, H)
        u, k, ks, px = _metrics(W, H)
        ui.draw_dim(screen, 160)
        p = self.panel
        pygame.draw.rect(screen, (0, 0, 0), p.inflate(px * 2, px * 2))
        screen.blit(ui.dirt_surface(p.w, p.h, (64, 48, 40), max(4, px * 2)), p.topleft)
        pygame.draw.rect(screen, (96, 76, 62), p, px)
        ui.draw_text(screen, self.title, k, ui.WHITE, (p.centerx, p.y + int(24 * u)), "center")
        for i, ((uid, name), r) in enumerate(zip(self.items, self.rows)):
            ui.draw_mc_button(screen, r, name, ks, hover=(i == self.sel))
        ui.draw_mc_button(screen, self.cancel, "Batal", ks, hover=self.cancel.collidepoint(pygame.mouse.get_pos()))


class GameOver:
    """Layar akhir: pemenang + daftar semua pemain beserta perannya."""

    def __init__(self, flow, role_names):
        self.side = flow.win["side"]
        self.rows = []
        for u in sorted(flow.roles, key=lambda x: flow.name(x).lower()):
            self.rows.append((flow.name(u), role_names.get(flow.roles[u], flow.roles[u]), flow.alive(u),
                              flow.roles[u] == "cindaku", u in getattr(flow, "quit", ())))
        self.btn = pygame.Rect(0, 0, 0, 0)
        self.t0 = pygame.time.get_ticks()
        self.xp = None            # (rincian [(label, xp)], total) bila pemain berhak XP
        self.xp_state = ""        # "" | "wait" | "ok" | "err" | "local"
        self.level = None         # (level, xp di level, xp butuh) setelah klaim berhasil

    def handle_event(self, ev, size):
        """True bila pemain memilih kembali ke lobby (Enter baru berlaku setelah 2 detik,
        supaya tekanan Enter dari dialog sebelumnya tidak langsung keluar)."""
        self._layout(*size)
        if ev.type == pygame.KEYDOWN and ev.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            return pygame.time.get_ticks() - self.t0 > 2000
        return ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1 and self.btn.collidepoint(ev.pos)

    def _layout(self, W, H):
        u, k, ks, px = _metrics(W, H)
        self.btn = pygame.Rect(0, 0, int(240 * u), int(40 * u))
        self.btn.midbottom = (W // 2, H - int(18 * u))

    def draw(self, screen):
        W, H = screen.get_size()
        self._layout(W, H)
        u, k, ks, px = _metrics(W, H)
        ui.draw_dim(screen, 200)
        win = self.side == "warga"
        title = "WARGA MENANG!" if win else "CINDAKU MENANG!"
        col = (130, 230, 130) if win else (230, 90, 90)
        t = ui.text_surf(title, k * 3, col, ui.SHADOW)
        if t.get_width() > W - 20:
            t = ui.text_surf(title, k * 2, col, ui.SHADOW)
        screen.blit(t, t.get_rect(midtop=(W // 2, int(H * 0.08))))
        y = int(H * 0.08) + t.get_height() + int(18 * u)
        rh = ui.text_h(ks) + int(8 * u)
        cx = W // 2
        if self.xp and W >= 700:
            cx = int(W * 0.26)
            self._draw_xp(screen, int(W * 0.50), y, int(W * 0.46), u, ks)
        for name, role, alive, is_c, quit_ in self.rows:
            if y + rh > self.btn.top - 6:
                break
            line = "%s  -  %s%s" % (name, role, "" if alive else ("  (keluar)" if quit_ else "  (tewas)"))
            s = ui.text_surf(line, ks, (230, 110, 110) if is_c else (ui.WHITE if alive else ui.GRAY), ui.SHADOW)
            screen.blit(s, s.get_rect(midtop=(cx, y)))
            y += rh
        ui.draw_mc_button(screen, self.btn, "Kembali ke Lobby", ks,
                          hover=self.btn.collidepoint(pygame.mouse.get_pos()))

    def _draw_xp(self, screen, x, y, w, u, ks):
        rows, total, coins = self.xp
        lh = ui.text_h(ks) + int(6 * u)
        h = (len(rows) + 4) * lh + int(16 * u)
        r = pygame.Rect(x, y, w, h)
        bg = pygame.Surface(r.size, pygame.SRCALPHA)
        bg.fill((0, 0, 0, 170))
        screen.blit(bg, r.topleft)
        pygame.draw.rect(screen, (150, 120, 60), r, 2)
        pad = int(10 * u)
        cx_xp, cx_coin = r.right - pad - int(w * 0.30), r.right - pad          # kolom XP dan Koin (rata kanan)
        yy = r.y + int(8 * u)
        screen.blit(ui.text_surf("HADIAH", ks, ui.GOLD, ui.SHADOW), (r.x + pad, yy))
        for txt, cx in (("XP", cx_xp), ("Koin", cx_coin)):
            t = ui.text_surf(txt, ks, ui.GOLD, ui.SHADOW)
            screen.blit(t, (cx - t.get_width(), yy))
        yy += lh
        label_w = cx_xp - r.x - pad * 3 - int(w * 0.12)

        def line(label, a, b, col_l, col_v):
            screen.blit(ui.text_surf(ui.clip_text(label, ks, label_w), ks, col_l, ui.SHADOW), (r.x + pad, yy))
            for val, cx in ((a, cx_xp), (b, cx_coin)):
                v = ui.text_surf(val, ks, col_v, ui.SHADOW)
                screen.blit(v, (cx - v.get_width(), yy))
        for label, xp_, coin in rows:
            line(label, "+%d" % xp_, "+%d" % coin, ui.WHITE, ui.GREEN)
            yy += lh
        line("Total", "+%d" % total, "+%d" % coins, ui.GOLD, ui.GOLD)
        yy += lh
        note = {"wait": "Menyimpan ke akun...", "err": "Gagal menyimpan (cek koneksi)",
                "local": "Mode lokal: tidak disimpan"}.get(self.xp_state, "")
        if self.xp_state == "ok" and self.level:
            note = "Level %d  (%d/%d XP)" % self.level
        if note:
            col = ui.GREEN if self.xp_state == "ok" else (ui.RED if self.xp_state == "err" else ui.GRAY)
            screen.blit(ui.text_surf(ui.clip_text(note, ks, w - pad * 2), ks, col, ui.SHADOW), (r.x + pad, yy))

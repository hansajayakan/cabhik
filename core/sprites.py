"""
Sprite karakter CABHIK: 6 karakter (satu per role), masing-masing satu file strip
assets/sprites/char_<role>.png berisi frame jalan menghadap KANAN berjajar horizontal.
Frame menghadap kiri dibuat otomatis dengan cermin (flip).

Tiap strip sudah dipotong pas ke karakter (tanpa ruang kosong), jadi bagian bawah frame =
telapak kaki. Titik "kaki" (anchor) dipakai sebagai patokan posisi: pemain digambar dengan
telapak kakinya tepat di titik (x, y) dunia. Hitbox tabrakan = kotak kecil di sekitar kaki.
"""
import os

import pygame

from . import web_bridge

SPRITE_SCALE = 1.0        # pembesaran tambahan saat dimuat. Strip sudah diskalakan 0.375 dari sheet asli
                          # (0.5 x 0.75). Mau ubah ukuran? Ubah di sini, mis. 1.2 = 20% lebih besar.
HITBOX_W, HITBOX_H = 20, 8    # kotak tabrakan di kaki (px dunia), sama untuk semua role
ANIM_FPS = 16             # kecepatan animasi jalan (frame per detik)

# role -> (file, jumlah frame, titik kaki x di frame, indeks frame diam)
LOOKS = {
    "villager": ("char_villager.png", 19, 17, 8),
    "cindaku": ("char_cindaku.png", 22, 29, 12),
    "bodyguard": ("char_bodyguard.png", 17, 18, 16),
    "hunter": ("char_hunter.png", 17, 23, 0),
    "mayor": ("char_mayor.png", 17, 16, 11),
    "seer": ("char_seer.png", 17, 15, 7),
}
# Skin alternatif (Shop): skin_id -> (role, file). Strip skin dibuat tools/gen_skins.py dari strip default,
# jadi jumlah frame, titik kaki & frame diam sama dengan LOOKS[role]. Skin tak dikenal -> tampilan default.
SKINS = {
    "villager_merah": ("villager", "char_villager_merah.png"),
    "seer_putih": ("seer", "char_seer_putih.png"),
    "bodyguard_jawara": ("bodyguard", "char_bodyguard_jawara.png"),
    "hunter_rimba": ("hunter", "char_hunter_rimba.png"),
    "mayor_beskap": ("mayor", "char_mayor_beskap.png"),
    "cindaku_bodas": ("cindaku", "char_cindaku_bodas.png"),
}

FALLBACK_COLORS = {"cindaku": (230, 120, 20), "villager": (120, 200, 110), "bodyguard": (80, 130, 220),
                   "hunter": (200, 150, 60), "mayor": (230, 200, 70), "seer": (170, 110, 220)}

# Role yang penampilannya terlihat oleh SEMUA pemain. Kosong = rahasia (semua tampak seperti warga,
# kecuali sesama Cindaku). Contoh bila Kepala Desa harus terlihat publik: {"mayor"}
REVEALED_TO_ALL = set()

_cache = {}


class SpriteSet:
    def __init__(self, role, right, idle, anchor, skin=None):
        self.role = role
        self.skin = skin              # None = tampilan default
        self.key = (role, skin)
        self.right = right
        self.left = [pygame.transform.flip(f, True, False) for f in right]
        self.idle = idle
        self.w, self.h = right[0].get_size()
        self.anchor = {"right": anchor, "left": self.w - 1 - anchor}

    def frames(self, facing):
        return self.left if facing == "left" else self.right

    def frame(self, facing, index):
        fr = self.frames(facing)
        return fr[int(index) % len(fr)]

    def idle_frame(self, facing):
        return self.frames(facing)[self.idle]


def _fallback(role):
    surf = pygame.Surface((26, 52), pygame.SRCALPHA)
    surf.fill(FALLBACK_COLORS.get(role, (200, 200, 200)))
    return SpriteSet(role, [surf], 0, surf.get_width() // 2)


def skin_for(role, skins):
    """Skin yang dipakai untuk `role` dari peta {role: skin_id} (None = default / tidak valid)."""
    sid = (skins or {}).get(role) if isinstance(skins, dict) else None
    return sid if sid in SKINS and SKINS[sid][0] == role else None


def encode_skins(skins):
    """{role: skin_id} -> string ringkas untuk paket jaringan, mis. "seer_putih,villager_merah"."""
    return ",".join(sorted(s for r, s in (skins or {}).items() if skin_for(r, skins) == s))


def decode_skins(text):
    """Kebalikan encode_skins; entri tak dikenal dibuang."""
    out = {}
    for sid in str(text or "").split(","):
        sid = sid.strip()
        if sid in SKINS:
            out[SKINS[sid][0]] = sid
    return out


def get(role, skin=None):
    """SpriteSet untuk `role` dengan skin `skin` (di-cache). Aman dipanggil berulang."""
    if role not in LOOKS:
        role = "villager"
    if skin not in SKINS or SKINS[skin][0] != role:
        skin = None
    key = (role, skin)
    if key in _cache:
        return _cache[key]
    fname, count, anchor, idle = LOOKS[role]
    if skin:
        fname = SKINS[skin][1]
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "sprites", fname)
    try:
        sheet = pygame.image.load(path).convert_alpha()
        if SPRITE_SCALE != 1.0:
            sheet = pygame.transform.scale(sheet, (round(sheet.get_width() * SPRITE_SCALE),
                                                   round(sheet.get_height() * SPRITE_SCALE)))
            anchor = round(anchor * SPRITE_SCALE)
        fw = sheet.get_width() // count
        frames = []
        for i in range(count):
            fr = pygame.Surface((fw, sheet.get_height()), pygame.SRCALPHA)
            fr.blit(sheet, (0, 0), (i * fw, 0, fw, sheet.get_height()))
            frames.append(fr)
        result = SpriteSet(role, frames, min(idle, count - 1), anchor, skin)
    except Exception as e:
        web_bridge.log(f"Gagal muat sprite {fname}:", e)
        result = get(role) if skin else _fallback(role)      # skin rusak/hilang -> tampilan default
    _cache[key] = result
    return result


def look_for(viewer_role, other_role):
    """Penampilan pemain lain di mata `viewer_role`."""
    if viewer_role == "ghost":          # hantu melihat wujud asli semua orang
        return other_role
    if other_role in REVEALED_TO_ALL:
        return other_role
    if other_role == "cindaku" and viewer_role == "cindaku":
        return "cindaku"
    return "villager"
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
FALLBACK_COLORS = {"cindaku": (230, 120, 20), "villager": (120, 200, 110), "bodyguard": (80, 130, 220),
                   "hunter": (200, 150, 60), "mayor": (230, 200, 70), "seer": (170, 110, 220)}

# Role yang penampilannya terlihat oleh SEMUA pemain. Kosong = rahasia (semua tampak seperti warga,
# kecuali sesama Cindaku). Contoh bila Kepala Desa harus terlihat publik: {"mayor"}
REVEALED_TO_ALL = set()

_cache = {}


class SpriteSet:
    def __init__(self, role, right, idle, anchor):
        self.role = role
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


def get(role):
    """SpriteSet untuk `role` (di-cache). Aman dipanggil berulang."""
    if role not in LOOKS:
        role = "villager"
    if role in _cache:
        return _cache[role]
    fname, count, anchor, idle = LOOKS[role]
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
        result = SpriteSet(role, frames, min(idle, count - 1), anchor)
    except Exception as e:
        web_bridge.log(f"Gagal muat sprite {fname}:", e)
        result = _fallback(role)
    _cache[role] = result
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
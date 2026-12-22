"""
Definisi 6 role CABHIK + aturan komposisinya.

Aturan (sesuai desain):
  * Cindaku (werewolf)  : minimal 1. Maksimal 2, TAPI 2 hanya boleh kalau
                          pemain >= 9. Di bawah itu (6-8 pemain) maksimal 1.
  * Hansip, Dukun, Pemburu, Kepala Desa : masing-masing 0 atau 1.
  * Warga Kampung       : minimal 1, jumlahnya OTOMATIS = sisa pemain
                          (jadi kalau role khusus dihilangkan, warga bertambah).

Konfigurasi (cfg) adalah dict kecil yang diatur host di lobby:
    {"auto": True/False, "cindaku": 1, "bodyguard": 1, "seer": 1, "hunter": 1, "mayor": 1}

  auto=True  : konfigurasi bawaan. Semua role khusus dipakai selama masih ada
               sisa untuk minimal 1 warga (prioritas: dukun, hansip, pemburu,
               kepala desa). Jadi 6 pemain = tepat 6 role, dan lobby kecil
               (saat tes) tetap bisa dimulai tanpa host mengatur apa-apa.
  auto=False : host sudah mengatur sendiri; angka di cfg dipakai apa adanya.
"""
import random

# ---------------------------------------------------------------------
# PENGATURAN PENTING
# ---------------------------------------------------------------------
# Selama masih tahap uji coba (mis. tes dengan 2 laptop) biarkan True:
# game boleh dimulai dengan minimal 2 pemain.
# Sebelum rilis, ubah jadi False -> minimal 6 pemain (sesuai desain).
TEST_MODE = False

# MODE DEBUG (khusus uji coba, WAJIB False saat rilis):
#   * game TIDAK PERNAH berakhir (tidak ada kondisi menang/kalah), jadi 1 Cindaku + 2 warga bisa tes malam berulang
#   * siang/voting dipercepat (lihat blok DEBUG di core/gameflow.py)
#   * F7 = panel developer: lompat ke pagi/voting/malam, +/- waktu, jeda jam, atur durasi fase
#   * HOST: F9 = lompat ke fase berikutnya, F10 = ulang malam (quest dibagi ulang)
DEBUG_MODE = False

MIN_PLAYERS = 6            # minimal pemain saat TEST_MODE = False
TEST_MIN_PLAYERS = 1       # minimal pemain saat TEST_MODE = True
TWO_CINDAKU_MIN_PLAYERS = 9

ROLE_ORDER = ["cindaku", "villager", "bodyguard", "seer", "hunter", "mayor"]
SPECIALS = ["bodyguard", "seer", "hunter", "mayor"]
AUTO_PRIORITY = ["seer", "bodyguard", "hunter", "mayor"]

# Deskripsi hanya teks tampilan di dialog Atur Role; silakan ubah sesuai aturan game Anda.
ROLES = {
    "cindaku":   {"name": "Cindaku",       "short": "Cindaku", "en": "Werewolf",
                  "desc": "Pemangsa yang menyamar sebagai warga",   "color": (214, 76, 76)},
    "villager":  {"name": "Warga Kampung", "short": "Warga",   "en": "Villager",
                  "desc": "Warga biasa, tanpa kemampuan khusus",    "color": (150, 200, 120)},
    "bodyguard": {"name": "Hansip",        "short": "Hansip",  "en": "Bodyguard",
                  "desc": "Melindungi satu warga setiap malam",     "color": (108, 160, 230)},
    "seer":      {"name": "Dukun",         "short": "Dukun",   "en": "Seer",
                  "desc": "Mengintip peran seorang pemain",         "color": (176, 124, 224)},
    "hunter":    {"name": "Pemburu",       "short": "Pemburu", "en": "Hunter",
                  "desc": "Menembak satu pemain tiap malam",        "color": (224, 150, 70)},
    "mayor":     {"name": "Kepala Desa",   "short": "Kades",   "en": "Mayor",
                  "desc": "Bisa menolak hasil voting (sekali)",    "color": (236, 204, 88)},
}


def min_players():
    return TEST_MIN_PLAYERS if TEST_MODE else MIN_PLAYERS


def max_cindaku(n):
    return 2 if n >= TWO_CINDAKU_MIN_PLAYERS else 1


def default_config():
    return {"auto": True, "cindaku": 1, "bodyguard": 1, "seer": 1, "hunter": 1, "mayor": 1}


def resolve(cfg, n):
    """Hitung jumlah tiap role untuk n pemain. Return (counts, error|None)."""
    cfg = cfg or default_config()
    cin = max(1, min(int(cfg.get("cindaku", 1) or 1), max_cindaku(n)))
    counts = {"cindaku": cin}
    used = cin
    if cfg.get("auto"):
        for rid in AUTO_PRIORITY:
            want = 1 if cfg.get(rid, 1) else 0
            if want and n - used - 1 >= 1:      # masih menyisakan >= 1 warga
                counts[rid] = 1
                used += 1
            else:
                counts[rid] = 0
    else:
        for rid in SPECIALS:
            counts[rid] = 1 if cfg.get(rid, 0) else 0
            used += counts[rid]
    counts["villager"] = n - used

    error = None
    if n < min_players():
        error = f"Minimal {min_players()} pemain untuk memulai."
    elif counts["villager"] < 1:
        error = "Role khusus terlalu banyak untuk jumlah pemain (Warga minimal 1)."
    return counts, error


def to_manual(cfg, n):
    """Ubah cfg (auto/manual) jadi cfg manual dengan nilai efektif saat ini."""
    counts, _ = resolve(cfg, n)
    out = {"auto": False, "cindaku": counts["cindaku"]}
    for rid in SPECIALS:
        out[rid] = counts[rid]
    return out


def assign(cfg, user_ids):
    """Acak role ke pemain. Return {user_id: role}."""
    ids = list(user_ids)
    counts, _ = resolve(cfg, len(ids))
    pool = []
    for rid in ROLE_ORDER:
        pool += [rid] * max(0, counts.get(rid, 0))
    while len(pool) < len(ids):          # pengaman (seharusnya tidak terjadi)
        pool.append("villager")
    pool = pool[:len(ids)]
    random.shuffle(pool)
    return dict(zip(ids, pool))


def summary(cfg, n):
    """Ringkasan satu baris, mis. 'Cindaku 1 · Warga 2 · Hansip 1'."""
    counts, _ = resolve(cfg, n)
    parts = [f"{ROLES[r]['short']} {counts[r]}" for r in ROLE_ORDER if counts.get(r, 0) > 0]
    return " · ".join(parts)
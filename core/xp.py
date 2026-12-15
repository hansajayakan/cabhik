"""
XP & level akun (tanpa pygame, bisa dites). Semua angka ada di blok konfigurasi ini.

XP didapat di akhir game (hanya bila game selesai). Dihitung tiap pemain dari statistik yang dicatat host
(snapshot "st"), lalu diklaim ke server lewat fungsi SQL award_xp (satu klaim per game).
"""

# ---- konfigurasi bobot (ubah di sini) ----
WIN_XP = {"warga": 60, "cindaku": 100}        # menang (peran khusus dihitung warga)
LOSE_XP = {"warga": 20, "cindaku": 30}        # kalah
ITEM_XP = 4                                   # tiap bahan api unggun yang disetor (warga)
IGNITE_XP = 8                                 # menyalakan api dengan batu api (warga)
SIDE_XP = 10                                  # quest sampingan selesai (warga)
SABOTAGE_XP = 10                              # sabotase api unggun berhasil (Cindaku)
KILL_XP = 15                                  # membunuh di malam hari (Cindaku; voting tidak dihitung)
MAX_XP = 300                                  # batas per game (sama dengan batas di SQL)

LEVEL_BASE, LEVEL_STEP = 100, 40              # XP dari level L ke L+1 = BASE + STEP*(L-1)


def team_of(role):
    return "cindaku" if role == "cindaku" else "warga"


def compute(role, win, stats):
    """Rincian XP satu pemain: ([(label, xp)], total). `stats` = dict hitungan dari host (boleh kosong)."""
    t = team_of(role)
    stats = stats or {}
    rows = [("Menang" if win else "Kalah", (WIN_XP if win else LOSE_XP)[t])]
    if t == "warga":
        for key, label, w in (("items", "Bahan api disetor", ITEM_XP), ("ignite", "Menyalakan api", IGNITE_XP),
                              ("side", "Quest sampingan", SIDE_XP)):
            n = int(stats.get(key, 0))
            if n > 0:
                rows.append(("%s x%d" % (label, n), n * w))
    else:
        for key, label, w in (("sab", "Sabotase", SABOTAGE_XP), ("kill", "Membunuh di malam hari", KILL_XP)):
            n = int(stats.get(key, 0))
            if n > 0:
                rows.append(("%s x%d" % (label, n), n * w))
    total = min(MAX_XP, sum(x for _, x in rows))
    return rows, total


def need_for(level):
    """XP yang dibutuhkan dari `level` ke level berikutnya."""
    return LEVEL_BASE + LEVEL_STEP * (max(1, level) - 1)


def level_info(total_xp):
    """XP kumulatif -> (level, xp di level ini, xp yang dibutuhkan untuk naik)."""
    lvl, left = 1, max(0, int(total_xp))
    while left >= need_for(lvl):
        left -= need_for(lvl)
        lvl += 1
    return lvl, left, need_for(lvl)


# ---- KOIN (skala ribuan; untuk Shop nanti). Struktur sama dengan XP ----
WIN_COIN = {"warga": 1000, "cindaku": 2000}
LOSE_COIN = {"warga": 300, "cindaku": 500}
ITEM_COIN = 75
IGNITE_COIN = 150
SIDE_COIN = 300
SABOTAGE_COIN = 200
KILL_COIN = 300
MAX_COIN = 8000                               # batas per game (sama dengan batas di SQL)

_XP_PER = {"items": ITEM_XP, "ignite": IGNITE_XP, "side": SIDE_XP, "sab": SABOTAGE_XP, "kill": KILL_XP}
_COIN_PER = {"items": ITEM_COIN, "ignite": IGNITE_COIN, "side": SIDE_COIN, "sab": SABOTAGE_COIN, "kill": KILL_COIN}
_LABEL = {"items": "Bahan api disetor", "ignite": "Menyalakan api", "side": "Quest sampingan",
          "sab": "Sabotase", "kill": "Membunuh di malam hari"}
_KEYS = {"warga": ("items", "ignite", "side"), "cindaku": ("sab", "kill")}


def reward(role, win, stats):
    """([(label, xp, koin)], total_xp, total_koin) untuk satu pemain di akhir game."""
    t = team_of(role)
    stats = stats or {}
    rows = [("Menang" if win else "Kalah", (WIN_XP if win else LOSE_XP)[t], (WIN_COIN if win else LOSE_COIN)[t])]
    for key in _KEYS[t]:
        n = int(stats.get(key, 0))
        if n > 0:
            rows.append(("%s x%d" % (_LABEL[key], n), n * _XP_PER[key], n * _COIN_PER[key]))
    return rows, min(MAX_XP, sum(r[1] for r in rows)), min(MAX_COIN, sum(r[2] for r in rows))

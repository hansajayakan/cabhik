"""
Quest malam (tanpa pygame, bisa dites sendiri).

  * QUEST UTAMA  = api unggun bersama. Tiap malam dibuat N "bahan" (kayu, ranting, air, jerami + 1 batu api untuk
    menyalakan). N menyesuaikan jumlah warga hidup dan sisa api semalam (lihat new_night), dibagi rata ke semua
    warga (non-Cindaku). Tiap bahan: ambil di titik sumbernya, lalu setorkan ke api unggun. Tiap bahan yang
    disetor menambah persen api; persen memperluas pandangan SEMUA warga.
  * Api unggun TERBAWA antar malam, tapi meredup FIRE_DECAY persen tiap subuh (diatur host di GameFlow).
  * CINDAKU bisa SABOTASE: di api unggun tahan tombol kerja SAB_HOLD detik -> satu bahan yang sudah disetor
    hilang (warga harus mengulang). Jeda SAB_COOLDOWN detik, maksimal SAB_MAX kali per malam.
  * QUEST SAMPINGAN = 1 per warga, hadiahnya untuk diri sendiri (efek "fx").

Host adalah juru acara: ia membuat quest tiap malam dan memvalidasi aksi. Seluruh keadaan ikut
snapshot GameFlow (to_snap / from_snap), jadi aman saat host berpindah.
"""
import json
import os
import random

ITEM_KINDS = ("wood", "twig", "water", "straw")      # jenis bahan biasa; "flint" = penyalaan (satu per malam)
PART = {
    "wood":  {"name": "Kayu",      "task": "Tebang pohon",       "src": "wood",  "hold": 3.0},
    "twig":  {"name": "Ranting",   "task": "Kumpulkan ranting",  "src": "twig",  "hold": 2.5},
    "water": {"name": "Air",       "task": "Ambil air",          "src": "water", "hold": 2.5},
    "straw": {"name": "Jerami",    "task": "Ambil jerami",       "src": "straw", "hold": 2.5},
    "flint": {"name": "Batu api",  "task": "Ambil batu api",     "src": "flint", "hold": 2.0},
}
DELIVER_HOLD = 1.5         # detik menahan tombol di api unggun untuk menyetor / menyalakan
IGNITE_NEEDS = 2           # bahan lain yang harus sudah disetor sebelum api bisa dinyalakan

# ---- skala & keseimbangan (ubah di sini) ----
ITEMS_PER_WARGA = 2        # target bahan per warga untuk mengisi api dari 0% ke 100%
MIN_ITEMS_PER_WARGA = 1    # sekecil apa pun kebutuhan, tiap warga minimal kebagian sekian bahan
FIRE_DECAY = 30            # api meredup sekian persen tiap subuh (terbawa ke malam berikutnya)
SAB_HOLD = 4.0             # Cindaku: detik menahan tombol di api unggun
SAB_COOLDOWN = 30.0        # Cindaku: jeda antar sabotase (detik)
SAB_MAX = 2                # Cindaku: maksimal sabotase per malam (satu tim Cindaku)
INTERACT_RANGE = 52        # jarak (px dunia) ke titik quest agar bisa berinteraksi

SIDE = {
    "herb":     {"name": "Petik herbal",     "need": 3, "src": "herb",     "hold": 2.0, "fx": "shield",
                 "reward": "Perisai semalam"},
    "amulet":   {"name": "Ambil jimat",      "need": 1, "src": "amulet",   "hold": 3.0, "fx": "speed",
                 "reward": "Lari lebih cepat"},
    "lantern":  {"name": "Cari lentera",     "need": 1, "src": "lantern",  "hold": 2.0, "fx": "lantern",
                 "reward": "Pandangan lebih luas"},
    "wash":     {"name": "Cuci tangan di sumur", "need": 1, "src": "water", "hold": 5.0, "fx": "cam",
                 "reward": "Sulit terlihat Cindaku"},
    "mappiece": {"name": "Cari pecahan peta", "need": 2, "src": "mappiece", "hold": 2.0, "fx": "map",
                 "reward": "Peta titik quest"},
    "pouch":    {"name": "Isi kantong",      "need": 2, "src": "pouch",    "hold": 2.0, "fx": "jump",
                 "reward": "Lompatan tinggi"},
}
SIDE_ORDER = tuple(SIDE)

# ---- efek hadiah sampingan ----
SPEED_MULT = 1.4           # fx "speed"
LANTERN_MULT = 1.3         # fx "lantern": jari-jari pandang pribadi
CAM_RANGE = 60             # fx "cam": Cindaku hanya melihatmu dalam jarak ini
JUMP_MULT = 1.8            # fx "jump"
VISION_FIRE_BONUS = 58     # tambahan jari-jari pandang (px) saat api unggun menyala penuh (semua bagian)



# ======================================================================
# Titik quest (posisi)
# ======================================================================
def load_points(base_dir, map_objects=None):
    """{jenis: [(x, y), ...]} dari object layer "Quest" di Tiled (bila ada), jika tidak dari
    assets/maps/quest_points.json. Kosong bila tak satu pun ada (quest dimatikan, game tetap jalan)."""
    pts = {}
    for kind, x, y in (map_objects or []):
        pts.setdefault(str(kind).strip().lower(), []).append((int(x), int(y)))
    if pts:
        return pts
    path = os.path.join(base_dir, "assets", "maps", "quest_points.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        for kind, lst in (raw.get("points") or {}).items():
            pts[kind] = [(int(p[0]), int(p[1])) for p in lst]
    except Exception:
        return {}
    return pts


def nearest_point(points, kind, x, y, rng=INTERACT_RANGE, skip=()):
    """(id, (px, py)) titik `kind` terdekat dalam jangkauan (id di `skip` dilewati), atau None. id = 'kind:indeks'."""
    best, best_d = None, rng * rng
    for i, (px, py) in enumerate(points.get(kind, ())):
        pid = "%s:%d" % (kind, i)
        d = (px - x) ** 2 + (py - y) ** 2
        if d <= best_d and pid not in skip:
            best, best_d = (pid, (px, py)), d
    return best


# ======================================================================
# Keadaan quest
# ======================================================================
class QuestState:
    def __init__(self):
        self.fire_carry = 0            # persen api di luar malam (terbawa antar malam)
        self.reset()

    def reset(self):
        self.items = []        # [{"k": jenis, "who": uid, "got": bool, "done": bool}]; item pertama = "flint"
        self.order = []        # urutan indeks bahan yang sudah disetor (sabotase mengambil yang terakhir)
        self.fire0 = 0         # persen api saat malam dimulai
        self.side = {}         # uid -> {"t": jenis, "pts": [id titik], "done": bool}
        self.fx = {}           # uid -> [nama efek]
        self.sab_n = 0         # jumlah sabotase malam ini
        self.sab_cd = 0.0      # sisa jeda sabotase (detik), hanya untuk tampilan; host memakai sab_ready_at
        self.sab_ready_at = 0.0

    @property
    def active(self):
        return bool(self.items)

    # ------------------------------------------------------------------ host
    def new_night(self, cycle, uids, seed="", fire0=0):
        """Bagikan quest untuk malam baru ke `uids` (pemain hidup non-Cindaku). fire0 = persen api terbawa."""
        self.reset()
        uids = sorted(str(u) for u in uids)
        self.fire0 = max(0, min(100, int(fire0)))
        if not uids:
            return
        rng = random.Random("%s:%s" % (seed, cycle))
        n = len(uids)
        missing = 100 - self.fire0
        total = max(MIN_ITEMS_PER_WARGA * n, int(-(-missing * ITEMS_PER_WARGA * n // 100)), 2)    # ceil
        total = min(total, 3 * n + 2)
        order = uids[:]
        rng.shuffle(order)
        kinds = ["flint"] + [ITEM_KINDS[i % len(ITEM_KINDS)] for i in range(total - 1)]
        rest = kinds[1:]
        rng.shuffle(rest)
        kinds = ["flint"] + rest
        for i, k in enumerate(kinds):
            self.items.append({"k": k, "who": order[i % n], "got": False, "done": False})
        types = list(SIDE_ORDER)
        rng.shuffle(types)
        for i, u in enumerate(order):
            self.side[u] = {"t": types[i % len(types)], "pts": [], "done": False}
            self.fx[u] = []

    def gain(self):
        """Persen api per bahan yang disetor (semua bahan selesai = 100%)."""
        return (100 - self.fire0) / float(len(self.items)) if self.items else 0.0

    def host_sync_alive(self, alive):
        """Bahan milik pemain yang sudah tewas/keluar dilimpahkan ke pemain hidup. True bila berubah."""
        alive = sorted(str(u) for u in alive)
        if not alive or not self.items:
            return False
        changed = False
        for it in self.items:
            if not it["done"] and it["who"] not in alive:
                load = {u: sum(1 for q in self.items if q["who"] == u and not q["done"]) for u in alive}
                it["who"] = min(alive, key=lambda u: (load[u], u))
                it["got"] = False
                changed = True
        return changed

    def host_action(self, uid, ev, now=0.0):
        """Validasi & terapkan aksi pemain. Return True bila keadaan berubah."""
        uid, what = str(uid), ev.get("what")
        if what in ("get", "deliver"):
            try:
                i = int(ev.get("key"))
                it = self.items[i]
            except (TypeError, ValueError, IndexError):
                return False
            if it["who"] != uid or it["done"]:
                return False
            if what == "get":
                if it["got"]:
                    return False
                it["got"] = True
                return True
            if not it["got"]:
                return False
            if it["k"] == "flint" and self.delivered_others() < min(IGNITE_NEEDS, len(self.items) - 1):
                return False
            it["done"] = True
            self.order.append(i)
            return True
        if what == "side":
            sd = self.side.get(uid)
            pt = str(ev.get("pt", ""))
            if not sd or sd["done"] or pt in sd["pts"]:
                return False
            info = SIDE[sd["t"]]
            if pt.split(":")[0] != info["src"]:
                return False
            sd["pts"].append(pt)
            if len(sd["pts"]) >= info["need"]:
                sd["done"] = True
                self.fx.setdefault(uid, []).append(info["fx"])
            return True
        if what == "sabotage":                       # pemanggil (GameFlow) sudah memastikan pelaku = Cindaku hidup
            if int(ev.get("sn", 0)) != self.sab_n:          # kiriman ulang dari keputusan lama / sudah diterapkan
                return False
            if self.sab_n >= SAB_MAX or now < self.sab_ready_at or not self.order:
                return False
            i = self.order.pop()
            self.items[i]["done"] = False
            self.items[i]["got"] = False
            self.sab_n += 1
            self.sab_ready_at = now + SAB_COOLDOWN
            return True
        return False

    def reflects(self, uid, ev):
        """Apakah aksi `ev` sudah tercermin di keadaan (dipakai pengirim untuk berhenti mengulang)."""
        uid, what = str(uid), ev.get("what")
        if what in ("get", "deliver"):
            try:
                it = self.items[int(ev.get("key"))]
            except (TypeError, ValueError, IndexError):
                return True
            if it["who"] != uid:
                return True
            return it["got"] or it["done"] if what == "get" else it["done"]
        if what == "side":
            sd = self.side.get(uid)
            return not sd or sd["done"] or str(ev.get("pt")) in sd["pts"]
        if what == "sabotage":
            return self.sab_n > int(ev.get("sn", 0))
        return True

    # ------------------------------------------------------------------ snapshot
    def to_snap(self, now=0.0):
        if not self.items:
            return None
        return {"i": [[it["k"], it["who"], int(it["got"]), int(it["done"])] for it in self.items],
                "o": list(self.order), "f0": self.fire0,
                "s": {u: [s["t"], list(s["pts"]), int(s["done"])] for u, s in self.side.items()},
                "x": {u: list(v) for u, v in self.fx.items() if v},
                "sn": self.sab_n, "sc": round(max(0.0, self.sab_ready_at - now), 1)}

    def from_snap(self, d, now=0.0):
        self.reset()
        if not d:
            return
        for k, who, got, done in d.get("i") or []:
            self.items.append({"k": k, "who": str(who), "got": bool(got), "done": bool(done)})
        self.order = [int(i) for i in d.get("o") or []]
        self.fire0 = int(d.get("f0", 0))
        for u, (t, pts, done) in (d.get("s") or {}).items():
            self.side[str(u)] = {"t": t, "pts": list(pts), "done": bool(done)}
        for u, v in (d.get("x") or {}).items():
            self.fx[str(u)] = list(v)
        self.sab_n = int(d.get("sn", 0))
        self.sab_cd = float(d.get("sc", 0.0))
        self.sab_ready_at = now + self.sab_cd

    # ------------------------------------------------------------------ pertanyaan
    def delivered(self):
        return sum(1 for it in self.items if it["done"])

    def delivered_others(self):
        return sum(1 for it in self.items if it["done"] and it["k"] != "flint")

    def percent(self):
        """Persen api sekarang: sisa semalam + bahan yang sudah disetor."""
        if not self.items:
            return int(self.fire_carry)
        return min(100, int(round(self.fire0 + self.gain() * self.delivered())))

    def lit(self):
        return bool(self.items) and self.percent() >= 100

    def has_fx(self, uid, name):
        return name in self.fx.get(str(uid), ())

    def vision_bonus(self, pct=None):
        """Tambahan jari-jari pandang (px) untuk semua warga, mengikuti persen api unggun."""
        pct = self.percent() if pct is None else pct
        return int(VISION_FIRE_BONUS * max(0, min(100, pct)) / 100.0)

    def my_items(self, uid):
        return [i for i, it in enumerate(self.items) if it["who"] == str(uid)]

    def main_done(self, uid):
        """Semua bahan milik `uid` sudah disetor (atau ia tidak punya bahan)."""
        return all(self.items[i]["done"] for i in self.my_items(uid))

    def sab_state(self, now):
        """(status, detik) untuk Cindaku: 'ok' | 'cooldown' | 'empty' (tak ada bahan di api) | 'used'."""
        if self.sab_n >= SAB_MAX:
            return "used", 0
        left = self.sab_ready_at - now
        if left > 0:
            return "cooldown", int(left + 0.99)
        if not self.order:
            return "empty", 0
        return "ok", 0

    def my_tasks(self, uid):
        """Daftar tugas yang bisa dikerjakan `uid` sekarang. Tiap tugas:
        {"what","key","pt_kind","label","hold","blocked"(alasan atau "")}."""
        uid, out = str(uid), []
        for i in self.my_items(uid):
            it = self.items[i]
            if it["done"]:
                continue
            k = it["k"]
            if not it["got"]:
                out.append({"what": "get", "key": i, "pt_kind": PART[k]["src"],
                            "label": PART[k]["task"], "hold": PART[k]["hold"], "blocked": ""})
            else:
                blocked = ""
                if k == "flint" and self.delivered_others() < min(IGNITE_NEEDS, len(self.items) - 1):
                    blocked = "Butuh %d bahan lain disetor dulu" % IGNITE_NEEDS
                out.append({"what": "deliver", "key": i, "pt_kind": "bonfire",
                            "label": "Nyalakan api unggun" if k == "flint" else "Setor %s" % PART[k]["name"].lower(),
                            "hold": DELIVER_HOLD, "blocked": blocked})
        sd = self.side.get(uid)
        if sd and not sd["done"]:
            info = SIDE[sd["t"]]
            out.append({"what": "side", "key": sd["t"], "pt_kind": info["src"], "label": info["name"],
                        "hold": info["hold"], "blocked": "", "skip": list(sd["pts"])})
        return out

    def sab_task(self, now):
        """Tugas sabotase untuk Cindaku (tahan tombol kerja di api unggun)."""
        st, sec = self.sab_state(now)
        why = {"ok": "", "cooldown": "Sabotase siap %d dtk lagi" % sec, "empty": "Belum ada bahan di api",
               "used": "Jatah sabotase malam ini habis"}[st]
        return {"what": "sabotage", "key": "fire", "pt_kind": "bonfire", "label": "Sabotase api unggun",
                "hold": SAB_HOLD, "blocked": why}

    def bonfire_lines(self):
        """[(nama bahan, status)] untuk panel info api unggun (tanpa nama pemain)."""
        out = []
        for k in ITEM_KINDS:
            tot = sum(1 for it in self.items if it["k"] == k)
            if tot:
                out.append((PART[k]["name"], "%d/%d" % (sum(1 for it in self.items if it["k"] == k and it["done"]), tot)))
        fl = next((it for it in self.items if it["k"] == "flint"), None)
        if fl:
            out.append(("Nyalakan api", "Sudah" if fl["done"] else ("Dibawa" if fl["got"] else "Belum")))
        return out

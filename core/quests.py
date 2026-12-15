"""
Quest malam (tanpa pygame, bisa dites sendiri).

  * QUEST UTAMA  = menyalakan api unggun bersama. 5 bagian (kayu, ranting, air, jerami, batu api).
    Tiap bagian dipegang satu pemain (non-Cindaku): ambil bahan di titik sumbernya, lalu setorkan ke api unggun.
    Bagian "batu api" = menyalakan api, baru bisa setelah IGNITE_NEEDS bahan lain disetor.
    Tiap bagian yang selesai memperluas pandangan SEMUA warga (lihat vision_bonus).
  * QUEST SAMPINGAN = 1 per pemain, hadiahnya untuk diri sendiri (efek "fx").

Host adalah juru acara: ia membuat quest tiap malam dan memvalidasi aksi. Seluruh keadaan ikut
snapshot GameFlow (to_snap / from_snap), jadi aman saat host berpindah.
"""
import json
import os
import random

PARTS = ("wood", "twig", "water", "straw", "flint")
PART = {
    "wood":  {"name": "Kayu",      "task": "Tebang pohon",       "src": "wood",  "hold": 3.0},
    "twig":  {"name": "Ranting",   "task": "Kumpulkan ranting",  "src": "twig",  "hold": 2.5},
    "water": {"name": "Air",       "task": "Ambil air",          "src": "water", "hold": 2.5},
    "straw": {"name": "Jerami",    "task": "Ambil jerami",       "src": "straw", "hold": 2.5},
    "flint": {"name": "Batu api",  "task": "Ambil batu api",     "src": "flint", "hold": 2.0},
}
DELIVER_HOLD = 1.5         # detik menahan tombol di api unggun untuk menyetor / menyalakan
IGNITE_NEEDS = 2           # bahan lain yang harus sudah disetor sebelum api bisa dinyalakan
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
        self.reset()

    def reset(self):
        self.parts = {}        # bagian -> {"who": uid, "got": bool, "done": bool}
        self.side = {}         # uid -> {"t": jenis, "pts": [id titik], "done": bool}
        self.fx = {}           # uid -> [nama efek]

    @property
    def active(self):
        return bool(self.parts)

    # ------------------------------------------------------------------ host
    def new_night(self, cycle, uids, seed=""):
        """Bagikan quest untuk malam baru ke `uids` (pemain hidup non-Cindaku)."""
        self.reset()
        uids = sorted(str(u) for u in uids)
        if not uids:
            return
        rng = random.Random("%s:%s" % (seed, cycle))
        order = uids[:]
        rng.shuffle(order)
        for i, p in enumerate(PARTS):
            self.parts[p] = {"who": order[i % len(order)], "got": False, "done": False}
        types = list(SIDE_ORDER)
        rng.shuffle(types)
        for i, u in enumerate(order):
            self.side[u] = {"t": types[i % len(types)], "pts": [], "done": False}
            self.fx[u] = []

    def host_sync_alive(self, alive):
        """Bagian milik pemain yang sudah tewas/keluar dilimpahkan ke pemain hidup. True bila berubah."""
        alive = sorted(str(u) for u in alive)
        if not alive or not self.parts:
            return False
        changed = False
        for p in PARTS:
            ps = self.parts.get(p)
            if ps and not ps["done"] and ps["who"] not in alive:
                load = {u: sum(1 for q in self.parts.values() if q["who"] == u and not q["done"]) for u in alive}
                ps["who"] = min(alive, key=lambda u: (load[u], u))
                ps["got"] = False
                changed = True
        return changed

    def host_action(self, uid, ev):
        """Validasi & terapkan aksi pemain. Return True bila keadaan berubah."""
        uid, what = str(uid), ev.get("what")
        if what in ("get", "deliver"):
            p = ev.get("key")
            ps = self.parts.get(p)
            if not ps or ps["who"] != uid or ps["done"]:
                return False
            if what == "get":
                if ps["got"]:
                    return False
                ps["got"] = True
                return True
            if not ps["got"]:
                return False
            if p == "flint" and self.delivered_others() < IGNITE_NEEDS:
                return False
            ps["done"] = True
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
        return False

    def reflects(self, uid, ev):
        """Apakah aksi `ev` sudah tercermin di keadaan (dipakai pengirim untuk berhenti mengulang)."""
        uid, what = str(uid), ev.get("what")
        if what == "get":
            ps = self.parts.get(ev.get("key"))
            return not ps or ps["got"] or ps["done"] or ps["who"] != uid
        if what == "deliver":
            ps = self.parts.get(ev.get("key"))
            return not ps or ps["done"] or ps["who"] != uid
        if what == "side":
            sd = self.side.get(uid)
            return not sd or sd["done"] or str(ev.get("pt")) in sd["pts"]
        return True

    # ------------------------------------------------------------------ snapshot
    def to_snap(self):
        if not self.parts:
            return None
        return {"p": {p: [s["who"], int(s["got"]), int(s["done"])] for p, s in self.parts.items()},
                "s": {u: [s["t"], list(s["pts"]), int(s["done"])] for u, s in self.side.items()},
                "x": {u: list(v) for u, v in self.fx.items() if v}}

    def from_snap(self, d):
        self.reset()
        if not d:
            return
        for p, (who, got, done) in (d.get("p") or {}).items():
            self.parts[p] = {"who": str(who), "got": bool(got), "done": bool(done)}
        for u, (t, pts, done) in (d.get("s") or {}).items():
            self.side[str(u)] = {"t": t, "pts": list(pts), "done": bool(done)}
        for u, v in (d.get("x") or {}).items():
            self.fx[str(u)] = list(v)

    # ------------------------------------------------------------------ pertanyaan
    def delivered(self):
        return sum(1 for s in self.parts.values() if s["done"])

    def delivered_others(self):
        return sum(1 for p, s in self.parts.items() if s["done"] and p != "flint")

    def percent(self):
        return int(round(100.0 * self.delivered() / len(PARTS))) if self.parts else 0

    def lit(self):
        return bool(self.parts) and self.delivered() == len(PARTS)

    def has_fx(self, uid, name):
        return name in self.fx.get(str(uid), ())

    def vision_bonus(self):
        """Tambahan jari-jari pandang (px) untuk semua warga, bertahap menurut kemajuan api unggun."""
        return int(VISION_FIRE_BONUS * self.delivered() / len(PARTS)) if self.parts else 0

    def my_parts(self, uid):
        return [p for p in PARTS if self.parts.get(p, {}).get("who") == str(uid)]

    def main_done(self, uid):
        """Semua bagian utama milik `uid` sudah selesai (atau ia tidak punya bagian)."""
        mine = self.my_parts(uid)
        return all(self.parts[p]["done"] for p in mine)

    def my_tasks(self, uid):
        """Daftar tugas yang bisa dikerjakan `uid` sekarang. Tiap tugas:
        {"what","key","pt_kind","label","hold","blocked"(alasan atau "")}."""
        uid, out = str(uid), []
        for p in self.my_parts(uid):
            ps = self.parts[p]
            if ps["done"]:
                continue
            if not ps["got"]:
                out.append({"what": "get", "key": p, "pt_kind": PART[p]["src"],
                            "label": PART[p]["task"], "hold": PART[p]["hold"], "blocked": ""})
            else:
                blocked = ""
                if p == "flint" and self.delivered_others() < IGNITE_NEEDS:
                    blocked = "Butuh %d bahan lain disetor dulu" % IGNITE_NEEDS
                out.append({"what": "deliver", "key": p, "pt_kind": "bonfire",
                            "label": "Nyalakan api unggun" if p == "flint" else "Setor %s" % PART[p]["name"].lower(),
                            "hold": DELIVER_HOLD, "blocked": blocked})
        sd = self.side.get(uid)
        if sd and not sd["done"]:
            info = SIDE[sd["t"]]
            out.append({"what": "side", "key": sd["t"], "pt_kind": info["src"], "label": info["name"],
                        "hold": info["hold"], "blocked": "", "skip": list(sd["pts"])})
        return out

    def bonfire_lines(self):
        """[(nama bahan, status)] untuk panel info api unggun (tanpa nama pemain)."""
        out = []
        for p in PARTS:
            s = self.parts.get(p)
            if not s:
                st = "-"
            elif s["done"]:
                st = "Sudah"
            elif s["got"]:
                st = "Dibawa"
            else:
                st = "Belum"
            out.append(("Nyalakan api" if p == "flint" else PART[p]["name"], st))
        return out

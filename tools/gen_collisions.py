"""
Bangun ulang tabrakan (collision) peta dari ISI TILE-nya, lalu tulis ke file .tmx sebagai object layer polygon.
Jalankan dari folder proyek:

    python tools/gen_collisions.py                 # peta Desa Tepi Sungai (riverside)
    python tools/gen_collisions.py riverside --dry # hanya buat gambar cek, .tmx tidak diubah
    python tools/gen_collisions.py riverside --out=coba.tmx   # tulis hasil ke file lain

Hasil di .tmx (semua nama mengandung "Collision" -> dibaca core/tilemap.py, bisa diedit lagi di Tiled):
    Collision_Bangunan   rumah & balai desa (objek lama, TIDAK diubah)
    Collision_Air_Hutan  sungai + tepi hutan lebat (dari objek lama; tepi hutan dipangkas ke garis batang pohon)
    Collision_Pohon      pangkal batang tiap pohon (bukan area daun)
    Collision_Semak      semak, batu, tunggul
    Collision_Pagar      pagar & properti (tong, bangku, orang-orangan sawah, ...): hanya "jejak kaki"-nya
Jembatan/dermaga: bagian atas papan yang berbatasan dengan air diberi pita tabrakan supaya kepala karakter
tidak menembus ke air, dan dermaga bisa diinjak.

Gambar cek: tools/_collisions_<id>.png (merah = tabrakan baru).
Aman dijalankan berulang: run pertama menyimpan tabrakan buatan tangan ke layer tersembunyi "_sumber_tabrakan_asli"
(tidak dibaca game), dan tiap run membangun ulang kelima layer di atas dari sumber itu + isi tile.
Jadi: ubah rumah/sungai/hutan di layer sumber itu, BUKAN di layer Collision_* (layer itu ditimpa tiap run).
"""
import copy
import math
import os
import sys
import xml.etree.ElementTree as ET

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import pygame  # noqa: E402

pygame.init()
pygame.display.set_mode((8, 8))
from core import tilemap as T  # noqa: E402
from core import maps as M  # noqa: E402

# ----------------------------------------------------------------------
# PENGATURAN (px peta asli, 1 tile = 16 px)
# ----------------------------------------------------------------------
TRUNK_H = 10          # tinggi tabrakan batang pohon dari pangkal
FOOT_SHORT = 7        # benda pendek (pagar mendatar, tong, bangku): tinggi jejak kaki dari bawah
TALL_RUN = 28         # benda setinggi ini atau lebih (pagar tegak, tiang) diblokir penuh ...
TALL_TOP = 10         # ... kecuali bagian paling atasnya (kepala tiang)
FOREST_BRIDGE = 48    # celah antar batang <= 2x ini ditutup: hutan lebat tetap padat, tepinya = garis batang terluar
FOREST_CORE = 56      # bagian hutan lama yang lebih dari ini dari tepinya tetap padat (tidak ada "kantong" di tengah hutan)
SMALL_OBJ = 12000     # objek lama lebih kecil dari ini (px) di atas pohon/semak = kotak satu pohon -> diganti bentuk batang
DECK_LINK = 20        # ujung papan jembatan disambung ke daratan terdekat sejauh ini (melewati tepi sungai, bukan air)
DECK_BAND = 28        # jembatan: pita atas (berbatasan air) yang diblokir supaya kepala karakter (tinggi 36 px) tidak di atas air
DECK_MIN_WALK = 10    # ... tapi papan sempit tetap menyisakan sekian px yang bisa diinjak
SIMPLIFY = 1.0        # toleransi penyederhanaan polygon

SOURCE_GROUP = "_sumber_tabrakan_asli"   # salinan tabrakan buatan tangan (tersembunyi, tidak dibaca game): sumber tiap run
NEW_GROUPS = ("Collision_Bangunan", "Collision_Air_Hutan", "Collision_Pohon", "Collision_Semak", "Collision_Pagar")


# ----------------------------------------------------------------------
# mask helper (pygame.mask, tanpa numpy)
# ----------------------------------------------------------------------
def disk(r):
    m = pygame.mask.Mask((2 * r + 1, 2 * r + 1))
    for y in range(2 * r + 1):
        for x in range(2 * r + 1):
            if (x - r) ** 2 + (y - r) ** 2 <= r * r + r:
                m.set_at((x, y))
    return m


def dilate(m, r):
    if r <= 0:
        return m.copy()
    out = pygame.mask.Mask(m.get_size())
    m.convolve(disk(r), out, (-r, -r))
    return out


def erode(m, r):
    inv = m.copy()
    inv.invert()
    out = dilate(inv, r)
    out.invert()
    return out


def closing(m, r):
    return erode(dilate(m, r), r)


def opening(m, r):
    return dilate(erode(m, r), r)


def m_or(a, b):
    out = a.copy()
    out.draw(b, (0, 0))
    return out


def m_and(a, b):
    return a.overlap_mask(b, (0, 0))


def m_sub(a, b):
    out = a.copy()
    out.erase(b, (0, 0))
    return out


def poly_mask(size, pts):
    s = pygame.Surface(size, pygame.SRCALPHA)
    if len(pts) >= 3:
        pygame.draw.polygon(s, (255, 255, 255, 255), pts)
    return pygame.mask.from_surface(s, 127)


def simplify(pts, eps):
    """Douglas-Peucker untuk polygon tertutup."""
    if len(pts) < 4:
        return pts

    def dp(seq):
        if len(seq) < 3:
            return seq
        (x1, y1), (x2, y2) = seq[0], seq[-1]
        dx, dy = x2 - x1, y2 - y1
        n = math.hypot(dx, dy) or 1e-9
        best, bi = -1.0, 0
        for i in range(1, len(seq) - 1):
            x0, y0 = seq[i]
            d = abs(dy * x0 - dx * y0 + x2 * y1 - y2 * x1) / n if n > 1e-9 else math.hypot(x0 - x1, y0 - y1)
            if d > best:
                best, bi = d, i
        if best > eps:
            return dp(seq[:bi + 1])[:-1] + dp(seq[bi:])
        return [seq[0], seq[-1]]
    far = max(range(len(pts)), key=lambda i: (pts[i][0] - pts[0][0]) ** 2 + (pts[i][1] - pts[0][1]) ** 2)
    a = dp(pts[:far + 1])
    b = dp(pts[far:] + [pts[0]])
    out = a[:-1] + b[:-1]
    return out if len(out) >= 3 else pts


def keyhole(comp, protect):
    """Lubang di komponen yang berisi area `protect` (mis. papan dermaga) disambung ke luar lewat celah 2 px,
    supaya polygon luar tidak menutupnya."""
    w, h = comp.get_size()
    for _ in range(20):
        pts = comp.outline()
        if len(pts) < 3:
            return comp
        filled = poly_mask((w, h), pts)
        filled.draw(comp, (0, 0))
        holes = m_sub(filled, comp)
        holes = m_sub(holes, dilate(comp, 1))      # sisa tepi outline (setengah piksel) bukan lubang
        target = None
        for hole in holes.connected_components(4):
            if m_and(hole, protect).count() >= 20:
                target = hole
                break
        if target is None:
            return comp
        r = target.get_bounding_rects()[0]
        cx = r.centerx
        while cx < r.right and not target.get_at((cx, r.top)):
            cx += 1
        y = r.top - 1
        while y >= 0 and comp.get_at((cx, y)):
            comp.set_at((cx, y), 0)
            if cx + 1 < w:
                comp.set_at((cx + 1, y), 0)
            y -= 1
    return comp


def mask_polygons(m, min_px=10, protect=None):
    """Mask -> list polygon (titik di tepi luar piksel). Lubang di dalam komponen ikut terisi
    (kecuali lubang yang berisi area `protect`)."""
    out = []
    comps = m.connected_components(min_px)
    if protect is not None:
        cut = []
        for c in comps:
            cut += keyhole(c, protect).connected_components(min_px)
        comps = cut
    for comp in comps:
        grown = dilate(comp, 1)               # outline() lewat tengah piksel tepi: tumbuhkan 1 px supaya pas tepi asli
        pts = grown.outline()
        if len(pts) < 3:
            continue
        if pts[0] == pts[-1]:
            pts = pts[:-1]
        pts = [(x + 0.5, y + 0.5) for x, y in pts]
        pts = simplify(pts, SIMPLIFY)
        if len(pts) >= 3:
            out.append(pts)
    return out


def ellipse(cx, cy, rx, ry, n=10):
    return [(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n)) for i in range(n)]


# ----------------------------------------------------------------------
# baca peta
# ----------------------------------------------------------------------
class Map:
    def __init__(self, path):
        self.path = path
        self.tree = ET.parse(path)
        self.root = self.tree.getroot()
        r = self.root
        self.tw, self.th = int(r.get("tilewidth")), int(r.get("tileheight"))
        self.cols, self.rows = int(r.get("width")), int(r.get("height"))
        self.W, self.H = self.cols * self.tw, self.rows * self.th
        mapdir = os.path.dirname(os.path.abspath(path))
        self.tilesets = []
        for ts in r.findall("tileset"):
            img = ts.find("image")
            self.tilesets.append(T._Tileset(int(ts.get("firstgid")), ts.get("name"), int(ts.get("tilewidth")),
                                            int(ts.get("tileheight")), int(ts.get("columns")),
                                            int(ts.get("tilecount")),
                                            os.path.normpath(os.path.join(mapdir, img.get("source"))),
                                            img.get("trans"), int(ts.get("margin", 0)), int(ts.get("spacing", 0))))
        self.tilesets.sort(key=lambda t: t.firstgid)
        self.warn = []

    def ts_for(self, gid):
        gid &= T.GID_MASK
        found = None
        for ts in self.tilesets:
            if gid >= ts.firstgid:
                found = ts
        return found if found and gid - found.firstgid < found.count else None

    def tile(self, gid_full):
        ts = self.ts_for(gid_full)
        if ts is None:
            return None, None, None
        idx = (gid_full & T.GID_MASK) - ts.firstgid
        return ts, idx, ts.flipped(idx, gid_full & 0xE0000000, self.warn)

    def walk(self):
        """Yield (path, elem, offx, offy) untuk tiap layer/objectgroup yang terlihat."""
        def rec(e, path, ox, oy):
            for ch in e:
                if ch.get("visible", "1") == "0":
                    continue
                if ch.tag == "group":
                    yield from rec(ch, path + "/" + ch.get("name", ""), ox + T._f(ch.get("offsetx")),
                                   oy + T._f(ch.get("offsety")))
                elif ch.tag in ("layer", "objectgroup"):
                    yield (path + "/" + ch.get("name", ""), ch, ox + T._f(ch.get("offsetx")),
                           oy + T._f(ch.get("offsety")))
        yield from rec(self.root, "", 0.0, 0.0)

    def cells(self, layer, ox, oy):
        vals = T._decode_layer(layer.find("data"), self.warn, layer.get("name"))
        lw = int(layer.get("width", self.cols))
        for i, g in enumerate(vals or ()):
            if g:
                yield (i % lw, i // lw, round((i % lw) * self.tw + ox), round((i // lw) * self.th + oy), g)

    def render(self, pred, tile_pred=None):
        """Gambar semua tile layer yang path-nya lolos `pred` ke Surface RGBA (px peta asli)."""
        s = pygame.Surface((self.W, self.H), pygame.SRCALPHA)
        for path, el, ox, oy in self.walk():
            if el.tag != "layer" or not pred(path):
                continue
            for _c, _r, x, y, g in self.cells(el, ox, oy):
                ts, idx, img = self.tile(g)
                if img is not None and (tile_pred is None or tile_pred(ts, idx)):
                    s.blit(img, (x, y))
        return s


# ----------------------------------------------------------------------
# jenis sprite vegetasi per tile
# ----------------------------------------------------------------------
def veg_kind(ts, idx):
    """('tree'|'bush'|'rock'|'stump', id_blok) atau None (hiasan: rumput, bunga, jamur)."""
    if ts is None:
        return None
    n, c, r = ts.name, idx % ts.columns, idx // ts.columns
    if n == "Size_03":
        return ("tree", (c // 3, r // 6)) if c <= 11 else ("stump", (12, r // 2))
    if n == "Size_04":
        return ("tree", (c // 5, r // 8)) if c <= 19 else ("stump", (20, r // 2))
    if n == "free_pixel_16_woods":
        if 17 <= c <= 21 and r <= 4:
            return ("tree", "big")
        if 17 <= c <= 18 and 5 <= r <= 7:
            return ("tree", "small")
        if 19 <= c <= 20 and 5 <= r <= 7:
            return ("tree", "pine")
        if idx in (58, 147):
            return ("rock", idx)
        return None
    if n == "Vegetation":
        if c <= 11 and r <= 8:
            return ("bush", c // 3)               # semak bertumpuk di tileset: dipisah lewat komponen piksel
        if 12 <= c <= 14 and 4 <= r <= 8:
            return ("bush", "dead")
        return None                               # tanaman kecil & bunga (termasuk bunga ungu tinggi): hiasan
    if n == "Rocks":
        return ("rock", "rocks")
    return None


VEG_LAYERS = ("/Same/Trees/", "/Same/Town Hall/Trees", "/Same/Props2", "/Below/Terrains/TerrainDown")


def veg_instances(mp):
    """Kelompokkan tile vegetasi jadi satu sprite per 'stempel' (offset peta-tileset sama & bersebelahan)."""
    groups = {}
    for path, el, ox, oy in mp.walk():
        if el.tag != "layer" or not any(path.startswith(p) or path == p.rstrip("/") for p in VEG_LAYERS):
            continue
        for mc, mr, x, y, g in mp.cells(el, ox, oy):
            ts, idx, img = mp.tile(g)
            k = veg_kind(ts, idx)
            if not k or img is None:
                continue
            c, r = idx % ts.columns, idx // ts.columns
            key = (path, ts.name, k, mc - c, mr - r, g & 0xE0000000)
            groups.setdefault(key, {})[(mc, mr)] = (x, y, img)
    out = []
    for key, cells in groups.items():
        seen = set()
        for start in cells:
            if start in seen:
                continue
            comp, stack = [], [start]
            seen.add(start)
            while stack:
                cur = stack.pop()
                comp.append(cur)
                for d in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nb = (cur[0] + d[0], cur[1] + d[1])
                    if nb in cells and nb not in seen:
                        seen.add(nb)
                        stack.append(nb)
            xs = [cells[p][0] for p in comp]
            ys = [cells[p][1] for p in comp]
            x0, y0 = min(xs), min(ys)
            surf = pygame.Surface((max(xs) - x0 + 16, max(ys) - y0 + 16), pygame.SRCALPHA)
            for p in comp:
                x, y, img = cells[p]
                surf.blit(img, (x - x0, y - y0))
            m = pygame.mask.from_surface(surf, 127)
            # semak yang menempel di tileset bisa ikut satu stempel: pisahkan per komponen piksel
            parts = m.connected_components(24) if key[2][0] in ("bush", "rock", "stump") else [m]
            for part in parts:
                if part.count() >= 24:
                    out.append({"kind": key[2][0], "path": key[0], "x0": x0, "y0": y0, "mask": part})
    return out


def veg_shape(inst):
    """Polygon tabrakan (px peta) untuk satu sprite vegetasi."""
    m, x0, y0, kind = inst["mask"], inst["x0"], inst["y0"], inst["kind"]
    rects = m.get_bounding_rects()
    if not rects:
        return None
    bb = rects[0].unionall(rects[1:]) if len(rects) > 1 else rects[0]
    l, t, r, b = bb.left, bb.top, bb.right, bb.bottom
    w, h = r - l, b - t
    if kind == "tree":
        cx = (l + r) / 2.0
        # batang: baris sedikit di atas akar, ambil potongan piksel yang paling dekat ke tengah sprite
        lo, hi = None, None
        for yy in range(b - 16, b - 6):
            if yy < t:
                continue
            runs, x, inrun = [], l, False
            for x in range(l, r + 1):
                on = x < r and m.get_at((x, yy))
                if on and not inrun:
                    s0, inrun = x, True
                elif not on and inrun:
                    runs.append((s0, x))
                    inrun = False
            if not runs:
                continue
            best = min(runs, key=lambda ab: abs((ab[0] + ab[1]) / 2.0 - cx))
            if best[1] - best[0] > w * 0.6:           # baris ini masih daun/semak lebar: lewati
                continue
            lo = best[0] if lo is None else min(lo, best[0])
            hi = best[1] if hi is None else max(hi, best[1])
        if lo is None:
            lo, hi = cx - 4, cx + 4
        tw = hi - lo
        if tw > 16:                                   # jaga-jaga: batang tidak pernah selebar ini
            lo, hi = cx - 8, cx + 8
        lo, hi = lo + 1, hi - 1                       # sisi batang yang gelap/garis tepi tidak perlu ikut
        top, bot = b - TRUNK_H, b - 1
        pts = [(lo, top), (hi, top), (hi + 2, top + 4), (hi + 2, bot - 2), (hi, bot), (lo, bot),
               (lo - 2, bot - 2), (lo - 2, top + 4)]
    elif kind == "bush":
        pts = ellipse((l + r) / 2.0, b - h * 0.30, w * 0.43, h * 0.27)
    else:   # batu / tunggul
        pts = ellipse((l + r) / 2.0, b - h * 0.34, w * 0.45, h * 0.32, 8)
    return [(x0 + px, y0 + py) for px, py in pts]


# ----------------------------------------------------------------------
# jejak kaki benda tegak (pagar, tong, bangku, ...)
# ----------------------------------------------------------------------
def footprint(m):
    """Untuk tiap kolom: benda pendek -> FOOT_SHORT px terbawah; benda tinggi (pagar tegak) -> penuh kecuali kepalanya."""
    w, h = m.get_size()
    out = pygame.mask.Mask((w, h))
    for x in range(w):
        y = 0
        while y < h:
            if not m.get_at((x, y)):
                y += 1
                continue
            t = y
            while y < h and m.get_at((x, y)):
                y += 1
            L = y - t
            y0 = t + TALL_TOP if L >= TALL_RUN else max(t, y - FOOT_SHORT)
            for yy in range(y0, y):
                out.set_at((x, yy))
    return out


# ----------------------------------------------------------------------
# objek tabrakan lama
# ----------------------------------------------------------------------
def old_objects(mp):
    """Objek tabrakan sumber: dari layer tersembunyi SOURCE_GROUP bila ada (run kedua dst.), selain itu dari layer
    tabrakan yang ada (run pertama). Dengan begitu hasil tidak berubah walau tool dijalankan berulang."""
    out = []
    src = mp.root.find("objectgroup[@name='%s']" % SOURCE_GROUP)
    if src is not None:
        items = [("/" + SOURCE_GROUP, src, T._f(src.get("offsetx")), T._f(src.get("offsety")))]
    else:
        items = [it for it in mp.walk() if it[1].tag == "objectgroup" and "collision" in it[1].get("name", "").lower()]
    for path, el, ox, oy in items:
        for o in el.findall("object"):
            x, y = T._f(o.get("x")) + ox, T._f(o.get("y")) + oy
            poly = o.find("polygon")
            if poly is not None:
                pts = [(x + float(a), y + float(b)) for a, b in (p.split(",") for p in poly.get("points").split())]
            else:
                w, h = T._f(o.get("width")), T._f(o.get("height"))
                if w <= 0 or h <= 0:
                    continue
                pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
            out.append({"el": o, "group": el, "pts": pts, "mask": poly_mask((mp.W, mp.H), pts)})
    return out


def water_mask(mp):
    s = mp.render(lambda p: p.endswith("/TerrainRiver"))
    m = pygame.mask.Mask((mp.W, mp.H))
    for y in range(mp.H):
        for x in range(mp.W):
            r, g, b, a = s.get_at((x, y))
            if a > 127 and b > 100 and b > r + 60 and b >= g:
                m.set_at((x, y))
    return m


# ----------------------------------------------------------------------
def build(mp):
    size = (mp.W, mp.H)
    is_house = lambda p: "/Houses/" in p or "/Town Hall/" in p and "/Town Hall/Trees" not in p   # noqa: E731
    house_m = dilate(pygame.mask.from_surface(mp.render(is_house), 127), 2)

    no_fire = lambda ts, idx: ts is not None and not ts.name.startswith(("Bonfire", "Fire")) and veg_kind(ts, idx) is None  # noqa: E731
    fence_s = mp.render(lambda p: p.endswith("/Fences"))
    prop_s = mp.render(lambda p: p in ("/Same/Props", "/Same/Props2"), no_fire)
    solid_m = m_or(pygame.mask.from_surface(fence_s, 127), pygame.mask.from_surface(prop_s, 127))
    print("  pagar/properti: %d px" % solid_m.count())

    water = water_mask(mp)
    water_d = dilate(water, 3)
    print("  air: %d px" % water.count())

    insts = veg_instances(mp)
    canopy = pygame.mask.Mask(size)
    veg_polys = {"tree": [], "other": []}
    vegshape_m = pygame.mask.Mask(size)
    for it in insts:
        canopy.draw(it["mask"], (it["x0"], it["y0"]))
        pts = veg_shape(it)
        if pts:
            veg_polys["tree" if it["kind"] == "tree" else "other"].append((it["kind"], pts))
            vegshape_m.draw(poly_mask(size, pts), (0, 0))
    veg_all = mp.render(lambda p: any(p.startswith(v) or p == v.rstrip("/") for v in VEG_LAYERS),
                        lambda ts, idx: veg_kind(ts, idx) is not None)
    canopy_d = dilate(m_or(canopy, pygame.mask.from_surface(veg_all, 127)), 6)
    print("  vegetasi: %d pohon, %d semak/batu/tunggul" % (len(veg_polys["tree"]), len(veg_polys["other"])))

    keep_objs, W_part, V_part, K_part = [], pygame.mask.Mask(size), pygame.mask.Mask(size), pygame.mask.Mask(size)
    stats = {"bangunan": 0, "pagar/properti (dibuat ulang)": 0, "air/hutan/lain": 0}
    for ob in old_objects(mp):
        gname = ob["group"].get("name", "")
        m = ob["mask"]
        a = m.count()
        if not a:
            continue
        if m_and(m, house_m).count() >= 0.35 * a:
            keep_objs.append(ob)
            stats["bangunan"] += 1
            continue
        if m_and(m, dilate(solid_m, 3)).count() >= 0.30 * a and m_and(m, water_d).count() < 0.3 * a:
            stats["pagar/properti (dibuat ulang)"] += 1
            continue
        stats["air/hutan/lain"] += 1
        wpart = m_and(m, water_d)
        W_part.draw(wpart, (0, 0))
        rest = m_sub(m, water_d)
        on_veg = m_and(rest, canopy_d).count()
        if rest.count() and a < SMALL_OBJ and on_veg >= 0.3 * rest.count():
            continue                                   # kotak satu pohon/semak: sudah diganti bentuk batang/semak
        if rest.count() and on_veg >= 0.5 * rest.count():
            V_part.draw(rest, (0, 0))
        elif rest.count() >= 64:                      # sisa super kecil (mis. ujung atap) tidak perlu
            K_part.draw(rest, (0, 0))
            if "--verbose" in sys.argv:
                bb = rest.get_bounding_rects()
                print("    dipertahankan (bukan air/pohon):", ob["el"].get("id"), tuple(bb[0].unionall(bb[1:])) if bb else None)
    print("  objek lama:", stats)

    # hutan: tepi dipangkas ke garis batang, bagian dalam tetap padat
    print("  memangkas tepi hutan ...")
    border = pygame.mask.Mask(size)                  # tepi peta ikut "batang" supaya hutan di pinggir peta tertutup rapat
    for x in range(mp.W):
        border.set_at((x, 0))
        border.set_at((x, mp.H - 1))
    for y in range(mp.H):
        border.set_at((0, y))
        border.set_at((mp.W - 1, y))
    V_trim = m_and(V_part, m_or(closing(m_or(vegshape_m, m_and(border, V_part)), FOREST_BRIDGE),
                                erode(m_or(V_part, m_and(dilate(border, 1), V_part)), FOREST_CORE)))
    F = m_or(m_or(W_part, V_trim), K_part)

    # jembatan / dermaga
    deck_s = mp.render(lambda p: p.endswith("/Bridge") or p.endswith("/Bridge2"))
    deck = opening(pygame.mask.from_surface(deck_s, 127), 5)          # buang tiang tipis di air
    band = pygame.mask.Mask(size)
    for x in range(mp.W):
        y = 0
        while y < mp.H:
            if not deck.get_at((x, y)):
                y += 1
                continue
            t = y
            while y < mp.H and deck.get_at((x, y)):
                y += 1
            wet_above = any(0 <= t - k < mp.H and water.get_at((x, t - k)) for k in range(1, 6))
            if wet_above:
                for yy in range(t, t + max(0, min(DECK_BAND, y - t - DECK_MIN_WALK))):
                    band.set_at((x, yy))
    walk = m_sub(deck, band)
    F = m_sub(F, walk)
    # sambungkan ujung papan ke daratan (tepi sungai yang tertutup objek lama), hanya lewat piksel bukan air
    link = pygame.mask.Mask(size)
    for horiz in (True, False):
        n_out, n_in = (mp.H, mp.W) if horiz else (mp.W, mp.H)
        at = (lambda o, i: (i, o)) if horiz else (lambda o, i: (o, i))
        for o in range(n_out):
            i = 0
            while i < n_in:
                if not walk.get_at(at(o, i)):
                    i += 1
                    continue
                a = i
                while i < n_in and walk.get_at(at(o, i)):
                    i += 1
                for start, step in ((a - 1, -1), (i, 1)):
                    gap, j = [], start
                    while 0 <= j < n_in and len(gap) <= DECK_LINK:
                        pt = at(o, j)
                        if water.get_at(pt):
                            gap = None
                            break
                        if not F.get_at(pt):
                            break
                        gap.append(pt)
                        j += step
                    if gap and len(gap) <= DECK_LINK and 0 <= j < n_in:
                        for pt in gap:
                            link.set_at(pt)
    walk = m_or(walk, link)
    F = m_or(m_sub(F, link), band)
    # celah 1-2 px antara papan & daratan jangan sampai menutup jembatan: jalur papan selalu terbuka
    print("  jembatan: pita atas %d px, papan bisa diinjak %d px" % (band.count(), walk.count()))

    # benda tegak: jejak kaki
    solid_fp = footprint(solid_m)
    solid_fp = m_sub(closing(solid_fp, 1), walk)

    # pohon/semak yang sudah di dalam hutan padat tidak perlu objek sendiri
    inside = erode(F, 2)
    groups = {g: [] for g in NEW_GROUPS}
    for ob in keep_objs:
        groups["Collision_Bangunan"].append(("keep", ob))
    for pts in mask_polygons(F, 12, protect=walk):
        groups["Collision_Air_Hutan"].append(("poly", pts))
    for kind, pts in veg_polys["tree"] + veg_polys["other"]:
        pm = poly_mask(size, pts)
        if pm.count() and m_and(pm, inside).count() >= 0.9 * pm.count():
            continue
        groups["Collision_Pohon" if kind == "tree" else "Collision_Semak"].append(("poly", pts))
    for pts in mask_polygons(solid_fp, 6):
        groups["Collision_Pagar"].append(("poly", pts))
    return groups, {"water": water, "walk": walk, "canopy": canopy}


# ----------------------------------------------------------------------
def write(mp, groups):
    r = mp.root
    next_obj = int(r.get("nextobjectid", "1"))
    next_layer = int(r.get("nextlayerid", "1"))
    old = [el for el in r.iter("objectgroup") if "collision" in el.get("name", "").lower()]
    parent_of = {c: p for p in r.iter() for c in p}
    src = r.find("objectgroup[@name='%s']" % SOURCE_GROUP)
    if src is None:                          # run pertama: simpan tabrakan buatan tangan sebagai sumber (tersembunyi)
        src = ET.Element("objectgroup", {"id": str(next_layer), "name": SOURCE_GROUP, "visible": "0", "locked": "1"})
        next_layer += 1
        for el in old:
            for o in el.findall("object"):
                ox, oy = T._f(el.get("offsetx")), T._f(el.get("offsety"))
                if ox or oy:
                    o.set("x", _n(T._f(o.get("x")) + ox))
                    o.set("y", _n(T._f(o.get("y")) + oy))
                src.append(o)
        r.append(src)
    insert_at = None
    for el in old:
        p = parent_of[el]
        if insert_at is None and p is r:
            insert_at = list(r).index(el)
        p.remove(el)
    if insert_at is None:
        insert_at = list(r).index(src)
    for gname in reversed(NEW_GROUPS):
        g = ET.Element("objectgroup", {"id": str(next_layer), "name": gname})
        next_layer += 1
        for kind, item in groups[gname]:
            if kind == "keep":
                o = copy.deepcopy(item["el"])      # salinan objek lama apa adanya (id baru: sumbernya tetap disimpan)
                o.set("id", str(next_obj))
                next_obj += 1
                g.append(o)
                continue
            pts = item
            ox, oy = round(pts[0][0], 2), round(pts[0][1], 2)
            o = ET.SubElement(g, "object", {"id": str(next_obj), "x": _n(ox), "y": _n(oy)})
            next_obj += 1
            ET.SubElement(o, "polygon", {"points": " ".join("%s,%s" % (_n(x - ox), _n(y - oy)) for x, y in pts)})
        r.insert(insert_at, g)
    r.set("nextobjectid", str(next_obj))
    r.set("nextlayerid", str(next_layer))
    ET.indent(mp.tree, " ")
    mp.tree.write(mp.path, encoding="UTF-8", xml_declaration=True)


def _n(v):
    v = round(float(v), 2)
    return str(int(v)) if v == int(v) else ("%.2f" % v).rstrip("0").rstrip(".")


def preview(path, out):
    gm = T.load_map(path, scale=1)
    img = pygame.Surface((gm.width, gm.height))
    for k in ("below", "same", "above"):
        img.blit(getattr(gm, k), (0, 0))
    ov = pygame.Surface(img.get_size(), pygame.SRCALPHA)
    for rr in gm.obstacles:
        pygame.draw.rect(ov, (255, 0, 0, 110), rr)
    img.blit(ov, (0, 0))
    pygame.image.save(pygame.transform.scale(img, (gm.width * 2, gm.height * 2)), out)
    return gm


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry = "--dry" in sys.argv
    entry = M.get(args[0] if args else "riverside")
    path = os.path.join(ROOT, "assets", "maps", entry["file"])
    print("Peta:", path)
    mp = Map(path)
    groups, _dbg = build(mp)
    for g in NEW_GROUPS:
        print("  %-20s %d objek" % (g, len(groups[g])))
    if dry:
        out = os.path.join(ROOT, "tools", "_collisions_%s_dry.png" % entry["id"])
        img = mp.render(lambda p: "/Above" not in p)
        bg = pygame.Surface(img.get_size())
        bg.fill((30, 30, 30))
        bg.blit(img, (0, 0))
        ov = pygame.Surface(bg.get_size(), pygame.SRCALPHA)
        cols = {"Collision_Bangunan": (255, 0, 255), "Collision_Air_Hutan": (255, 0, 0), "Collision_Pohon": (255, 255, 0),
                "Collision_Semak": (0, 255, 255), "Collision_Pagar": (0, 120, 255)}
        for g in NEW_GROUPS:
            for kind, item in groups[g]:
                pts = item["pts"] if kind == "keep" else item
                pygame.draw.polygon(ov, cols[g] + (110,), pts)
                pygame.draw.polygon(ov, cols[g] + (255,), pts, 1)
        bg.blit(ov, (0, 0))
        pygame.image.save(pygame.transform.scale(bg, (mp.W * 2, mp.H * 2)), out)
        print("--dry: .tmx tidak diubah. Gambar cek:", out)
        return
    outs = [a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--out=")]
    if outs:                                   # tulis ke file lain (untuk dicek dulu)
        mp.path = os.path.abspath(outs[0])
        path = mp.path
    write(mp, groups)
    out = os.path.join(ROOT, "tools", "_collisions_%s.png" % entry["id"])
    gm = preview(path, out)
    print("Selesai: %d kotak tabrakan setelah dimuat game. Gambar cek: %s" % (len(gm.obstacles), out))


if __name__ == "__main__":
    main()

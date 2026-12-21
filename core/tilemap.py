"""
Loader peta TMX (Tiled) khusus CABHIK.

Kenapa tidak pakai pytmx? Untuk peta Cindaku_Village, pytmx 3.32 meratakan semua
grup (info Below/Same/Above hilang) dan mengabaikan offset grup/layer -- padahal
rumah-rumah di peta ditempatkan lewat offset grup. Loader ini menanganinya:

  * Grup tingkat atas menentukan LAPISAN GAMBAR:
        Below -> digambar di bawah pemain
        Same  -> digambar "sejajar" pemain (di-sort per baris tile: bagian peta yang
                 lebih ke selatan dari kaki pemain menutupi pemain)
        Above -> digambar di atas pemain (mis. pucuk pohon)
    Layer di luar grup dianggap Below.
  * Offset grup + offset layer dijumlahkan (seperti Tiled).
  * Flip/rotasi tile (flag horizontal/vertikal/diagonal) didukung.
  * Layer/grup/objectgroup yang disembunyikan (visible="0") tidak digambar.
  * Object layer dengan kata "collision" di namanya = tabrakan. Kotak -> Rect,
    poligon -> diubah jadi tumpukan kotak tipis.
  * Object layer bernama "Spawn" (objek titik atau kotak) = titik muncul pemain.
    Kalau tidak ada, pemain muncul di jalan (layer "Paths"/"Paths2") terdekat dari tengah peta.
  * Tile object (objek bergambar, mis. jendela) digambar sebagai tile biasa.
  * Tileset dimuat malas (hanya yang benar-benar dipakai), tileset eksternal (.tsx)
    yang filenya tidak ada dilewati dengan peringatan, bukan membuat game crash.

Semua digambar SEKALI saat peta dimuat ke tiga Surface besar (below/same/above),
lalu di-scale MAP_SCALE kali (nearest, tetap tajam) supaya ukuran dunia sama seperti
sebelumnya (tile 16px x 2 = 32px, sama dengan peta lama).
"""
import base64
import math
import os
import re
import struct
import time
import zlib
import xml.etree.ElementTree as ET
from bisect import bisect_right

import pygame

from . import web_bridge

# ---------------------------------------------------------------------
# PENGATURAN
# ---------------------------------------------------------------------
MAP_SCALE = 2             # pembesaran dunia. Peta 16px x 2 = 32px per tile. Ubah ke 1/3 bila
                          # karakter terasa terlalu besar/kecil dibanding peta.
BLEND_ALPHA = 80          # keburaman (0-255) layer bermode campuran seperti 'overlay'
STRIP = 4                 # tinggi irisan saat poligon tabrakan diubah jadi kotak (px peta asli)
SPAWN_LAYERS = ("paths", "paths2")      # layer jalan: tempat pemain muncul bila tidak ada objek "Spawn"
SPAWN_OBJECT_NAMES = ("spawn", "spawns", "spawnpoint", "spawnpoints")   # (kini: nama apa pun yang mengandung "spawn")
JUMPABLE_LAYERS = ("pagar", "fence")    # object layer tabrakan yang boleh dilompati (lompatan tinggi), mis. Collision_Pagar
EXIT_SIZE = (24, 14)      # ukuran area "Exit" bila di Tiled hanya berupa titik (px peta asli)
_HOUSE_RE = re.compile(r"house[\s_\-]*0*(\d+)", re.I)


def _house_no(name):
    """'House1' -> 1, 'House_03' -> 3, 'house 10' -> 10, selain itu None."""
    m = _HOUSE_RE.search(name or "")
    return int(m.group(1)) if m else None
SPAWN_SPREAD = 8          # pemain disebar di N titik bebas terdekat supaya tidak menumpuk

CELL = 64                 # ukuran sel (px dunia) untuk melewati area transparan saat menggambar

FLIP_H, FLIP_V, FLIP_D = 0x80000000, 0x40000000, 0x20000000
GID_MASK = 0x1FFFFFFF
CATEGORIES = ("below", "same", "above")


def _f(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _find_file(path):
    """Cari file; kalau huruf besar/kecilnya beda (aman di Windows, gagal di web),
    cocokkan tanpa peduli huruf supaya tetap ketemu."""
    if os.path.exists(path):
        return path
    folder, name = os.path.split(path)
    try:
        for entry in os.listdir(folder or "."):
            if entry.lower() == name.lower():
                return os.path.join(folder, entry)
    except OSError:
        pass
    return None


# ======================================================================
# Tileset
# ======================================================================
class _Tileset:
    def __init__(self, firstgid, name, tw, th, columns, count, image_path, trans, margin, spacing):
        self.firstgid, self.name = firstgid, name
        self.tw, self.th = tw, th
        self.columns, self.count = columns, count
        self.image_path, self.trans = image_path, trans
        self.margin, self.spacing = margin, spacing
        self.is_water = "water" in name.lower()
        self._image = None
        self._loaded = False
        self._flipped = {}

    def image(self, warnings):
        if not self._loaded:
            self._loaded = True
            real = _find_file(self.image_path)
            if real is None:
                warnings.append(f"Tileset '{self.name}': file gambar tidak ditemukan -> {self.image_path}")
                return None
            try:
                img = pygame.image.load(real)
                try:
                    img = img.convert_alpha()
                except pygame.error:
                    pass
                if self.trans:
                    r, g, b = (int(self.trans[i:i + 2], 16) for i in (0, 2, 4))
                    if img.get_flags() & pygame.SRCALPHA:
                        pygame.transform.threshold(img, img, (r, g, b), (0, 0, 0, 255), (0, 0, 0, 0), 1, None, True)
                self._image = img
            except (pygame.error, FileNotFoundError, OSError) as e:
                warnings.append(f"Tileset '{self.name}': gagal memuat {real}: {e}")
        return self._image

    def area(self, idx):
        col, row = idx % self.columns, idx // self.columns
        return pygame.Rect(self.margin + col * (self.tw + self.spacing),
                           self.margin + row * (self.th + self.spacing), self.tw, self.th)

    def flipped(self, idx, flags, warnings):
        key = (idx, flags)
        tile = self._flipped.get(key)
        if tile is None:
            img = self.image(warnings)
            if img is None:
                return None
            tile = pygame.Surface((self.tw, self.th), pygame.SRCALPHA)
            tile.blit(img, (0, 0), self.area(idx))
            if flags & FLIP_D:      # diagonal = transpose (putar 90 lalu flip vertikal)
                tile = pygame.transform.flip(pygame.transform.rotate(tile, 90), False, True)
            if flags & FLIP_H:
                tile = pygame.transform.flip(tile, True, False)
            if flags & FLIP_V:
                tile = pygame.transform.flip(tile, False, True)
            self._flipped[key] = tile
        return tile


# ======================================================================
# Hasil: GameMap
# ======================================================================
class GameMap:
    def __init__(self):
        self.cols = self.rows = 0
        self.tile = 32                  # tinggi satu baris tile dalam px DUNIA (setelah scale)
        self.scale = 1
        self.width = self.height = 0    # ukuran dunia (px, setelah scale)
        self.below = self.same = self.above = None
        self.obstacles = []             # list[pygame.Rect], px dunia
        self.no_jump = set()            # (x,y,w,h) rintangan yang TIDAK boleh dilompati walau tipis (air, pohon, polygon)
        self.path_spawns = []           # titik dari layer jalan (px dunia)
        self.object_spawns = []         # titik dari objectgroup "Spawn" (px dunia)
        self.doors = {}                 # nomor rumah -> [Rect pemicu pintu] (px dunia)
        self.exits = []                 # [Rect] pemicu keluar (peta dalam rumah)
        self.quest_objects = []         # [(jenis, x, y)] dari object layer "Quest" (px dunia); kosong = pakai quest_points.json
        self.bonfire_spot = None        # (x, y) kaki api unggun bawaan peta (px dunia); tile-nya TIDAK digambar (diganti api quest)
        self.tile_marks = {}            # jenis ("water","tree","farm","rock","veg") -> [(x, y)] pusat tile (px dunia)
        self.warnings = []
        self._cells = {}                # key -> set sel (cx, cy) yang ada isinya (hanya same/above)

    # ---- menggambar
    def _scan_cells(self, key):
        surf = getattr(self, key)
        cells = set()
        for cy in range((self.height + CELL - 1) // CELL):
            for cx in range((self.width + CELL - 1) // CELL):
                r = pygame.Rect(cx * CELL, cy * CELL, CELL, CELL).clip(surf.get_rect())
                if r.w and r.h and surf.subsurface(r).get_bounding_rect(1).w:
                    cells.add((cx, cy))
        self._cells[key] = cells

    def draw(self, key, dst, view, y0=None, y1=None):
        """Gambar lapisan `key` ('below'/'same'/'above') bagian `view` (Rect dunia) ke `dst`.
        y0/y1 membatasi ke pita baris tertentu. Sel yang kosong dilewati: blit transparan
        di layar besar adalah bagian paling mahal, dan sebagian besar lapisan atas kosong."""
        surf = getattr(self, key)
        top = max(view.top if y0 is None else max(view.top, y0), 0)
        bot = min(view.bottom if y1 is None else min(view.bottom, y1), self.height)
        x0, x1 = max(view.left, 0), min(view.right, self.width)
        if x1 <= x0 or bot <= top:
            return
        cells = self._cells.get(key)
        if cells is None:
            dst.blit(surf, (x0 - view.left, top - view.top), (x0, top, x1 - x0, bot - top))
            return
        for cy in range(top // CELL, (bot - 1) // CELL + 1):
            ya, yb = max(top, cy * CELL), min(bot, (cy + 1) * CELL)
            for cx in range(x0 // CELL, (x1 - 1) // CELL + 1):
                if (cx, cy) in cells:
                    xa, xb = max(x0, cx * CELL), min(x1, (cx + 1) * CELL)
                    dst.blit(surf, (xa - view.left, ya - view.top), (xa, ya, xb - xa, yb - ya))

    # ---- titik muncul pemain
    def _free(self, player, x, y):
        player.hitbox.midbottom = (int(x), int(y))
        hb = player.hitbox
        return (hb.left >= 0 and hb.top >= 0 and hb.right <= self.width and hb.bottom <= self.height
                and hb.collidelist(self.obstacles) == -1)

    def trigger_hit(self, hitbox, rects):
        """Indeks rect di `rects` yang disentuh `hitbox`, atau -1."""
        return hitbox.collidelist(rects) if rects else -1

    def touching_any_trigger(self, hitbox):
        if self.exits and hitbox.collidelist(self.exits) != -1:
            return True
        return any(hitbox.collidelist(rs) != -1 for rs in self.doors.values())

    def place_at_door(self, player, house_no):
        """Taruh pemain tepat di depan (bawah) pintu rumah `house_no`, di titik bebas tabrakan dan
        di luar area pemicu pintu. Return False bila rumah itu tidak punya pintu."""
        rects = self.doors.get(house_no)
        if not rects:
            return False
        door = rects[0]
        all_doors = [r for rs in self.doors.values() for r in rs]
        best = None
        for dy in range(0, 200, 8):
            for dx in (0, -8, 8, -16, 16, -24, 24, -32, 32, -48, 48):
                x, y = door.centerx + dx, door.bottom + dy + 4
                if self._free(player, x, y) and player.hitbox.collidelist(all_doors) == -1:
                    d = abs(dx) + dy
                    if best is None or d < best[0]:
                        best = (d, x, y)
            if best and dy >= 24:
                break
        if best is None:
            return False
        player.hitbox.midbottom = (int(best[1]), int(best[2]))
        player.pos = pygame.math.Vector2(player.hitbox.topleft)
        player.sync_rect()
        return True

    def place_player(self, player, key=""):
        """Taruh `player` di titik muncul yang bebas tabrakan. `key` (mis. user id) dipakai
        untuk menyebar pemain ke titik-titik berbeda secara deterministik."""
        cx, cy = self.width // 2, self.height // 2
        pools = []
        if self.object_spawns:
            pools.append(list(self.object_spawns))
        pools.append(sorted(self.path_spawns, key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2))
        t = self.tile
        pools.append(sorted(((x, y) for y in range(t, self.height, t) for x in range(t, self.width, t)),
                            key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2))

        free = []
        for pool in pools:
            for (x, y) in pool:
                if self._free(player, x, y):
                    free.append((x, y))
                    if len(free) >= SPAWN_SPREAD:
                        break
            if free:
                break
        if not free:
            free = [(cx, cy)]
        spot = free[sum(map(ord, str(key))) % len(free)]

        player.hitbox.midbottom = (int(spot[0]), int(spot[1]))
        player.pos = pygame.math.Vector2(player.hitbox.topleft)
        player.sync_rect()
        return spot


# ======================================================================
# Poligon -> kotak
# ======================================================================
def _poly_rects(ox, oy, pts, strip=STRIP):
    """Ubah poligon (titik relatif terhadap (ox,oy)) jadi list [x,y,w,h] (px peta asli)."""
    n = len(pts)
    if n < 3:
        return []
    abs_pts = [(ox + px, oy + py) for px, py in pts]
    y0 = math.floor(min(p[1] for p in abs_pts))
    y1 = math.ceil(max(p[1] for p in abs_pts))
    out, open_rects = [], {}
    y = y0
    while y < y1:
        h = min(strip, y1 - y)
        ym = y + h / 2.0
        xs = []
        for i in range(n):
            ax, ay = abs_pts[i]
            bx, by = abs_pts[(i + 1) % n]
            if (ay <= ym < by) or (by <= ym < ay):
                xs.append(ax + (ym - ay) * (bx - ax) / (by - ay))
        xs.sort()
        now_open = {}
        for a, b in zip(xs[0::2], xs[1::2]):
            x_l, x_r = math.floor(a), math.ceil(b)
            if x_r - x_l < 1:
                continue
            prev = open_rects.get((x_l, x_r - x_l))
            if prev is not None and prev[1] + prev[3] == y:      # sambung ke kotak di atasnya
                prev[3] += h
                now_open[(x_l, x_r - x_l)] = prev
            else:
                rect = [x_l, y, x_r - x_l, h]
                out.append(rect)
                now_open[(x_l, x_r - x_l)] = rect
        open_rects = now_open
        y += h
    return out


# ======================================================================
# Pemuatan
# ======================================================================
def _decode_layer(data_node, warnings, layer_name):
    enc = data_node.get("encoding")
    comp = data_node.get("compression")
    text = (data_node.text or "").strip()
    if enc == "csv":
        return [int(v) for v in text.replace("\n", "").split(",") if v.strip()]
    if enc == "base64":
        raw = base64.b64decode(text)
        if comp == "zlib":
            raw = zlib.decompress(raw)
        elif comp == "gzip":
            raw = zlib.decompress(raw, 16 + zlib.MAX_WBITS)
        elif comp:
            warnings.append(f"Layer '{layer_name}': kompresi '{comp}' tidak didukung (pakai CSV di Tiled)")
            return None
        return list(struct.unpack("<%dI" % (len(raw) // 4), raw))
    warnings.append(f"Layer '{layer_name}': encoding '{enc}' tidak didukung (pakai CSV di Tiled)")
    return None


def _steps(path, scale):
    """Generator: yield di sela pekerjaan berat, return GameMap lewat StopIteration.value."""
    t_start = time.time()
    gm = GameMap()
    warnings = gm.warnings
    root = ET.parse(path).getroot()
    mapdir = os.path.dirname(os.path.abspath(path))

    gm.cols, gm.rows = int(root.get("width")), int(root.get("height"))
    tw, th = int(root.get("tilewidth")), int(root.get("tileheight"))
    W, H = gm.cols * tw, gm.rows * th

    # ---- tileset
    tilesets = []
    for ts in root.findall("tileset"):
        firstgid = int(ts.get("firstgid"))
        node, base = ts, mapdir
        src = ts.get("source")
        if src:
            tsx = os.path.normpath(os.path.join(mapdir, src))
            real = _find_file(tsx)
            if real is None:
                warnings.append(f"Tileset eksternal '{src}' tidak ditemukan -> dilewati (aman bila tidak dipakai)")
                continue
            node, base = ET.parse(real).getroot(), os.path.dirname(real)
        img = node.find("image")
        if img is None:
            warnings.append(f"Tileset '{node.get('name')}' berisi kumpulan gambar: tidak didukung -> dilewati")
            continue
        ttw, tth = int(node.get("tilewidth", tw)), int(node.get("tileheight", th))
        margin, spacing = int(node.get("margin", 0)), int(node.get("spacing", 0))
        columns = int(node.get("columns", 0)) or max(1, (int(img.get("width")) - 2 * margin + spacing) // (ttw + spacing))
        count = int(node.get("tilecount", 0)) or 10 ** 9
        tilesets.append(_Tileset(firstgid, node.get("name", "?"), ttw, tth, columns, count,
                                 os.path.normpath(os.path.join(base, img.get("source"))),
                                 img.get("trans"), margin, spacing))
    tilesets.sort(key=lambda t: t.firstgid)
    firstgids = [t.firstgid for t in tilesets]

    def tileset_for(gid):
        i = bisect_right(firstgids, gid) - 1
        if i < 0:
            return None
        ts = tilesets[i]
        return ts if gid - ts.firstgid < ts.count else None

    surfaces = {"below": pygame.Surface((W, H)),
                "same": pygame.Surface((W, H), pygame.SRCALPHA),
                "above": pygame.Surface((W, H), pygame.SRCALPHA)}
    surfaces["below"].fill((30, 30, 30))

    def draw_gid(surf, gid_full, x, y):
        flags, gid = gid_full & 0xE0000000, gid_full & GID_MASK
        ts = tileset_for(gid)
        if ts is None:
            return
        idx = gid - ts.firstgid
        if flags:
            tile = ts.flipped(idx, flags, warnings)
            if tile is not None:
                surf.blit(tile, (x, y))
        else:
            img = ts.image(warnings)
            if img is not None:
                surf.blit(img, (x, y), ts.area(idx))

    rects_native = []        # tabrakan, px peta asli
    solid_native = set()     # indeks rects_native yang tidak boleh dilompati (irisan polygon / layer bukan pagar)
    path_cells = []          # (cx, cy) px peta asli
    spawn_native = []
    doors_native = {}        # nomor rumah -> [(x, y, w, h)]
    exits_native = []
    quest_native = []        # (jenis, x, y) px peta asli
    fire_cells = []          # tile api unggun bawaan: (x, y, kategori, gid). Kelompok api utama TIDAK digambar
                             # (diganti api quest); api hiasan lain digambar seperti biasa setelah semua layer.
    marks_native = {}        # jenis -> [(x, y)] px peta asli

    def cat_of(name):
        low = (name or "").strip().lower()
        if low in CATEGORIES:
            return low
        warnings.append(f"Grup '{name}' bukan Below/Same/Above -> dianggap Below")
        return "below"

    def walk(elem, ox, oy, cat, house=None):
        for ch in elem:
            tag = ch.tag
            if tag == "group":
                if ch.get("visible", "1") == "0":
                    continue
                yield from walk(ch, ox + _f(ch.get("offsetx")), oy + _f(ch.get("offsety")),
                                cat or cat_of(ch.get("name")), _house_no(ch.get("name")) or house)

            elif tag == "layer":
                name = ch.get("name", "")
                if ch.get("visible", "1") == "0":
                    continue
                vals = _decode_layer(ch.find("data"), warnings, name)
                if vals is None:
                    continue
                lw = int(ch.get("width", gm.cols))
                offx = round(ox + _f(ch.get("offsetx")))
                offy = round(oy + _f(ch.get("offsety")))
                surf = surfaces[cat or "below"]
                blend = (ch.get("mode") or "normal").lower()
                if blend != "normal":
                    # Mode campuran Tiled (overlay, dll.) tidak ada di pygame: gambar ke lapisan sementara
                    # lalu tempelkan transparan (pendekatan "cahaya lembut", mis. bayangan jendela).
                    surf = pygame.Surface((W, H), pygame.SRCALPHA)
                is_path = name.strip().lower() in SPAWN_LAYERS
                lname = name.strip().lower()
                for i, g in enumerate(vals):
                    if not g:
                        continue
                    x, y = (i % lw) * tw + offx, (i // lw) * th + offy
                    ts = tileset_for(g & GID_MASK)
                    tsn = ts.name.lower() if ts is not None else ""
                    if ("bonfire" in tsn or tsn.startswith("fire_")) and blend == "normal":
                        fire_cells.append((x, y, cat or "below", g))     # api unggun bawaan: diputuskan di akhir
                        continue
                    draw_gid(surf, g, x, y)
                    if ts is not None and house is None:
                        kind = ("water" if (ts.is_water or "river" in lname) else "farm" if tsn == "farm" else
                                "rock" if tsn == "rocks" else
                                "tree" if ("trunk" in lname or (lname.startswith("tree") and tsn.startswith("size_"))) else
                                "veg" if (tsn == "vegetation" and lname.startswith("vegetation")) else None)
                        if kind:
                            marks_native.setdefault(kind, []).append((x + tw / 2.0, y + th / 2.0))
                    if is_path:
                        if ts is not None and not ts.is_water:
                            path_cells.append((x + tw / 2.0, y + th / 2.0))
                if blend != "normal":
                    surf.set_alpha(BLEND_ALPHA)
                    surfaces[cat or "below"].blit(surf, (0, 0))
                yield

            elif tag == "objectgroup":
                name = (ch.get("name") or "").strip().lower()
                gox = ox + _f(ch.get("offsetx"))
                goy = oy + _f(ch.get("offsety"))
                visible = ch.get("visible", "1") != "0"
                is_collision = "collision" in name
                is_spawn = "spawn" in name
                is_doors = name == "doors"
                is_exit = name == "exit"
                is_quest = name == "quest"
                for obj in ch.findall("object"):
                    x, y = _f(obj.get("x")) + gox, _f(obj.get("y")) + goy
                    w, h = _f(obj.get("width")), _f(obj.get("height"))
                    if obj.get("gid") and visible and not is_collision:       # tile object (mis. jendela)
                        gid_full = int(obj.get("gid"))
                        ts = tileset_for(gid_full & GID_MASK)
                        tile_h = ts.th if ts else th
                        draw_gid(surfaces[cat or "below"], gid_full, round(x), round(y - tile_h))
                    elif is_collision:
                        poly = obj.find("polygon")
                        n0 = len(rects_native)
                        if poly is not None:
                            pts = [tuple(_f(v) for v in p.split(",")) for p in poly.get("points", "").split()]
                            rects_native.extend(_poly_rects(x, y, pts))
                        elif w > 0 and h > 0:
                            rects_native.append([math.floor(x), math.floor(y), math.ceil(w), math.ceil(h)])
                        # Lompatan tinggi hanya melewati PAGAR: irisan polygon (air, batang pohon) tampak "tipis"
                        # padahal bagian dari benda besar, jadi ditandai tidak bisa dilompati.
                        # Layer tabrakan berjenis (Collision_Bangunan, Collision_Air_Hutan, ...) selain pagar: semuanya padat.
                        if not any(k in name for k in JUMPABLE_LAYERS) and (poly is not None or name.startswith("collision_")):
                            solid_native.update(range(n0, len(rects_native)))
                    elif is_doors:
                        hn = _house_no(obj.get("name")) or house
                        if hn is None:
                            warnings.append("Objek di layer 'Doors' tanpa nomor rumah (beri nama folder House1, House2, ...)")
                        else:
                            if w <= 0 or h <= 0:
                                w, h = EXIT_SIZE
                                x, y = x - w / 2.0, y - h / 2.0
                            doors_native.setdefault(hn, []).append((x, y, w, h))
                    elif is_exit:
                        if w <= 0 or h <= 0:        # titik -> kotak kecil di sekitarnya
                            w, h = EXIT_SIZE
                            x, y = x - w / 2.0, y - h / 2.0
                        exits_native.append((x, y, w, h))
                    elif is_quest:
                        quest_native.append(((obj.get("name") or obj.get("type") or obj.get("class") or "").strip().lower(),
                                             x + w / 2.0, y + h / 2.0))
                    elif is_spawn or "spawn" in (obj.get("name") or "").lower():
                        spawn_native.append((x + w / 2.0, y + h / 2.0))
                yield

            # imagelayer & lainnya: diabaikan (biasanya hanya gambar referensi)

    yield from walk(root, 0.0, 0.0, None)

    # ---- api unggun bawaan: kelompok yang paling dekat ke tengah peta = api quest (tidak digambar);
    #      kelompok lain (api hiasan, mis. di kandang) digambar seperti tile biasa.
    main_fire = []
    if fire_cells:
        left, groups = list(fire_cells), []
        while left:
            grp, stack = [], [left.pop()]
            while stack:
                c = stack.pop()
                grp.append(c)
                near = [o for o in left if abs(o[0] - c[0]) <= tw and abs(o[1] - c[1]) <= th]
                for o in near:
                    left.remove(o)
                stack += near
            groups.append(grp)

        def dist_center(grp):
            gx = sum(c[0] for c in grp) / len(grp)
            gy = sum(c[1] for c in grp) / len(grp)
            return (gx - W / 2.0) ** 2 + (gy - H / 2.0) ** 2
        groups.sort(key=dist_center)
        main_fire = groups[0]
        for grp in groups[1:]:
            for x, y, cat_key, g in grp:
                draw_gid(surfaces[cat_key], g, x, y)

    # ---- hasil akhir: scale + convert
    gm.scale = scale
    gm.width, gm.height = int(round(W * scale)), int(round(H * scale))
    gm.tile = max(1, int(round(th * scale)))
    for key in CATEGORIES:
        surf = surfaces[key]
        if scale != 1:
            surf = pygame.transform.scale(surf, (gm.width, gm.height))
        try:
            surf = surf.convert() if key == "below" else surf.convert_alpha()
        except pygame.error:
            pass
        setattr(gm, key, surf)
        yield

    gm._scan_cells("same")
    gm._scan_cells("above")
    yield

    gm.obstacles = []
    for i, (x, y, w, h) in enumerate(rects_native):
        left, top = math.floor(x * scale), math.floor(y * scale)
        r = pygame.Rect(left, top, max(1, math.ceil((x + w) * scale) - left), max(1, math.ceil((y + h) * scale) - top))
        gm.obstacles.append(r)
        if i in solid_native:
            gm.no_jump.add(tuple(r))
    gm.path_spawns = [(cx * scale, cy * scale) for cx, cy in path_cells]
    gm.object_spawns = [(sx * scale, sy * scale) for sx, sy in spawn_native]

    def _scaled(r):
        x, y, w, h = r
        left, top = math.floor(x * scale), math.floor(y * scale)
        return pygame.Rect(left, top, max(1, math.ceil((x + w) * scale) - left), max(1, math.ceil((y + h) * scale) - top))
    gm.doors = {n: [_scaled(r) for r in rs] for n, rs in sorted(doors_native.items())}
    gm.exits = [_scaled(r) for r in exits_native]
    if main_fire:        # kaki api = tengah bawah blok tile api
        fx = sum(c[0] for c in main_fire) / len(main_fire) + tw / 2.0
        fy = max(c[1] for c in main_fire) + th
        gm.bonfire_spot = (fx * scale, (fy - 4) * scale)
    gm.tile_marks = {k: [(x * scale, y * scale) for x, y in v] for k, v in marks_native.items()}
    gm.quest_objects = [(k, qx * scale, qy * scale) for k, qx, qy in quest_native if k]

    web_bridge.log(f"Peta dimuat: {gm.cols}x{gm.rows} tile @ {tw}px, skala {scale} -> {gm.width}x{gm.height}px, "
                   f"{len(gm.obstacles)} kotak tabrakan, {len(gm.path_spawns)} titik jalan, "
                   f"{time.time() - t_start:.2f} dtk")
    for w in dict.fromkeys(warnings):
        web_bridge.log("PERINGATAN peta:", w)
    return gm


def load_map(path, scale=MAP_SCALE):
    """Muat peta secara sinkron (desktop / tes)."""
    gen = _steps(path, scale)
    try:
        while True:
            next(gen)
    except StopIteration as stop:
        return stop.value


async def load_map_async(path, scale=MAP_SCALE):
    """Muat peta sambil memberi napas ke browser di sela pekerjaan (halaman login tidak freeze)."""
    import asyncio
    gen = _steps(path, scale)
    while True:
        try:
            next(gen)
        except StopIteration as stop:
            return stop.value
        await asyncio.sleep(0)
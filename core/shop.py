"""
Data Shop skin (tanpa gambar; tampilannya di screens/menu_screen.py).

Server: supabase/shop.sql -- harga, saldo koin dan kepemilikan diputuskan di SERVER. Klien hanya menampilkan
dan meminta; hasil (keadaan terbaru) kembali lewat antrean window.cabhikShopEvents yang dibaca tick().

Skin yang dipakai disimpan ke ctx["skins"] ({role: skin_id}) supaya ikut ke dalam game (core/player.py).
"""
import time

from core import sprites, web_bridge

# (skin_id, role, nama, harga). Harga di sini hanya untuk tampilan awal; yang berlaku adalah harga server
# (supabase/shop.sql) yang ikut terkirim di shop_state dan menimpa nilai ini.
CATALOG = [
    ("villager_merah", "villager", "Kaos Merah", 2000),
    ("seer_putih", "seer", "Pangsi Putih", 3000),
    ("bodyguard_jawara", "bodyguard", "Jawara Hitam", 3000),
    ("hunter_rimba", "hunter", "Pemburu Rimba", 3000),
    ("mayor_beskap", "mayor", "Beskap Putih", 3000),
    ("cindaku_bodas", "cindaku", "Maung Bodas", 5000),
]
ROLE_ORDER = ["villager", "seer", "bodyguard", "hunter", "mayor", "cindaku"]
DEFAULT_NAME = "Default"
CONFIRM_SECONDS = 3.0      # tekan "Beli" lalu "Yakin?" dalam waktu ini
REQUEST_TIMEOUT = 20.0     # jawaban server tak kunjung datang -> tombol aktif lagi


def skins_of(role):
    return [c for c in CATALOG if c[1] == role]


def skin_info(skin_id):
    for c in CATALOG:
        if c[0] == skin_id:
            return c
    return None


class Shop:
    def __init__(self, ctx):
        self.ctx = ctx
        self.enabled = web_bridge.IS_WEB
        self.loaded = bool(ctx.get("shop_loaded"))
        self.error = ""
        self.fresh_coins = None                        # saldo dari jawaban server terakhir yang belum dibaca menu
        self.owned = set(ctx.get("skins_owned") or ())
        self.equipped = dict(ctx.get("skins") or {})
        self.prices = {c[0]: c[3] for c in CATALOG}
        self.pending = None                            # (jenis, skin/role, waktu kirim): satu permintaan sekaligus
        self.confirm = (None, 0.0)                     # (skin_id, batas waktu) untuk konfirmasi beli
        self._load_sent = 0.0

    # ---- status
    def price(self, skin_id):
        return int(self.prices.get(skin_id, 0))

    def is_equipped(self, role, skin_id):
        """skin_id None = skin default."""
        return self.equipped.get(role) == skin_id if skin_id else role not in self.equipped

    def busy(self):
        return self.pending is not None

    def confirming(self, skin_id):
        sid, until = self.confirm
        return sid == skin_id and time.time() < until

    # ---- permintaan
    def load(self):
        if not self.enabled or (self._load_sent and time.time() - self._load_sent < REQUEST_TIMEOUT):
            return
        self._load_sent = time.time()
        web_bridge.shop_load()

    def buy(self, skin_id, coins_now):
        """Tahap 1: minta konfirmasi; tahap 2 (dalam CONFIRM_SECONDS): kirim ke server.
        Return pesan untuk toast (teks, jenis) atau None."""
        if not self.enabled:
            return ("Shop hanya tersedia di versi web.", "err")
        info = skin_info(skin_id)
        if info is None or skin_id in self.owned or self.busy():
            return None
        if coins_now is not None and coins_now < self.price(skin_id):
            return ("Koin tidak cukup (butuh %s)." % format(self.price(skin_id), ","), "err")
        if not self.confirming(skin_id):
            self.confirm = (skin_id, time.time() + CONFIRM_SECONDS)
            return None
        self.confirm = (None, 0.0)
        self.pending = ("buy", skin_id, time.time())
        web_bridge.shop_buy(skin_id)
        return None

    def equip(self, role, skin_id):
        """skin_id None = kembali ke default."""
        if not self.enabled or self.busy() or self.is_equipped(role, skin_id):
            return
        if skin_id and skin_id not in self.owned:
            return
        self.confirm = (None, 0.0)
        self.pending = ("equip", role, time.time())
        web_bridge.shop_equip(role, skin_id or "")

    # ---- dipanggil tiap frame
    def _apply_state(self, st):
        if not isinstance(st, dict):
            return
        if isinstance(st.get("prices"), dict):
            for sid, p in st["prices"].items():
                if sid in self.prices:
                    try:
                        self.prices[sid] = int(p)
                    except (TypeError, ValueError):
                        pass
        self.owned = {s for s in (st.get("owned") or []) if skin_info(s)}
        eq = st.get("equipped") if isinstance(st.get("equipped"), dict) else {}
        self.equipped = {r: s for r, s in eq.items() if sprites.skin_for(r, eq) == s and s in self.owned}
        try:
            self.fresh_coins = int(st.get("coins", 0))      # dibaca + dikosongkan menu (saldo di pojok kiri atas)
        except (TypeError, ValueError):
            pass
        self.loaded = True
        self.error = ""
        self.ctx["skins"] = dict(self.equipped)          # dipakai saat game dimulai
        self.ctx["skins_owned"] = sorted(self.owned)
        self.ctx["shop_loaded"] = True

    def tick(self):
        """Proses jawaban server. Return list (teks, jenis) untuk toast; jenis: ok | err."""
        if not self.enabled:
            return []
        now = time.time()
        if self.pending and now - self.pending[2] > REQUEST_TIMEOUT:
            self.pending = None
        msgs = []
        for ev in web_bridge.shop_poll():
            kind, ok = ev.get("kind"), ev.get("status") == "ok"
            if kind == "state":
                self._load_sent = 0.0
                if ok:
                    self._apply_state(ev.get("state"))
                else:
                    self.error = ev.get("msg") or "Gagal memuat shop"
                continue
            if self.pending and self.pending[0] == kind:
                self.pending = None
            if not ok:
                msgs.append((ev.get("msg") or "Gagal", "err"))
                self.load()                                 # samakan lagi dengan server
                continue
            self._apply_state(ev.get("state"))
            info = skin_info(ev.get("skin"))
            if kind == "buy" and info:
                msgs.append(("Skin %s dibeli & dipakai!" % info[2], "ok"))
            elif kind == "equip":
                msgs.append(("Skin %s dipakai" % (info[2] if info else DEFAULT_NAME), "ok"))
        return msgs

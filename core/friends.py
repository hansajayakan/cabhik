"""
Data teman untuk menu Social (tanpa gambar; tampilannya ada di screens/menu_screen.py).

Server: supabase/friends.sql. Jalur: Python -> web_bridge -> game_bridge.js (cabhikFriend*) -> Supabase RPC,
hasil kembali lewat antrean window.cabhikFriendEvents yang dibaca tick() tiap frame.

Daftar teman + permintaan masuk diambil ulang berkala (lebih sering saat popup Social terbuka),
jadi titik merah di tombol Social muncul sendiri walaupun pemain tidak membuka apa pun.
"""
import re
import time

from core import web_bridge

QUERY_RE = re.compile(r"[A-Za-z0-9_]{2,16}")

REFRESH_IDLE = 15.0      # detik, popup Social tertutup
REFRESH_OPEN = 5.0       # detik, popup Social terbuka
LIST_TIMEOUT = 20.0      # jawaban server tidak datang -> boleh minta lagi


class Friends:
    def __init__(self):
        self.enabled = web_bridge.IS_WEB
        self.entries = []          # [{"id","username","rel"}] dari friend_list (rel: friend | incoming | sent)
        self.loaded = False
        self.error = ""
        self.query = ""
        self.results = None        # None = belum mencari; list = hasil terakhir
        self.searching = False
        self.busy = set()          # id pemain yang aksinya sedang dikirim
        self._list_wait = 0.0      # waktu permintaan daftar dikirim (0 = tidak menunggu)
        self._next = 0.0
        self._acted_at = 0.0       # waktu jawaban aksi terakhir; daftar yang diminta sebelum itu dibuang

    # ---- isi daftar
    def _by_rel(self, rel):
        return [e for e in self.entries if e.get("rel") == rel]

    @property
    def friends(self):
        return self._by_rel("friend")

    @property
    def incoming(self):
        return self._by_rel("incoming")

    @property
    def sent(self):
        return self._by_rel("sent")

    # ---- permintaan ke server
    def refresh(self):
        """Ambil ulang daftar secepatnya (frame berikutnya)."""
        self._next = 0.0

    def search(self, query):
        """Return pesan error (str) bila kata kunci tidak valid, selain itu None."""
        query = query.strip()
        if not QUERY_RE.fullmatch(query):
            return "Ketik 2-16 karakter: huruf, angka, atau _"
        self.query = query
        self.results = None
        self.searching = True
        web_bridge.friends_search(query)
        return None

    def act(self, op, other_id, name=""):
        if other_id in self.busy:
            return
        self.busy.add(other_id)
        web_bridge.friend_act(op, other_id, name)

    def _set_rel(self, other_id, rel, name=""):
        """Perbarui tampilan langsung, tanpa menunggu daftar berikutnya dari server."""
        for row in self.results or []:
            if row.get("id") == other_id:
                row["rel"] = rel
        mine = [e for e in self.entries if e.get("id") == other_id]
        if rel in ("none", "rejected"):
            self.entries = [e for e in self.entries if e.get("id") != other_id]
        elif mine:
            mine[0]["rel"] = rel
        elif rel in ("friend", "sent"):
            self.entries.append({"id": other_id, "username": name, "rel": rel})

    # ---- dipanggil tiap frame
    def tick(self, social_open):
        """Proses jawaban server. Return list (teks, jenis) untuk toast; jenis: ok | err | info | new."""
        if not self.enabled:
            return []
        now = time.time()
        if self._list_wait and now - self._list_wait > LIST_TIMEOUT:
            self._list_wait = 0.0
        if not self._list_wait and now >= self._next:
            self._list_wait = now
            web_bridge.friends_list()

        msgs = []
        for ev in web_bridge.friends_poll():
            kind, ok = ev.get("kind"), ev.get("status") == "ok"
            if kind == "list":
                sent_at, self._list_wait = self._list_wait, 0.0
                if sent_at and sent_at < self._acted_at:
                    self._next = 0.0               # diminta sebelum aksi terakhir -> isinya basi, minta lagi
                    continue
                self._next = now + (REFRESH_OPEN if social_open else REFRESH_IDLE)
                if not ok:
                    self.error = ev.get("msg") or "Gagal memuat teman"
                    continue
                old_in = {e["id"] for e in self.incoming}
                self.entries = [e for e in (ev.get("list") or []) if e.get("id")]
                self.error = ""
                if self.loaded:                    # permintaan baru sejak pengecekan terakhir
                    for e in self.incoming:
                        if e["id"] not in old_in:
                            msgs.append(("%s ingin berteman denganmu!" % e.get("username", "?"), "new"))
                self.loaded = True
            elif kind == "search":
                if ev.get("q") != self.query:
                    continue                       # hasil pencarian lama
                self.searching = False
                if ok:
                    self.results = [r for r in (ev.get("list") or []) if r.get("id")]
                else:
                    self.results = []
                    msgs.append((ev.get("msg") or "Pencarian gagal", "err"))
            elif kind == "act":
                oid, name, op = ev.get("id"), ev.get("name") or "pemain", ev.get("op")
                self.busy.discard(oid)
                self._acted_at = now
                if not ok:
                    msgs.append((ev.get("msg") or "Gagal", "err"))
                    continue
                rel = ev.get("rel")
                if op == "add":
                    self._set_rel(oid, rel, name)
                    if rel == "friend":
                        msgs.append(("Kamu sekarang berteman dengan %s" % name, "ok"))
                    else:
                        msgs.append(("Permintaan teman dikirim ke %s" % name, "ok"))
                elif rel == "friend":
                    self._set_rel(oid, "friend", name)
                    msgs.append(("Kamu sekarang berteman dengan %s" % name, "ok"))
                elif rel == "rejected":
                    self._set_rel(oid, "none")
                    msgs.append(("Permintaan dari %s ditolak" % name, "info"))
                else:
                    self._set_rel(oid, "none")
                    msgs.append(("Permintaan itu sudah tidak ada", "info"))
                self.refresh()
        return msgs

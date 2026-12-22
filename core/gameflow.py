"""
Alur permainan CABHIK:
    Hari N (siang) -> Voting N -> Malam N (bebas, kemampuan 1x) -> subuh -> Hari N+1 ... -> pemenang
    (Hari ke-1 tanpa voting: langsung Malam 1. Awal malam = jendela Hansip; serangan sesudahnya.)

Tanpa pygame, jadi bisa dites sendiri. Cara kerjanya:

  * HOST (pembuat room) adalah "juru acara": hanya dia yang menjalankan jam dan aturan.
  * Setiap perubahan (dan tiap detik) host menyiarkan SNAPSHOT keadaan ke semua pemain
    ({"e": "sync", ...}). Pemain lain hanya menerapkan snapshot itu, jadi pemain yang telat
    bergabung atau pesan yang hilang tidak merusak jalannya game.
  * Pemain mengirim aksi ke host: {"e": "use"} (kemampuan malam) dan {"e": "vote"} (voting).
  * Bila host MACET (tab di-background, layar HP mati, koneksi putus) dan snapshot berhenti datang
    lebih dari HOST_TIMEOUT detik, pemain online berikutnya OTOMATIS mengambil alih jadi host,
    melanjutkan dari snapshot terakhir. Bila host asli kembali, ia mengalah (lihat "epoch").
  * UI (play_screen) tidak perlu tahu jaringan: ia membaca properti di sini dan mengambil
    "efek" sekali-pakai lewat pop_effects().

Semua pengaturan waktu ada di bagian PENGATURAN di bawah.
"""
import time

from . import quests as Q
from . import roles as _roles

# ======================================================================
# PENGATURAN WAKTU & ATURAN  (ubah angka di sini)
# ======================================================================
DAY_SECONDS = 120         # lama sesi siang (bebas berkeliling).
VOTE_SECONDS = 30         # lama sesi voting.
SKIP_ASK_SECONDS = 15     # waktu pemain menjawab usul "percepat voting" (setuju bila > 50% pemain hidup)
SKIP_MIN_LEFT = 20        # usul hanya boleh bila sisa waktu siang lebih dari ini (detik)
COUNTDOWN_FROM = 10       # sisa detik voting saat hitung mundur + peringatan "masuk rumah" muncul
NIGHT_SECONDS = 120       # lama sesi malam (semua peran bebas beraksi di dalamnya)
PROTECT_SECONDS = 25      # awal malam: Hansip WAJIB memilih dalam waktu ini; Cindaku/Pemburu belum bisa menyerang
STRIKE_FROM = PROTECT_SECONDS + 1.5    # (klien) detik malam saat serangan mulai boleh (host menerima mulai +1.0)
SYNC_EVERY = 1.0          # siaran ulang snapshot (detik)
RETRY_EVERY = 0.5         # kirim ulang aksi pemain bila belum dikonfirmasi host
HOST_TIMEOUT = 10.0       # host tak terdengar SAMA SEKALI selama ini -> pemain lain mengambil alih jadi host
PEER_ALIVE = 6.0          # ambil alih hanya bila aku masih mendengar pemain lain dalam waktu ini (koneksiku sehat)
MAYOR_VOTE_WEIGHT = 1     # suara Kepala Desa sama dengan pemain lain (kelebihannya: hak tolak hasil voting, sekali)
VETO_SECONDS = 15         # waktu Kades memutuskan setelah voting selesai

# MODE DEBUG (aktif lewat roles.DEBUG_MODE = True): waktu dipercepat, tanpa akhir game.
DEBUG_MODE = _roles.DEBUG_MODE
if DEBUG_MODE:
    DAY_SECONDS, VOTE_SECONDS, NIGHT_SECONDS = 5, 5, 120
# Panel developer (F7, hanya DEBUG_MODE): batas & langkah pengaturan durasi fase.
DEBUG_DUR_MIN, DEBUG_DUR_MAX = 5, 900
DEBUG_DUR_STEP = {"day": 15, "vote": 5, "night": 15}
DEBUG_ADD_STEP = 15       # tombol +/- waktu fase yang sedang berjalan (detik)

# Kemampuan per peran (1x per malam, boleh tidak dipakai):
#   "pick"   = pilih nama dari daftar        "strike" = kejar & serang pemain di dekat
ABILITIES = {"bodyguard": "pick", "seer": "pick", "hunter": "strike", "cindaku": "strike"}
STRIKE_RANGE = {"hunter": 80, "cindaku": 56}      # jarak serang (piksel dunia)


class GameFlow:
    def __init__(self, my_uid, host_uid, roles, names, send, clock=time.time, peers=None, rejoin=False):
        self.me = str(my_uid)
        self.host = str(host_uid)
        self.rejoin = bool(rejoin)              # masuk kembali di tengah game: jangan jadi host / mulai ulang
        self.is_host = self.me == self.host and not self.rejoin
        self.roles = {str(u): r for u, r in roles.items()}
        self.names = {str(u): n for u, n in (names or {}).items()}
        self.send = send
        self.clock = clock
        self.peers = peers or (lambda: ())      # uid pemain lain yang sedang online (untuk ambil alih host)
        self.seen = lambda uid: None            # detik sejak paket (posisi) terakhir dari uid; None = tidak tahu
        self.net_ok = lambda: True              # koneksi Realtime-ku sedang tersambung?
        self.effects = []
        self.quests = Q.QuestState()    # quest malam (dari snapshot); host yang membuat & memvalidasi
        self._qpend = None              # aksi quest yang menunggu konfirmasi host (dikirim ulang)
        self._qlast = 0.0
        self._qfx_seen = set()
        self._qpct = 0
        self._qsab = 0
        self._qeid = 0                  # nomor aksi quest (host mengabaikan kiriman ulang yang sudah diproses)
        self._qseen = {}

        # ---- keadaan yang dilihat semua pemain (hasil snapshot)
        self.phase = "wait"             # wait | day | vote | night | over
        self.cycle = 0
        self.dead = set()               # SEMUA yang sudah mati (termasuk yang belum diumumkan)
        self.pub_dead = set()           # yang kematiannya sudah diumumkan
        self.dawn = None
        self.uses = {}                  # uid -> hasil pemakaian kemampuan malam ini
        self.voted = set()              # uid yang sudah memberi suara pada voting ini
        self.vres = None                # hasil voting terakhir
        self.veto = None                # {"t","m","tl","need"} saat Kades diminta memutuskan hasil voting
        self.mayor_used = False
        self.skip = None                # usul percepat voting: {"by","yes":[uid],"no":[uid]} bila sedang berlangsung
        self.skip_used = 0              # siang (cycle) yang usulannya sudah dipakai
        self._skip_seen = 0
        self._vpend = None
        self._seen_veto = 0
        self._seen_team = 0
        self.stats = {}                 # uid -> {"items","ignite","side","sab","kill"} (dicatat host, untuk XP akhir game)
        self.gid = ""                   # id unik game ini (klaim XP satu kali per game)
        self.win = None                 # {"side": "warga"|"cindaku", "cycle": n} bila game selesai
        self.epoch = 0                  # naik tiap pergantian host
        self.quit = set()               # pemain yang menekan Exit: dianggap keluar permanen (tewas, tak bisa masuk lagi)
        self.cur_host = self.host
        self._deadline = None
        self.plen = None                # panjang fase sekarang (detik), untuk menghitung waktu malam yang sudah lewat
        self.paused = False             # DEBUG: jam sedang dijeda host
        self._pz_left = None
        self.dur = {"day": DAY_SECONDS, "vote": VOTE_SECONDS, "night": NIGHT_SECONDS}
        self._announced_dead = set()
        self._seen_dawn = 0
        self._seen_use = -1
        self._seen_vres = 0
        self._seen_over = False
        self._pending = None            # ("use", cycle, target) / ("vote", cycle, target) menunggu konfirmasi
        self._last_retry = 0.0
        self._last_rx = clock()         # kapan snapshot terakhir diterima
        self._hs = {}                   # data privat host dari snapshot (untuk pengambil alih)
        self._h = self._fresh_h()

    @staticmethod
    def _fresh_h():
        return {"phase": "wait", "cycle": 0, "deadline": None, "uses": {}, "protect": [],
                "night_dead": [], "votes": {}, "vres": None, "win": None, "dawn": None,
                "dirty": True, "last_sync": 0.0, "veto": None, "mayor_used": False, "skip": None, "skip_cycle": 0, "fire": 0, "stats": {}, "xpseen": {}, "gid": "", "rj": {},
                "plen": None, "pause": None, "dur": {"day": DAY_SECONDS, "vote": VOTE_SECONDS, "night": NIGHT_SECONDS}}

    # ------------------------------------------------------------------
    # info untuk UI
    # ------------------------------------------------------------------
    def name(self, uid):
        """Nama tampilan. Tidak pernah menampilkan id mentah (UUID): bila nama belum diketahui,
        dipakai 'Pemain' + 4 karakter terakhir id (nama asli menyusul dari posisi pemain)."""
        n = self.names.get(str(uid))
        return n if n else "Pemain-" + str(uid)[-4:]

    def alive(self, uid):
        return str(uid) not in self.dead

    @property
    def is_night(self):
        return self.phase == "night"

    @property
    def started(self):
        return self.phase != "wait"

    @property
    def over(self):
        return self.phase == "over"

    def label(self):
        """Teks sesi untuk jam: 'Hari ke-2', 'Voting hari ke-2', 'Malam ke-2'."""
        return {"day": "Hari ke-%d", "vote": "Voting hari ke-%d", "night": "Malam ke-%d"}.get(self.phase, "") % self.cycle \
            if self.phase in ("day", "vote", "night") else ""

    def time_left(self, now=None):
        if self.phase not in ("day", "vote", "night") or self._deadline is None:
            return None
        if self.paused and self._pz_left is not None:
            return self._pz_left
        return max(0.0, self._deadline - (self.clock() if now is None else now))

    def day_left(self, now=None):
        return self.time_left(now) if self.phase == "day" else None

    def vote_left(self, now=None):
        return self.time_left(now) if self.phase == "vote" else None

    def night_left(self, now=None):
        return self.time_left(now) if self.phase == "night" else None

    def sync_age(self, now=None):
        """Detik sejak snapshot terakhir diterima (untuk menampilkan 'menunggu host')."""
        if self.is_host or self.phase in ("wait", "over"):
            return 0.0
        return (self.clock() if now is None else now) - self._last_rx

    @property
    def my_role(self):
        return self.roles.get(self.me)

    @property
    def ability(self):
        """Jenis kemampuan malam peranku: "pick" / "strike" / None."""
        return ABILITIES.get(self.my_role)

    def night_elapsed(self, now=None):
        """Detik sejak malam dimulai (None bila bukan malam)."""
        left = self.night_left(now)
        return None if left is None else (self.plen or NIGHT_SECONDS) - left

    def protect_left(self, now=None):
        """Sisa detik jendela memilih Hansip di awal malam (0 bila sudah lewat / bukan malam)."""
        el = self.night_elapsed(now)
        return 0.0 if el is None else max(0.0, PROTECT_SECONDS - el)

    def strike_wait(self, now=None):
        """Sisa detik sampai Cindaku/Pemburu boleh menyerang (0 = sudah boleh)."""
        el = self.night_elapsed(now)
        return 0.0 if el is None else max(0.0, STRIKE_FROM - el)

    def team_used(self):
        """Cindaku: uid rekan Cindaku yang sudah menerkam malam ini (satu terkaman per malam untuk satu tim), atau None."""
        if self.my_role != "cindaku" or self.phase != "night":
            return None
        return next((u for u in self.uses if u != self.me and self.roles.get(u) == "cindaku"), None)

    def use_block(self):
        """Alasan kemampuan belum/tidak bisa dipakai karena waktu atau rekan ("" = boleh)."""
        if self.phase != "night":
            return ""
        role = self.my_role
        if role == "bodyguard" and self.protect_left() <= 0:
            return "Waktu memilih perlindungan sudah habis (hanya di awal malam)."
        if role in ("hunter", "cindaku"):
            w = self.strike_wait()
            if w > 0:
                return "Belum bisa %s. Tunggu %d detik lagi." % ("menembak" if role == "hunter" else "menerkam", int(w + 0.99))
            p = self.team_used()
            if p:
                return "%s sudah menerkam malam ini. Satu terkaman per malam untuk semua Cindaku." % self.name(p)
        return ""

    def can_use(self):
        return (self.phase == "night" and self.alive(self.me) and self.ability is not None
                and self.me not in self.uses and not self._pending and not self.use_block())

    def used(self):
        return self.me in self.uses or bool(self._pending) or bool(self.team_used())

    def dusk_left(self, now=None):
        """Sisa detik sebelum malam tiba bila fase sekarang langsung disusul malam (voting, atau siang Hari ke-1)."""
        if self.phase == "vote" or (self.phase == "day" and self.cycle == 1):
            return self.time_left(now)
        return None

    def can_vote(self):
        return self.phase == "vote" and self.alive(self.me) and self.me not in self.voted and not self._pending

    def can_propose_skip(self):
        left = self.time_left()
        return bool(self.phase == "day" and self.alive(self.me) and not self.skip and self.skip_used != self.cycle
                    and left is not None and left > SKIP_MIN_LEFT)

    def propose_skip(self):
        """Usulkan mempercepat voting (satu kali per siang). Pengusul otomatis setuju."""
        if not self.can_propose_skip():
            return False
        ev = {"e": "skipreq", "uid": self.me, "cycle": self.cycle, "target": ""}
        if self.is_host:
            self._host_on_action(ev, self.clock())
        else:
            self.send(ev)
        return True

    def can_answer_skip(self):
        return bool(self.phase == "day" and self.skip and self.alive(self.me)
                    and self.me not in self.skip["yes"] and self.me not in self.skip["no"])

    def answer_skip(self, yes):
        if not self.can_answer_skip():
            return False
        ev = {"e": "skipvote", "uid": self.me, "cycle": self.cycle, "yes": bool(yes), "target": ""}
        if self.is_host:
            self._host_on_action(ev, self.clock())
        else:
            self.send(ev)
        return True

    def can_veto(self):
        return bool(self.phase == "vote" and self.veto and self.veto["m"] == self.me and self.alive(self.me))

    def veto_choice(self, reject):
        """Kades: tolak (selamatkan) atau setujui hasil voting. Dikirim ulang sampai host menutup keputusan."""
        if not self.can_veto():
            return False
        ev = {"e": "veto", "uid": self.me, "cycle": self.cycle, "choice": "reject" if reject else "approve", "target": ""}
        self._vpend = [ev, 0, self.clock()]
        if self.is_host:
            self._host_on_action(ev, self.clock())
        else:
            self.send(ev)
        return True

    def has_voted(self):
        return self.me in self.voted or bool(self._pending)

    def vote_list(self):
        return [(u, self.name(u)) for u in sorted(self.roles, key=lambda x: self.name(x).lower())
                if u not in self.dead and u != self.me]

    # ------------------------------------------------------------------
    # quest malam
    # ------------------------------------------------------------------
    def _quest_uids(self):
        """Pemain hidup non-Cindaku (yang mendapat quest)."""
        return [u for u, r in self.roles.items() if r != "cindaku" and u not in self.dead and u not in self.quit]

    def has_quests(self):
        return self.phase == "night" and self.my_role != "cindaku" and self.quests.active and self.alive(self.me)

    def can_sabotage(self):
        return self.phase == "night" and self.my_role == "cindaku" and self.quests.active and self.alive(self.me)

    def quest_ui_on(self):
        """Malam + quest aktif + aku hidup (warga: tugas; Cindaku: bar api & sabotase)."""
        return self.phase == "night" and self.quests.active and self.alive(self.me)

    @property
    def fire_pct(self):
        """Persen api unggun sekarang (malam = hasil setoran, selain itu = sisa terbawa)."""
        return self.quests.percent()

    def quest_act(self, what, key, pt=None):
        """Kirim aksi quest (get / deliver / side / sabotage) ke host; diulang sampai tercermin di snapshot."""
        if what == "sabotage":
            if not self.can_sabotage():
                return False
        elif not self.has_quests():
            return False
        ev = {"e": "qact", "uid": self.me, "cycle": self.cycle, "what": what, "key": key, "pt": pt, "target": "",
              "sn": self.quests.sab_n}
        self._qeid += 1
        ev["eid"] = self._qeid
        self._qpend = [ev, 0]
        self._send_qpend(self.clock())
        return True

    def _send_qpend(self, now):
        ev, n = self._qpend
        self._qlast = now
        self._qpend[1] = n + 1
        if self.is_host:
            self._host_on_action(ev, now)
        else:
            self.send(ev)

    def pick_list(self):
        """Daftar (uid, nama) untuk kemampuan 'pick'. Yang kematiannya belum diumumkan masih muncul
        (supaya kematian malam hari tidak bocor)."""
        out = []
        for u in sorted(self.roles, key=lambda x: self.name(x).lower()):
            if u in self.pub_dead:
                continue
            if self.my_role == "seer" and u == self.me:
                continue
            out.append((u, self.name(u)))
        return out

    def strike_range(self):
        return STRIKE_RANGE.get(self.my_role, 0)

    def can_target(self, target_uid):
        return self._valid_target(self.my_role, self.me, str(target_uid))

    def alive_count(self):
        return sum(1 for u in self.roles if u not in self.dead)

    def leave(self):
        """Aku menekan Exit: umumkan ke semua pemain (host menganggapku keluar permanen)."""
        self.quit.add(self.me)
        self.send({"e": "quit", "uid": self.me})

    def pop_effects(self):
        out, self.effects = self.effects, []
        return out

    # ------------------------------------------------------------------
    # aksi pemain
    # ------------------------------------------------------------------
    def begin(self):
        """Host: mulai hari pertama (dipanggil setelah prolog selesai)."""
        if not self.is_host:
            return
        h = self._h
        if h["phase"] == "wait":
            h["gid"] = "%s-%d" % (self.host, int(time.time()))
            h["phase"], h["cycle"] = "day", 1
            self._h_timer(self.clock(), h["dur"]["day"])
            h["dirty"] = True

    # ------------------------------------------------------------------
    # DEBUG (hanya bila roles.DEBUG_MODE = True, hanya host)
    # ------------------------------------------------------------------
    def debug_skip(self):
        """Lompat ke fase berikutnya sekarang juga. Return pesan untuk pemain, atau None bila tidak berlaku."""
        return self.debug_cmd("next")

    def debug_restart_night(self):
        """Mulai ulang malam yang sedang berjalan (quest dibagi ulang, kemampuan malam bisa dipakai lagi)."""
        return self.debug_cmd("renight")

    def debug_cmd(self, cmd, arg=None):
        """Perintah panel developer. Host menjalankannya langsung; pemain lain mengirimnya ke host
        (supaya saat tes 2 laptop, siapa pun bisa mengatur waktu). Return pesan untuk pemain."""
        if not DEBUG_MODE:
            return None
        if self.phase in ("wait", "over") and cmd != "dur":
            return "Debug: game belum berjalan."
        if not self.is_host:
            self.send({"e": "dbg", "uid": self.me, "cmd": cmd, "arg": arg})
            return "Debug: perintah dikirim ke host."
        return self._h_debug(cmd, arg, self.clock())

    def _h_debug(self, cmd, arg, now):
        h = self._h
        ph = h["phase"]
        running = ph in ("day", "vote", "night")
        msg = None
        if cmd == "dur":
            phase, delta = arg[0], int(arg[1])
            if phase in h["dur"]:
                h["dur"][phase] = max(DEBUG_DUR_MIN, min(DEBUG_DUR_MAX, h["dur"][phase] + delta))
                msg = "Debug: durasi %s = %d detik (berlaku fase berikutnya)." % (
                    {"day": "siang", "vote": "voting", "night": "malam"}[phase], h["dur"][phase])
        elif not running:
            return "Debug: game belum berjalan."
        elif cmd == "next":
            h["pause"] = None
            h["deadline"] = now - 1
            msg = "Debug: lompat ke fase berikutnya."
        elif cmd == "renight":
            if ph != "night":
                return "Debug: hanya bisa saat malam."
            self._h_goto("night", now)
            msg = "Debug: malam diulang."
        elif cmd == "goto" and arg in ("day", "vote", "night"):
            self._h_goto(arg, now)
            msg = "Debug: pindah ke %s." % {"day": "pagi/siang", "vote": "voting", "night": "malam"}[arg]
        elif cmd == "add":
            sec = int(arg)
            left = max(0.0, h["deadline"] - now)
            new_left = max(1.0, left + sec)
            h["deadline"] = now + new_left
            h["plen"] = (h["plen"] or new_left) + (new_left - left)   # waktu yang sudah lewat tidak berubah
            if h["pause"] is not None:
                h["pause"] = new_left
            msg = "Debug: waktu %s%d detik (sisa %d detik)." % ("+" if sec >= 0 else "", sec, int(new_left))
        elif cmd == "pause":
            if h["pause"] is None:
                h["pause"] = max(1.0, h["deadline"] - now)
                msg = "Debug: jam DIJEDA."
            else:
                h["deadline"], h["pause"] = now + h["pause"], None
                msg = "Debug: jam berjalan lagi."
        elif cmd == "strike":
            if ph != "night":
                return "Debug: hanya bisa saat malam."
            left = max(1.0, h["deadline"] - now)
            el = (h["plen"] or NIGHT_SECONDS) - left
            if el < STRIKE_FROM:
                h["plen"] = left + STRIKE_FROM          # anggap jendela Hansip sudah lewat
            msg = "Debug: jendela Hansip dilewati, serangan dibuka."
        if msg:
            h["dirty"] = True
        return msg

    def _h_goto(self, target, now):
        """DEBUG: pindah langsung ke fase `target`. Dari malam selalu lewat subuh (korban diumumkan, hari berganti)."""
        h = self._h
        ph = h["phase"]
        h["skip"], h["veto"] = None, None
        if target == "night":
            if ph == "night":
                h["uses"], h["protect"], h["night_dead"] = {}, [], []
                self._h_timer(now, h["dur"]["night"])
                self.quests.new_night(h["cycle"], self._quest_uids(), "%s:r%d" % (self.host, int(self.clock())),
                                      h["fire"])
            else:
                self._h_start_night(now)
        else:
            if ph == "night":
                self._h_dawn(now)                   # subuh -> siang hari berikutnya
            if target == "day":
                if ph != "night":
                    h["phase"] = "day"
                    self._h_timer(now, h["dur"]["day"])
            else:
                h["phase"], h["votes"] = "vote", {}
                self._h_timer(now, h["dur"]["vote"])
        h["dirty"] = True

    def _h_timer(self, now, secs):
        """Pasang jam fase baru (panjangnya dicatat untuk menghitung waktu yang sudah lewat)."""
        h = self._h
        h["deadline"], h["plen"] = now + secs, float(secs)
        if h["pause"] is not None:
            h["pause"] = float(secs)

    def use(self, target_uid):
        """Pakai kemampuan malam pada `target_uid`. Return (berhasil_dikirim, pesan)."""
        if not self.can_use():
            if not self.alive(self.me):
                return False, "Hantu tidak bisa memakai kemampuan."
            block = self.use_block()
            if block and self.me not in self.uses and not self._pending:
                return False, block
            return False, "Kemampuanmu sudah dipakai malam ini." if self.used() else "Belum bisa dipakai."
        ok, why = self.can_target(target_uid)
        if not ok:
            return False, why
        self._pending = ("use", self.cycle, str(target_uid))
        self._send_pending()
        return True, ""

    def vote(self, target_uid):
        """Beri suara pada `target_uid` ("" = lewati). Return (berhasil_dikirim, pesan)."""
        if not self.can_vote():
            return False, "Kamu sudah memberi suara." if self.has_voted() else "Belum waktunya voting."
        t = str(target_uid)
        if t and (t not in self.roles or t in self.dead or t == self.me):
            return False, "Pilihan tidak valid."
        self._pending = ("vote", self.cycle, t)
        self._send_pending()
        return True, ""

    # ------------------------------------------------------------------
    # dipanggil tiap frame
    # ------------------------------------------------------------------
    def update(self, now=None):
        now = self.clock() if now is None else now
        if self.is_host:
            self._host_update(now)
        elif self.phase not in ("wait", "over") and now - self._last_rx > HOST_TIMEOUT:
            self._maybe_take_over(now)
        if self._qpend and now - self._qlast >= RETRY_EVERY:
            ev, n = self._qpend
            if self.phase != "night" or self.cycle != ev["cycle"] or self.quests.reflects(self.me, ev) or n >= (3 if ev["what"] == "sabotage" else 8):
                self._qpend = None
            else:
                self._send_qpend(now)
        if self._vpend:
            ev, n, last = self._vpend
            if not self.veto or self.phase != "vote" or n >= 8:
                self._vpend = None
            elif now - last >= RETRY_EVERY:
                self._vpend = [ev, n + 1, now]
                self.send(ev)
        if self._pending and now - self._last_retry >= RETRY_EVERY:
            self._last_retry = now
            kind, cyc, _ = self._pending
            still = ((kind == "use" and self.phase == "night" and self.me not in self.uses) or
                     (kind == "vote" and self.phase == "vote" and self.me not in self.voted))
            if still and self.cycle == cyc:
                self._send_pending()
            else:
                self._pending = None

    def handle_event(self, ev, now=None):
        """Pesan dari jaringan."""
        now = self.clock() if now is None else now
        kind = ev.get("e")
        if kind == "sync":
            self._on_sync(ev, now)
        elif kind == "quit":
            uid = str(ev.get("uid"))
            if uid in self.roles:
                self.quit.add(uid)              # host mencatat kematiannya di update berikutnya
        elif self.is_host and kind in ("use", "vote", "qact", "veto", "skipreq", "skipvote"):
            self._host_on_action(ev, now)
        elif self.is_host and kind == "dbg" and DEBUG_MODE and str(ev.get("uid")) in self.roles:
            self._h_debug(ev.get("cmd"), ev.get("arg"), now)

    def _send_pending(self):
        kind, cyc, target = self._pending
        ev = {"e": kind, "uid": self.me, "cycle": cyc, "target": target}
        if self.is_host:
            self._host_on_action(ev, self.clock())
        else:
            self.send(ev)

    # ------------------------------------------------------------------
    # aturan pemilihan target
    # ------------------------------------------------------------------
    def _valid_target(self, role, actor, target):
        if target not in self.roles:
            return False, "Pemain itu tidak ada."
        if role in ("hunter", "cindaku") and target in self.dead:
            return False, "Dia sudah tewas."
        if role in ("seer", "hunter", "cindaku") and target == actor:
            return False, "Tidak bisa memilih diri sendiri."
        if role == "cindaku" and self.roles.get(target) == "cindaku":
            return False, "Sesama Cindaku tidak boleh saling membunuh."
        return True, ""

    # ------------------------------------------------------------------
    # pemenang
    # ------------------------------------------------------------------
    def _check_win(self, after_vote=False):
        if DEBUG_MODE:
            return None                         # debug: game tidak pernah berakhir
        alive = [u for u in self.roles if u not in self.dead]
        c = sum(1 for u in alive if self.roles[u] == "cindaku")
        if c == 0:
            return "warga"
        if c >= len(alive) - c:                 # Cindaku sama banyak / lebih banyak dari warga
            return "cindaku"
        return None

    # ------------------------------------------------------------------
    # HOST: jam & aturan
    # ------------------------------------------------------------------
    def _host_apply_quits(self):
        """Pemain yang keluar (Exit) dianggap tewas supaya game tetap berjalan tanpa dia."""
        h = self._h
        if h["phase"] not in ("day", "vote", "night"):
            return
        gone = [u for u in self.quit if u in self.roles and u not in self.dead]
        if not gone:
            return
        for u in gone:
            self.dead.add(u)
        self.pub_dead |= set(gone)          # hanya yang keluar yang diumumkan (kematian malam tetap disimpan sampai subuh)
        win = self._check_win()
        if win:
            if h["phase"] == "night" and h["night_dead"]:
                # game berakhir di tengah malam: umumkan dulu korban malam ini (seperti subuh) sebelum layar akhir
                h["dawn"] = {"cycle": h["cycle"], "dead": list(h["night_dead"])}
                self.pub_dead = set(self.dead)
            self._h_over(win)
        h["dirty"] = True

    def _host_update(self, now):
        h = self._h
        if h["pause"] is not None and h["deadline"] is not None:
            h["deadline"] = now + h["pause"]          # DEBUG: jam dijeda -> sisa waktu tetap
        self._host_apply_quits()
        ph = h["phase"]
        if ph == "day" and h["skip"]:
            self._h_skip_check(now)
        if h["phase"] == "day" and now >= h["deadline"]:
            h["skip"] = None
            self._h_end_day(now)
        elif ph == "vote" and h["veto"]:
            v = h["veto"]
            if now >= h["deadline"] or v["m"] in self.dead or v["m"] in self.quit:
                self._h_veto(now, False)               # waktu habis / Kades keluar: hasil voting berlaku
        elif ph == "vote":
            alive = [u for u in self.roles if u not in self.dead]
            if now >= h["deadline"] or all(u in h["votes"] for u in alive):
                self._h_tally(now)
        elif ph == "night" and now >= h["deadline"]:
            self._h_dawn(now)
        elif ph == "night" and self.quests.host_sync_alive(self._quest_uids()):
            h["dirty"] = True
        if h["dirty"] or now - h["last_sync"] >= SYNC_EVERY:
            h["dirty"], h["last_sync"] = False, now
            snap = self._snapshot(now)
            self.send(snap)
            self._on_sync(snap, now, own=True)

    def _h_tally(self, now):
        h = self._h
        tally = {}
        for voter, target in h["votes"].items():
            if target and voter not in self.dead and target not in self.dead:
                w = MAYOR_VOTE_WEIGHT if self.roles.get(voter) == "mayor" else 1
                tally[target] = tally.get(target, 0) + w
        # Tersingkir hanya bila suaranya LEBIH dari 50% dari seluruh suara pemain hidup (suara Kades dihitung
        # sesuai bobotnya); tepat 50%, seri, atau kurang = tidak ada yang tersingkir.
        total = sum(MAYOR_VOTE_WEIGHT if self.roles.get(u) == "mayor" else 1 for u in self.roles if u not in self.dead)
        out, why = None, "none"
        if tally:
            top = max(tally.values())
            winners = [t for t, n in tally.items() if n == top]
            if len(winners) > 1:
                why = "tie"
            elif top * 2 > total:
                out = winners[0]
            else:
                why = "minor"
        mayor = next((u for u in self.roles if self.roles[u] == "mayor" and u not in self.dead
                      and u not in self.quit), None)
        if out and mayor and out != mayor and not h["mayor_used"]:
            # Kades boleh menolak hasil voting (sekali per game, tidak bisa menyelamatkan dirinya sendiri)
            h["veto"] = {"t": out, "m": mayor, "tl": tally, "need": total // 2 + 1}
            h["deadline"] = now + VETO_SECONDS
            if h["pause"] is not None:
                h["pause"] = float(VETO_SECONDS)
            h["dirty"] = True
            return
        self._h_finish_vote(now, out, why, tally, total // 2 + 1)

    def _h_skip_check(self, now):
        """Hitung jawaban usul percepat voting: setuju bila > 50% pemain hidup; gagal bila tak mungkin lagi / waktu habis."""
        h = self._h
        sk = h["skip"]
        alive = [u for u in self.roles if u not in self.dead and u not in self.quit]
        sk["yes"] = [u for u in sk["yes"] if u in alive]
        sk["no"] = [u for u in sk["no"] if u in alive]
        n = len(alive)
        if len(sk["yes"]) * 2 > n:
            h["skip"] = None
            self._h_end_day(now)
        elif now >= sk["dl"] or (n - len(sk["no"])) * 2 <= n:
            h["skip"] = None
        else:
            return
        h["dirty"] = True

    def _h_veto(self, now, reject):
        """Kades memutuskan (reject=True: tolak & selamatkan; False: setujui) atau waktu habis (setujui)."""
        h = self._h
        v, h["veto"] = h["veto"], None
        if reject:
            h["mayor_used"] = True
            self._h_finish_vote(now, None, "veto", v["tl"], v["need"], vt=v["t"])
        else:
            self._h_finish_vote(now, v["t"], "ok", v["tl"], v["need"])

    def _h_finish_vote(self, now, out, why, tally, need, vt=None):
        h = self._h
        h["vres"] = {"cycle": h["cycle"], "target": out, "tally": tally, "why": why, "need": need, "vt": vt}
        if out:
            self.dead.add(out)
            self.pub_dead = set(self.dead)
        win = self._check_win(after_vote=True)
        if win:
            self._h_over(win)
        else:
            self._h_start_night(now)
        h["dirty"] = True

    def _h_end_day(self, now):
        """Siang selesai: Hari ke-1 langsung ke malam (belum ada informasi untuk voting), hari lain ke voting."""
        h = self._h
        if h["cycle"] == 1:
            self._h_start_night(now)
        else:
            h["phase"], h["votes"] = "vote", {}
            self._h_timer(now, h["dur"]["vote"])
        h["dirty"] = True

    def _h_start_night(self, now):
        h = self._h
        h["phase"], h["uses"], h["protect"], h["night_dead"] = "night", {}, [], []
        self._h_timer(now, h["dur"]["night"])
        self.quests.new_night(h["cycle"], self._quest_uids(), self.host, h["fire"])

    def _h_dawn(self, now):
        h = self._h
        h["dawn"] = {"cycle": h["cycle"], "dead": list(h["night_dead"])}
        self.pub_dead = set(self.dead)             # semua kematian resmi diumumkan di subuh
        h["uses"], h["protect"] = {}, []
        h["fire"] = max(0, self.quests.percent() - Q.FIRE_DECAY)      # api terbawa ke malam berikutnya, meredup
        self.quests.end_night()
        win = self._check_win()
        if win:
            self._h_over(win)
        else:
            h["phase"] = "day"
            h["cycle"] += 1
            self._h_timer(now, h["dur"]["day"])
        h["dirty"] = True

    def _h_over(self, side):
        h = self._h
        h["phase"], h["deadline"], h["pause"] = "over", None, None
        h["win"] = {"side": side, "cycle": h["cycle"]}

    def _host_on_action(self, ev, now):
        h = self._h
        if ev.get("cycle") != h["cycle"]:
            return
        uid, target = str(ev.get("uid")), str(ev.get("target"))
        role = self.roles.get(uid)
        if uid not in self.roles or uid in self.dead:
            return
        if ev["e"] == "qact":
            eid = ev.get("eid")
            if eid is not None:
                seen = self._qseen.setdefault((uid, h["cycle"]), set())
                if eid in seen:
                    return                                           # kiriman ulang aksi yang sudah diproses
                seen.add(eid)
            ok_role = (role == "cindaku") == (ev.get("what") == "sabotage")
            if h["phase"] == "night" and ok_role:
                sd = self.quests.side.get(uid)
                was_side = bool(sd and sd["done"])
                if self.quests.host_action(uid, ev, now):
                    self._count_quest(uid, ev, was_side)
                    h["dirty"] = True
            return
        if ev["e"] == "skipreq":
            if (h["phase"] == "day" and not h["skip"] and h["skip_cycle"] != h["cycle"]
                    and h["deadline"] - now > SKIP_MIN_LEFT):
                h["skip_cycle"] = h["cycle"]                         # satu usul per siang (tidak bisa diulang)
                h["skip"] = {"by": uid, "yes": [uid], "no": [], "dl": now + SKIP_ASK_SECONDS}
                self._h_skip_check(now)
                h["dirty"] = True
            return
        if ev["e"] == "skipvote":
            sk = h["skip"]
            if h["phase"] == "day" and sk and uid not in sk["yes"] and uid not in sk["no"]:
                sk["yes" if ev.get("yes") else "no"].append(uid)
                self._h_skip_check(now)
                h["dirty"] = True
            return
        if ev["e"] == "veto":
            v = h["veto"]
            if h["phase"] == "vote" and v and v["m"] == uid and ev.get("choice") in ("reject", "approve"):
                self._h_veto(now, ev["choice"] == "reject")
            return
        if ev["e"] == "vote":
            if h["phase"] != "vote" or uid in h["votes"]:
                return
            if target and (target not in self.roles or target in self.dead or target == uid):
                self._h_reject(uid, ev, "Pemain itu sudah tidak ada. Pilih lagi.")
                return
            h["votes"][uid] = target
            h["rj"].pop(uid, None)
            h["dirty"] = True
            return
        # kemampuan malam
        if h["phase"] != "night" or role not in ABILITIES or uid in h["uses"]:
            return
        ok, why = self._valid_target(role, uid, target)
        elapsed = (h["plen"] or NIGHT_SECONDS) - (h["deadline"] - now)
        if ok and role == "bodyguard" and elapsed >= PROTECT_SECONDS + 1.0:
            ok, why = False, "Terlambat! Perlindungan hanya bisa dipilih di awal malam."
        elif ok and role in ("hunter", "cindaku") and elapsed < PROTECT_SECONDS + 1.0:
            ok, why = False, "Belum bisa menyerang di awal malam. Coba lagi sebentar."
        elif ok and role == "cindaku":
            mate = next((u for u in h["uses"] if self.roles.get(u) == "cindaku"), None)
            if mate:
                ok, why = False, "%s sudah menerkam malam ini. Satu terkaman per malam untuk semua Cindaku." % self.name(mate)
        if not ok:
            self._h_reject(uid, ev, why)
            return
        h["rj"].pop(uid, None)
        res = {"role": role, "target": target, "ok": True}
        if role == "bodyguard":
            if target not in h["protect"]:
                h["protect"].append(target)       # perlindungan tidak bertumpuk: cukup terdaftar satu kali
        elif role == "seer":
            res["trole"] = self.roles.get(target)
        else:       # hunter / cindaku: serangan langsung
            if target in h["protect"] or self.quests.has_fx(target, "shield"):     # Hansip ATAU perisai quest (tidak bertumpuk)
                res["ok"] = False
            else:
                self.dead.add(target)
                h["night_dead"].append(target)
                if role == "cindaku":
                    self._stat(uid, "kill")
        h["uses"][uid] = res
        h["dirty"] = True

    def _h_reject(self, uid, ev, why):
        """Aksi ditolak host: kabari pengirim lewat snapshot supaya tombolnya tidak macet menunggu."""
        h = self._h
        rj = [ev["e"], h["cycle"], str(ev.get("target")), why]
        if h["rj"].get(uid) != rj:
            h["rj"][uid] = rj
            h["dirty"] = True

    def _stat(self, uid, key, n=1):
        st = self._h["stats"].setdefault(str(uid), {})
        st[key] = st.get(key, 0) + n

    def _count_quest(self, uid, ev, was_side):
        """Catat statistik XP setelah aksi quest berhasil (bahan yang sama tidak dihitung dua kali walau disabotase)."""
        what, h = ev.get("what"), self._h
        if what == "deliver":
            i = int(ev.get("key"))
            seen = h["xpseen"].setdefault(str(uid), set())
            tag = (h["cycle"], i)
            if tag not in seen:
                seen.add(tag)
                self._stat(uid, "ignite" if self.quests.items[i]["k"] == "flint" else "items")
        elif what == "side":
            sd = self.quests.side.get(str(uid))
            if sd and sd["done"] and not was_side:
                self._stat(uid, "side")
        elif what == "sabotage":
            self._stat(uid, "sab")

    def _snapshot(self, now):
        h = self._h
        snap = {"e": "sync", "from": self.me, "epoch": self.epoch, "phase": h["phase"], "cycle": h["cycle"],
                "dead": sorted(self.dead), "pub": sorted(self.pub_dead), "quit": sorted(self.quit), "dawn": h["dawn"],
                "uses": h["uses"], "voted": sorted(h["votes"]), "vres": h["vres"], "win": h["win"],
                "q": self.quests.to_snap(now), "fire": h["fire"], "st": h["stats"], "gid": h["gid"], "qc": self.quests.to_carry(),
                "veto": ({"t": h["veto"]["t"], "m": h["veto"]["m"], "tl": h["veto"]["tl"], "need": h["veto"]["need"]}
                         if h["veto"] else None), "mu": h["mayor_used"],
                "sk": ({"by": h["skip"]["by"], "yes": list(h["skip"]["yes"]), "no": list(h["skip"]["no"]),
                        "left": max(0.0, h["skip"]["dl"] - now)} if h["skip"] else None), "skc": h["skip_cycle"], "rj": h["rj"],
                "plen": h["plen"], "pz": h["pause"] is not None, "dur": h["dur"],
                "hs": {"protect": h["protect"], "night_dead": h["night_dead"], "votes": h["votes"]}}
        if h["deadline"] is not None:
            snap["left"] = max(0.0, h["deadline"] - now)
        return snap

    # ------------------------------------------------------------------
    # PERGANTIAN HOST
    # ------------------------------------------------------------------
    def _maybe_take_over(self, now):
        """Snapshot berhenti datang: pemain online dengan uid terkecil (selain host yang macet) jadi host.

        Hanya bila host BENAR-BENAR diam, bukan koneksiku yang tersendat. Tanpa pemeriksaan ini, satu pemain
        yang sinyalnya putus beberapa detik mengira host macet lalu merebut peran host, padahal host baik-baik saja."""
        if not self.net_ok():
            return                                   # channel-ku sendiri sedang menyambung ulang
        ha = self.seen(self.cur_host)
        if ha is not None and ha < HOST_TIMEOUT:
            return                                   # posisi host masih datang: host hidup, hanya snapshot yang hilang
        others = [u for u in self.roles if u not in (self.me, self.cur_host) and u not in self.quit]
        if others:
            ages = [self.seen(u) for u in others]
            if all(a is not None for a in ages) and not any(a < PEER_ALIVE for a in ages):
                return                               # tak mendengar siapa pun: masalahnya di koneksiku
        cands = {self.me} | {str(u) for u in self.peers() if str(u) in self.roles}
        cands.discard(self.cur_host)
        if not cands or min(cands) != self.me:
            return
        self.is_host = True
        self.epoch += 1
        self.cur_host = self.me
        hs = self._hs or {}
        self._h = self._fresh_h()
        self._h.update(phase=self.phase, cycle=self.cycle, deadline=self._deadline, uses=dict(self.uses),
                       protect=list(hs.get("protect") or []) if not isinstance(hs.get("protect"), str) else [hs["protect"]], night_dead=list(hs.get("night_dead", [])),
                       votes=dict(hs.get("votes", {})), vres=self.vres, win=self.win, dawn=self.dawn, dirty=True,
                       veto=(dict(self.veto) if self.veto else None), mayor_used=self.mayor_used,
                       skip_cycle=self.skip_used, fire=int(self.quests.fire_carry), stats={u: dict(v) for u, v in self.stats.items()}, gid=self.gid,
                       plen=self.plen, dur=dict(self.dur),
                       pause=(self.time_left(now) if self.paused else None))
        self._last_rx = now
        self.effects.append(("host_changed", self.me))

    def _on_sync(self, snap, now, own=False):
        ep, src = int(snap.get("epoch", 0)), str(snap.get("from", self.host))
        if not own:
            if ep < self.epoch:
                return                                   # snapshot dari host lama yang sudah digantikan
            if self.is_host:
                if ep == self.epoch and src >= self.me:
                    return                               # seri: uid lebih kecil menang (aku tetap host)
                self.is_host = False                     # ada host yang lebih baru -> mengalah
                self.effects.append(("host_changed", src))
            self.epoch, self.cur_host = ep, src
        self._last_rx = now
        self._apply_sync(snap, now)

    # ------------------------------------------------------------------
    # SEMUA PEMAIN: menerapkan snapshot -> keadaan + efek UI
    # ------------------------------------------------------------------
    def _apply_sync(self, snap, now):
        old_phase, old_cycle = self.phase, self.cycle
        self.phase = snap.get("phase", "wait")
        self.cycle = snap.get("cycle", 0)
        self.dawn = snap.get("dawn")
        self.pub_dead = set(snap.get("pub", []))
        self.uses = dict(snap.get("uses") or {})
        self.voted = set(snap.get("voted") or [])
        self.vres = snap.get("vres")
        self.veto = snap.get("veto")
        self.mayor_used = bool(snap.get("mu"))
        was_skip, self.skip = self.skip, snap.get("sk")
        if was_skip and not self.skip and old_phase == "day":
            self.effects.append(("skip_result", snap.get("phase") in ("vote", "night")))
        self.skip_used = int(snap.get("skc", 0))
        self.win = snap.get("win")
        self._hs = snap.get("hs") or {}
        self.quit |= {str(u) for u in (snap.get("quit") or [])}
        self.stats = snap.get("st") or {}
        self.gid = snap.get("gid") or self.gid
        self.quests.fire_carry = int(snap.get("fire", 0))
        self.quests.from_carry(snap.get("qc"))
        self.quests.from_snap(snap.get("q"), now)
        if self.phase == "night" and self.quests.active:
            if self.quests.sab_n > self._qsab:
                self.effects.append(("sabotage", self.quests.sab_n))
            self._qsab = self.quests.sab_n
            fx = set(self.quests.fx.get(self.me, ()))
            for name in sorted(fx - self._qfx_seen):
                self.effects.append(("quest_fx", name))
            self._qfx_seen = fx
            pct = self.quests.percent()
            if pct != self._qpct:
                self.effects.append(("fire", pct))
            self._qpct = pct
        else:
            self._qfx_seen, self._qpct, self._qsab = set(), 0, 0

        # hasil voting DULU (sebelum efek kematian & malam), supaya dialognya tampil lebih dulu dari pengantar malam
        if self.veto and self.phase == "vote" and self._seen_veto < self.cycle:
            self._seen_veto = self.cycle
            self.effects.append(("veto_ask" if self.veto["m"] == self.me else "veto_wait", self.veto["t"]))
        if self.vres and self.vres.get("cycle", 0) > self._seen_vres:
            self._seen_vres = self.vres["cycle"]
            self.effects.append(("vote_result", self.vres))

        new_dead = set(snap.get("dead", []))
        newly = new_dead - self._announced_dead
        self._announced_dead |= new_dead
        self.dead = new_dead
        if newly:
            self.effects.append(("dead", sorted(newly)))

        left = snap.get("left")
        self._deadline = None if left is None else now + left
        self.plen = snap.get("plen")
        self.paused = bool(snap.get("pz"))
        self._pz_left = left if self.paused else None
        if snap.get("dur"):
            self.dur = dict(snap["dur"])

        changed = old_phase != self.phase or old_cycle != self.cycle
        if self.phase in ("day", "vote", "night") and changed:
            self.effects.append((self.phase, self.cycle))
        if self.phase == "day" and self.dawn and self.dawn.get("cycle", 0) > self._seen_dawn:
            self._seen_dawn = self.dawn["cycle"]
            self.effects.append(("dawn", self.dawn))
        if self.skip and self.phase == "day" and self._skip_seen < self.cycle:
            self._skip_seen = self.cycle
            self.effects.append(("skip_ask", self.skip["by"]))
        if self.phase == "over" and self.win and not self._seen_over:
            self._seen_over = True
            if self.dawn and self.dawn.get("cycle", 0) > self._seen_dawn:
                self._seen_dawn = self.dawn["cycle"]
                self.effects.append(("dawn", self.dawn))
            self.effects.append(("over", self.win))

        # hasil kemampuan malamku (sekali per malam)
        mine = self.uses.get(self.me)
        if mine and self.phase == "night" and self._seen_use < self.cycle:
            self._seen_use = self.cycle
            self._pending = None
            self.effects.append(("use_result", dict(mine)))
        if self.me in self.voted and self._pending and self._pending[0] == "vote":
            self._pending = None
        # aksiku ditolak host -> lepas tunggu & beri tahu alasannya
        rj = (snap.get("rj") or {}).get(self.me)
        if rj and self._pending and list(self._pending) == list(rj[:3]):
            self._pending = None
            self.effects.append(("rejected", rj[3]))
        # Cindaku: rekan sudah menerkam -> jatahku malam ini habis
        mate = self.team_used()
        if mate and self.me not in self.uses and self._seen_team < self.cycle:
            self._seen_team = self.cycle
            self.effects.append(("team_used", mate))
"""
Lobby multiplayer: daftar room + ruang tunggu (siapa saja yang sudah masuk,
status ready, tombol start dari host).

Di web, semuanya berjalan lewat Supabase Realtime *Presence* di browser
(lihat static/js/game_bridge.js). Presence otomatis hilang kalau pemain
menutup tab, jadi tidak ada room "hantu" dan TIDAK butuh tabel database baru.

Di desktop (python main.py) dipakai LocalLobby: lobby sederhana di memori
satu proses, hanya untuk pengembangan/tes UI.

Bentuk data:
    room   = {"code","name","host","host_id","max","count","ts"}
    member = {"id","username","ready","host","ts"}
    event  = {"type": "joined" | "error" | "closed" | "start", ...}
"""
import json
import random
import time

from . import web_bridge

IS_WEB = web_bridge.IS_WEB

CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # tanpa I, O, 0, 1 (mudah salah baca)
CODE_LEN = 5


def make_code(existing=()):
    existing = set(existing)
    while True:
        code = "".join(random.choice(CODE_CHARS) for _ in range(CODE_LEN))
        if code not in existing:
            return code


class _Base:
    def __init__(self, username, user_id):
        self.username = username
        self.user_id = user_id
        self.is_host = False

    def finish(self):
        """Dipanggil saat game dimulai: bersihkan lobby."""
        if not self.is_host:
            self.leave()
        # daftar room tetap dipantau (tidak di-unwatch) agar iklan "Sedang bermain" tetap hidup


# ======================================================================
# Web (Supabase Presence lewat JS)
# ======================================================================
class WebLobby(_Base):
    def __init__(self, username, user_id):
        super().__init__(username, user_id)
        self._rooms = []
        self._members = []
        self._t_rooms = 0.0
        self._t_members = 0.0

    def watch(self):
        web_bridge.js_call("cabhikLobbyWatch", self.username, self.user_id)

    def unwatch(self):
        web_bridge.js_call("cabhikLobbyUnwatch")

    def advertise_game(self, ad):
        """Game dimulai: tetap tampilkan room di daftar sebagai 'Sedang bermain' (untuk masuk kembali)."""
        web_bridge.js_call("cabhikGameAdvertise", json.dumps(ad), self.username, self.user_id)

    def refresh(self):
        """Sambungkan ulang daftar room (kalau room teman tidak muncul)."""
        web_bridge.js_call("cabhikLobbyRefresh")
        self._rooms = []

    def get_rooms(self):
        now = time.time()
        if now - self._t_rooms > 0.3:
            self._t_rooms = now
            raw = web_bridge.js_get("CABHIK_ROOMS_JSON")
            if raw:
                try:
                    self._rooms = json.loads(raw)
                except ValueError:
                    pass
        return self._rooms

    def get_members(self):
        now = time.time()
        if now - self._t_members > 0.15:
            self._t_members = now
            raw = web_bridge.js_get("CABHIK_MEMBERS_JSON")
            if raw:
                try:
                    self._members = json.loads(raw)
                except ValueError:
                    pass
        return self._members

    def create_room(self, room):
        self.is_host = True
        self._members = []
        web_bridge.js_call("cabhikCreateRoom", json.dumps(room), self.username, self.user_id)

    def join_room(self, room):
        self.is_host = False
        self._members = []
        web_bridge.js_call("cabhikJoinRoomLobby", json.dumps(room), self.username, self.user_id)

    def set_ready(self, ready):
        web_bridge.js_call("cabhikSetReady", 1 if ready else 0)

    def set_config(self, cfg):
        """Host: umumkan konfigurasi role ke semua anggota (lewat presence)."""
        web_bridge.js_call("cabhikSetConfig", json.dumps(cfg))

    def start_game(self, roles, names=None):
        web_bridge.js_call("cabhikStartGame", json.dumps(roles), json.dumps(names or {}))

    def leave(self):
        web_bridge.js_call("cabhikLeaveLobby")
        self.is_host = False
        self._members = []

    def poll_events(self):
        return web_bridge.poll_queue("cabhikLobbyEvents")


# ======================================================================
# Desktop / dev: lobby di memori (satu proses)
# ======================================================================
class _Hub:
    rooms = {}      # code -> {"room": dict, "members": {uid: dict}, "started": bool}
    inboxes = {}    # uid -> [event, ...]
    tick = 0

    @classmethod
    def next_ts(cls):
        cls.tick += 1
        return cls.tick

    @classmethod
    def reset(cls):
        cls.rooms.clear()
        cls.inboxes.clear()
        cls.tick = 0


class LocalLobby(_Base):
    def __init__(self, username, user_id):
        super().__init__(username, user_id)
        self.code = None
        _Hub.inboxes.setdefault(user_id, [])

    def _push(self, uid, event):
        _Hub.inboxes.setdefault(uid, []).append(event)

    def _add_member(self, code, host):
        _Hub.rooms[code]["members"][self.user_id] = {
            "id": self.user_id, "username": self.username,
            "ready": False, "host": host, "ts": _Hub.next_ts()}
        self.code = code
        self.is_host = host

    def watch(self):
        pass

    def unwatch(self):
        pass

    def refresh(self):
        pass

    def advertise_game(self, ad):
        pass

    def get_rooms(self):
        out = []
        for entry in _Hub.rooms.values():
            if entry["started"]:
                continue
            room = dict(entry["room"])
            room["count"] = len(entry["members"])
            out.append(room)
        out.sort(key=lambda r: -r.get("ts", 0))
        return out

    def get_members(self):
        entry = _Hub.rooms.get(self.code)
        if not entry:
            return []
        return sorted(entry["members"].values(), key=lambda m: m["ts"])

    def create_room(self, room):
        room = dict(room)
        room["ts"] = _Hub.next_ts()
        _Hub.rooms[room["code"]] = {"room": room, "members": {}, "started": False}
        self._add_member(room["code"], True)
        self._push(self.user_id, {"type": "joined"})

    def join_room(self, room):
        entry = _Hub.rooms.get(room.get("code"))
        if not entry or entry["started"]:
            self._push(self.user_id, {"type": "error", "message": "Room tidak ditemukan atau sudah ditutup"})
            return
        if len(entry["members"]) >= entry["room"]["max"]:
            self._push(self.user_id, {"type": "error", "message": "Room penuh"})
            return
        self._add_member(room["code"], False)
        self._push(self.user_id, {"type": "joined"})

    def set_ready(self, ready):
        entry = _Hub.rooms.get(self.code)
        if entry and self.user_id in entry["members"]:
            entry["members"][self.user_id]["ready"] = bool(ready)

    def set_config(self, cfg):
        entry = _Hub.rooms.get(self.code)
        if entry and self.is_host and self.user_id in entry["members"]:
            entry["members"][self.user_id]["cfg"] = dict(cfg)

    def start_game(self, roles, names=None):
        entry = _Hub.rooms.get(self.code)
        if not entry or not self.is_host:
            return
        entry["started"] = True
        for uid in entry["members"]:
            if uid != self.user_id:
                self._push(uid, {"type": "start", "roles": roles, "names": names or {}, "code": self.code})

    def leave(self):
        entry = _Hub.rooms.get(self.code)
        if entry:
            if self.is_host:
                for uid in entry["members"]:
                    if uid != self.user_id and not entry["started"]:
                        self._push(uid, {"type": "closed", "message": "Host keluar, room ditutup"})
                del _Hub.rooms[self.code]
            else:
                entry["members"].pop(self.user_id, None)
        self.code = None
        self.is_host = False

    def finish(self):
        entry = _Hub.rooms.get(self.code)
        if entry and self.is_host:
            self.code = None      # room tetap ada (started) sampai proses selesai
            self.is_host = False
            return
        self.leave()

    def poll_events(self):
        events = _Hub.inboxes.get(self.user_id, [])
        _Hub.inboxes[self.user_id] = []
        return events


def LobbyManager(username, user_id):
    """Pabrik: pilih implementasi sesuai platform."""
    return (WebLobby if IS_WEB else LocalLobby)(username, user_id)
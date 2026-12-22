"""
Jembatan Python <-> JavaScript, khusus untuk build web (pygbag).

Di desktop, IS_WEB = False dan semua fungsi di sini otomatis jadi no-op,
supaya file yang memanggilnya (network.py, auth_screen.py, dst) tidak perlu
if/else platform berserakan di banyak tempat.

Kontrak dengan sisi JavaScript (lihat static/js/game_bridge.js):
    window.CABHIK_SESSION_JSON   -> string JSON {"id":..,"username":..} atau null
    window.cabhikGameReady()     -> Python panggil ini setelah layar AUTH selesai
    window.cabhikJoinRoom(u, r)  -> Python minta JS subscribe channel realtime
    window.cabhikLeaveRoom()     -> Python minta JS unsubscribe
    window.cabhikSendPosition(s) -> Python kirim posisi (s = JSON string)
    window.cabhikIncoming        -> array JS berisi JSON string, diisi JS saat
                                    ada broadcast masuk, dikosongkan oleh Python

Lobby (daftar room / ruang tunggu) -- dipakai core/lobby.py lewat js_call,
js_get dan poll_queue di bawah.
"""

import sys
import json
import pygame

IS_WEB = sys.platform == "emscripten"

if IS_WEB:
    import platform
    _window = platform.window
else:
    _window = None

def handle_resize(event, ctx, screen):
    """Perbarui ukuran dari event VIDEORESIZE.

    Di web, render surface tetap 800x600 (biarkan browser CSS / canvas GPU
    yang menangani scaling ke fullscreen).
    JANGAN set ctx["WIDTH"]/ctx["HEIGHT"] ke resolusi window browser (misal 1920x1080),
    karena surface screen hanya berukuran 800x600! Jika ctx diubah ke 1920x1080,
    semua kalkulasi posisi UI (W // 2 = 960) akan digambar di luar surface
    (terpotong di batas x > 800), menyebabkan layar menjadi HITAM/KOSONG.
    """
    if IS_WEB:
        ctx["WIDTH"] = screen.get_width()
        ctx["HEIGHT"] = screen.get_height()
        return screen

    ctx["WIDTH"], ctx["HEIGHT"] = event.w, event.h
    return pygame.display.set_mode((event.w, event.h), pygame.RESIZABLE)

def log(*args):
    """Print biasa (untuk desktop) SEKALIGUS kirim ke DevTools Console asli
    di browser lewat platform.window.console.log -- karena console bawaan
    pygbag (xterm) butuh vt/xterm.js yang 404 di setup kamu, print() biasa
    tidak pernah sampai ke mana pun yang terlihat."""
    msg = " ".join(str(a) for a in args)
    print(msg)
    if IS_WEB and _window:
        try:
            _window.console.log(f"[CABHIK] {msg}")
        except Exception:
            pass

def get_session():
    """Baca sesi yang di-set auth.js setelah login/signup Supabase (JS) berhasil.
    Return dict {'id':.., 'username':..} atau None kalau belum login."""
    if not IS_WEB:
        return None
    try:
        raw = _window.CABHIK_SESSION_JSON
        if not raw or str(raw) in ("undefined", "null", "None", ""):
            return None
        return json.loads(str(raw))
    except Exception:
        return None


def notify_game_ready():
    """Beri tahu JS kalau layar AUTH pygame sudah kelar & pindah ke MENU,
    supaya overlay HTML bisa disembunyikan total kalau belum."""
    if not IS_WEB:
        return
    try:
        _window.cabhikGameReady()
    except Exception:
        pass


def join_room(username, room_id):
    if not IS_WEB:
        return
    try:
        _window.cabhikJoinRoom(username, room_id)
    except Exception as e:
        print(f"[web_bridge] gagal join room: {e}")


def leave_room():
    if not IS_WEB:
        return
    try:
        _window.cabhikLeaveRoom()
    except Exception:
        pass


def send_position(payload: dict):
    if not IS_WEB:
        return
    try:
        _window.cabhikSendPosition(json.dumps(payload))
    except Exception:
        pass


# ----------------------------------------------------------------------
# Helper generik (dipakai lobby)
# ----------------------------------------------------------------------
def js_call(name, *args):
    """Panggil fungsi global JS `window[name](*args)`. No-op di desktop.
    Pakai str/int saja sebagai argumen (objek dikirim sebagai JSON string)."""
    if not IS_WEB:
        return None
    try:
        return getattr(_window, name)(*args)
    except Exception as e:
        log(f"js_call {name} gagal: {e}")
        return None


def js_get(name):
    """Baca string global JS `window[name]`. None kalau belum ada."""
    if not IS_WEB:
        return None
    try:
        value = getattr(_window, name)
        if value is None:
            return None
        text = str(value)
        return None if text in ("undefined", "null") else text
    except Exception:
        return None


def poll_queue(name):
    """Kosongkan antrean array global JS `window[name]` (isinya JSON string),
    kembalikan sebagai list of dict."""
    events = []
    if not IS_WEB:
        return events
    try:
        queue = getattr(_window, name)
        n = queue.length
    except Exception:
        return events
    for _ in range(n):
        try:
            raw = queue.shift()
            events.append(json.loads(str(raw)))
        except Exception:
            continue
    return events


def send_event(payload: dict):
    """Kirim event alur game (sync/act/out) ke semua pemain di room."""
    if not IS_WEB:
        return
    try:
        _window.cabhikSendEvent(json.dumps(payload))
    except Exception:
        pass


def poll_events():
    """Kosongkan antrean window.cabhikGameEvents."""
    return poll_queue("cabhikGameEvents")


def poll_incoming():
    """Kosongkan antrean window.cabhikIncoming, kembalikan sebagai list of dict.
    Dipanggil sekali per frame dari NetworkManager saat IS_WEB."""
    return poll_queue("cabhikIncoming")

# ----------------------------------------------------------------------
# Kesehatan koneksi room game
# ----------------------------------------------------------------------
def net_state():
    """'ok' | 'reconnecting' | 'off' (di desktop selalu 'ok')."""
    if not IS_WEB:
        return "ok"
    return js_get("cabhikNetState") or "off"


def last_rx_age():
    """Detik sejak paket realtime terakhir dari pemain lain (None bila belum ada info)."""
    if not IS_WEB:
        return None
    raw = js_get("cabhikLastRx")
    try:
        ms = float(raw)
    except (TypeError, ValueError):
        return None
    if ms <= 0:
        return None
    import time as _t
    return max(0.0, _t.time() - ms / 1000.0)


def game_reconnect():
    """Bangun ulang channel room game (koneksi diam-diam putus)."""
    js_call("cabhikGameReconnect")


# ----------------------------------------------------------------------
# Perangkat sentuh (HP / tablet)
# ----------------------------------------------------------------------
def is_touch_device():
    """True bila browser melaporkan layar sentuh (HP/tablet). Selalu False di desktop."""
    if not IS_WEB:
        return False
    try:
        return int(_window.navigator.maxTouchPoints or 0) > 0 and bool(
            _window.matchMedia("(pointer: coarse)").matches)
    except Exception:
        return False


# ----------------------------------------------------------------------
# Akun: statistik / ganti nama / klaim XP (fungsi JS ada di static/js/game_bridge.js)
# ----------------------------------------------------------------------
def _js_json(name):
    raw = js_get(name)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None


def load_stats(user_id):
    js_call("cabhikLoadStats", str(user_id))


def stats_result():
    """{"xp","level","matches","wins"} bila sudah dimuat, selain itu None."""
    return _js_json("CABHIK_STATS_JSON")


def rename_user(user_id, name):
    js_call("cabhikRename", str(user_id), str(name))


def rename_result():
    return _js_json("CABHIK_RENAME_JSON")


def award_xp(game_id, xp, win, coins=0):
    js_call("cabhikAwardXp", str(game_id), int(xp), bool(win), int(coins))


def xp_result():
    return _js_json("CABHIK_XP_JSON")


# ----------------------------------------------------------------------
# Teman / Social (fungsi JS: cabhikFriend* di static/js/game_bridge.js)
# ----------------------------------------------------------------------
def friends_list():
    js_call("cabhikFriendList")


def friends_search(query):
    js_call("cabhikFriendSearch", str(query))


def friend_act(op, other_id, name=""):
    """op: 'add' | 'accept' | 'reject'."""
    js_call("cabhikFriendAct", str(op), str(other_id), str(name))


def friends_poll():
    """Kosongkan antrean window.cabhikFriendEvents (list of dict)."""
    return poll_queue("cabhikFriendEvents")


# ----------------------------------------------------------------------
# Shop skin (fungsi JS: cabhikShop* di static/js/game_bridge.js)
# ----------------------------------------------------------------------
def shop_load():
    js_call("cabhikShopLoad")


def shop_buy(skin_id):
    js_call("cabhikShopBuy", str(skin_id))


def shop_equip(role, skin_id):
    """skin_id '' = kembali ke skin default."""
    js_call("cabhikShopEquip", str(role), str(skin_id or ""))


def shop_poll():
    """Kosongkan antrean window.cabhikShopEvents (list of dict)."""
    return poll_queue("cabhikShopEvents")


def prompt_start(title, default="", max_len=60):
    """Buka kotak input HTML buatan sendiri (aman di iframe; window.prompt() sering diblokir). Hasil: prompt_poll()."""
    if not IS_WEB:
        return False
    js_call("cabhikTextPrompt", str(title), str(default), int(max_len))
    return True


def prompt_poll():
    """None = masih terbuka / tidak ada; ("ok", teks) atau ("cancel", "")."""
    res = _js_json("CABHIK_PROMPT_JSON")
    if not res or res.get("status") in (None, "pending"):
        return None
    try:
        _window.CABHIK_PROMPT_JSON = ""        # sekali baca
    except Exception:
        pass
    return res["status"], str(res.get("text", ""))


# ----------------------------------------------------------------------
# Ukuran layar game di HP + pengaturan grafis
# ----------------------------------------------------------------------
QUALITY_HEIGHT = {"normal": 480, "low": 400}      # tinggi layar logis di perangkat sentuh
_fit = {"t": 0.0, "tries": 0, "touch": None}


def pref_get(key, default=None):
    """Baca pengaturan tersimpan di browser (localStorage). Di desktop selalu default."""
    if not IS_WEB:
        return default
    try:
        v = _window.localStorage.getItem("cabhik_" + key)
        return default if v is None or str(v) in ("null", "undefined") else str(v)
    except Exception:
        return default


def pref_set(key, value):
    if not IS_WEB:
        return
    try:
        _window.localStorage.setItem("cabhik_" + key, str(value))
    except Exception:
        pass


def target_height(ctx):
    return QUALITY_HEIGHT.get(ctx.get("quality", "normal"), 480)


def fit_screen(screen, ctx):
    """Di HP/tablet: samakan rasio layar game dengan rasio jendela browser dan pakai resolusi kecil
    (480 / 400 px tinggi). Browser lalu memperbesar kanvas secara seragam -> tidak melar/terpotong dan
    jauh lebih ringan di HP spek menengah. Di desktop tidak melakukan apa pun."""
    if not IS_WEB:
        return screen
    import time as _t
    now = _t.time()
    if now - _fit["t"] < 0.4:
        return screen
    _fit["t"] = now
    if _fit["touch"] is None:
        _fit["touch"] = is_touch_device()
    if not _fit["touch"]:
        return screen
    try:
        iw, ih = float(_window.innerWidth), float(_window.innerHeight)
    except Exception:
        return screen
    if iw <= 0 or ih <= 0:
        return screen
    if _fit.get("size") != (iw, ih):          # ukuran jendela/iframe berubah (mis. layar penuh) -> sesuaikan lagi
        _fit["size"] = (iw, ih)
        _fit["tries"] = 0
    if _fit["tries"] > 40:
        return screen
    h = target_height(ctx)
    w = int(max(h * 4 / 3.0, min(h * 2.3, h * iw / ih)))
    w -= w % 2
    if screen.get_size() == (w, h):
        return screen
    _fit["tries"] += 1
    try:
        screen = pygame.display.set_mode((w, h), pygame.RESIZABLE)
    except Exception as e:
        log("fit_screen gagal:", e)
        _fit["tries"] = 99
    ctx["WIDTH"], ctx["HEIGHT"] = screen.get_size()
    return screen


def reset_fit():
    """Dipanggil saat orientasi/kualitas berubah: izinkan penyesuaian ulang."""
    _fit["tries"] = 0
    _fit["t"] = 0.0

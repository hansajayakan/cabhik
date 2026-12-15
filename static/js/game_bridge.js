// game_bridge.js
// Jembatan JS <-> Python (pygbag) untuk realtime multiplayer + lobby.
// WAJIB dimuat SETELAH auth.js (butuh variabel global `sb` dari sana).

// ===== CAHIK: cegah SDL/pygame "mencuri" keyboard saat user mengetik di form HTML =====
// Tanpa ini, begitu pygame.init() selesai di Python, SDL memasang listener
// keydown/keyup global di document (fase capture) dan memanggil preventDefault()
// di setiap tombol -- termasuk saat fokus ada di <input> login/signup biasa.
// Listener di bawah ini didaftarkan SEJAK AWAL (saat HTML masih diparse, jauh
// sebelum WASM selesai boot), jadi dia jalan LEBIH DULU daripada punya SDL untuk
// event di document/window pada fase capture yang sama, dan stopImmediatePropagation()
// mencegah listener SDL yang terdaftar belakangan ikut diproses sama sekali.
(function () {
    function isFormField(el) {
        return el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA');
    }
    ['keydown', 'keyup', 'keypress'].forEach(function (evtName) {
        window.addEventListener(evtName, function (e) {
            if (isFormField(document.activeElement)) {
                e.stopImmediatePropagation();
            }
        }, true); // true = fase capture, supaya "menang" lebih dulu dari listener SDL
    });
})();
// ===== /CAHIK =====

window.cahikIncoming = [];          // antrean event realtime, dibaca+dikosongkan Python
window.cahikGameEvents = [];        // antrean event alur game (siang/malam), dibaca+dikosongkan Python

let cahikChannel = null;
let cahikRoomArgs = null;           // [username, roomId] room game yang sedang dimainkan
window.cahikNetState = 'off';       // 'off' | 'ok' | 'reconnecting'  (dibaca Python untuk menampilkan petunjuk)
window.cahikLastRx = 0;             // waktu (ms) paket realtime terakhir dari pemain lain

function gameChannelBuild() {
    if (!cahikRoomArgs) return;
    const roomId = cahikRoomArgs[1];
    const old = cahikChannel;
    const ch = sb.channel(`room_${roomId}`, { config: { broadcast: { self: false } } });
    cahikChannel = ch;               // set DULU: callback channel lama jadi diabaikan saat dibuang
    ch.on('broadcast', { event: 'player_move' }, (msg) => {
        window.cahikLastRx = Date.now();
        window.cahikIncoming.push(JSON.stringify(msg.payload));
    });
    ch.on('broadcast', { event: 'game_event' }, (msg) => {
        window.cahikLastRx = Date.now();
        window.cahikGameEvents.push(JSON.stringify(msg.payload));
    });
    window.cahikNetState = 'reconnecting';
    ch.subscribe((status) => {
        if (cahikChannel !== ch) return;
        if (status === 'SUBSCRIBED') {
            window.cahikNetState = 'ok';
            window.cahikLastRx = Date.now();
        } else if (status === 'CHANNEL_ERROR' || status === 'TIMED_OUT' || status === 'CLOSED') {
            window.cahikNetState = 'reconnecting';
            setTimeout(() => { if (cahikChannel === ch) gameChannelBuild(); }, 1500);
        }
    });
    if (old) { try { sb.removeChannel(old); } catch (e) { } }
}

// Dipanggil Python lewat platform.window.cahikJoinRoom(username, roomId)
window.cahikJoinRoom = function (username, roomId) {
    cahikRoomArgs = [username, roomId];
    gameChannelBuild();
};

// Python memanggil ini bila lama tidak ada paket sama sekali padahal pemain lain seharusnya ada
// (koneksi diam-diam putus): bangun ulang channel room game.
window.cahikGameReconnect = function () {
    if (!cahikRoomArgs) return;
    console.warn('[CAHIK] menyambung ulang channel game');
    gameChannelBuild();
};

window.cahikLeaveRoom = function () {
    cahikRoomArgs = null;
    window.cahikNetState = 'off';
    const ch = cahikChannel;
    cahikChannel = null;
    if (ch) { try { sb.removeChannel(ch); } catch (e) { } }
};

// Pemeriksa channel game: kalau statusnya bukan joined/joining, sambungkan ulang.
setInterval(() => {
    if (cahikRoomArgs && cahikChannel && cahikChannel.state !== 'joined' && cahikChannel.state !== 'joining') {
        gameChannelBuild();
    } else if (cahikChannel && cahikChannel.state === 'joined' && window.cahikNetState !== 'ok') {
        window.cahikNetState = 'ok';
    }
}, 4000);

// Dipanggil Python lewat platform.window.cahikSendPosition(jsonString)
window.cahikSendPosition = function (jsonStr) {
    if (!cahikChannel) return;
    const payload = JSON.parse(jsonStr);
    cahikChannel.send({ type: 'broadcast', event: 'player_move', payload });
};

// Dipanggil Python lewat platform.window.cahikSendEvent(jsonString): alur game (sync/act/out)
window.cahikSendEvent = function (jsonStr) {
    if (!cahikChannel) return;
    const payload = JSON.parse(jsonStr);
    cahikChannel.send({ type: 'broadcast', event: 'game_event', payload });
};

// Dipanggil Python setelah layar AUTH pygame selesai -- jaga-jaga kalau
// overlay belum sempat disembunyikan oleh auth.js sendiri (mis. race
// singkat sebelum window.CAHIK_SESSION_JSON dibaca Python).
window.cahikGameReady = function () {
    const overlay = document.getElementById('cahik-auth-overlay');
    if (overlay) overlay.style.display = 'none';
};


// =====================================================================
// LOBBY: daftar room + ruang tunggu, memakai Supabase Realtime PRESENCE.
//
// Dua jenis channel:
//   1. 'cahik_lobby_v1'  -> channel global. Setiap HOST "mengiklankan" room-nya
//      di sini (presence.track). Semua pemain yang membuka dialog Play
//      membaca presenceState() -> itulah daftar room. Kalau host menutup tab,
//      presence-nya hilang sendiri.
//   2. 'lobby_<KODE>'    -> channel per room. Tiap anggota track({id, username,
//      ready, host}). Host menyiarkan event 'start' berisi pembagian role.
//
// Python membaca state lewat:
//   window.CAHIK_ROOMS_JSON    (string JSON, array room)
//   window.CAHIK_MEMBERS_JSON  (string JSON, array anggota room saya)
//   window.cahikLobbyEvents    (antrean JSON: joined | error | closed | start)
// =====================================================================
window.CAHIK_ROOMS_JSON = '[]';
window.CAHIK_MEMBERS_JSON = '[]';
window.cahikLobbyEvents = [];

const CAHIK_LOBBY_CHANNEL = 'cahik_lobby_v1';

let lobbyWatch = null;        // channel global
let lobbyWatchReady = false;  // sudah SUBSCRIBED?
let lobbyAd = null;           // iklan room yang sedang dipasang host
let roomCh = null;            // channel room tempat saya berada
let roomState = null;         // {room, me, isHost, joined, ready, ts, starting, lastCount}

function lobbyEmit(type, data) {
    window.cahikLobbyEvents.push(JSON.stringify(Object.assign({ type: type }, data || {})));
}

let gameAd = null;            // iklan room yang SEDANG BERMAIN (dipasang tiap pemain di dalam game)

function lobbyApplyAd() {
    // Pasang/cabut iklan room di channel global (hanya kalau sudah SUBSCRIBED).
    if (!lobbyWatch || !lobbyWatchReady) return;
    const ch = lobbyWatch;
    try {
        const ad = gameAd || lobbyAd;
        const p = ad ? ch.track(ad) : ch.untrack();
        // gagal/timeout -> coba lagi sebentar lagi (room tidak boleh diam-diam hilang)
        Promise.resolve(p).then((r) => {
            if (ad && r && r !== 'ok') setTimeout(() => { if (lobbyWatch === ch) lobbyApplyAd(); }, 1500);
        }).catch(() => { setTimeout(() => { if (lobbyWatch === ch) lobbyApplyAd(); }, 1500); });
    } catch (e) { console.warn('[CAHIK] lobby ad gagal', e); }
}


// ---- Daftar room: gabungkan iklan dari semua pemain + beri masa tenggang supaya room tidak
// "berkedip hilang" saat presence host sedang dipasang ulang.
const roomSeen = {};          // code -> {room, seen}
function lobbyCollect(ch) {
    const byCode = {};
    Object.values(ch.presenceState()).forEach((metas) => {
        metas.forEach((m) => {
            if (!m || !m.code) return;
            const prev = byCode[m.code];
            if (!prev) { byCode[m.code] = Object.assign({}, m); return; }
            // gabung: daftar pemain yang sudah keluar = gabungan semua; iklan "started" menang
            const left = Array.from(new Set([].concat(prev.left || [], m.left || [])));
            const base = ((m.ts || 0) >= (prev.ts || 0)) ? m : prev;
            byCode[m.code] = Object.assign({}, base, { left: left, started: !!(prev.started || m.started) });
        });
    });
    const now = Date.now();
    Object.keys(byCode).forEach((c) => { roomSeen[c] = { room: byCode[c], seen: now }; });
    lobbyPublishRooms();
}
function lobbyPublishRooms() {
    const now = Date.now();
    const rooms = [];
    Object.keys(roomSeen).forEach((c) => {
        const e = roomSeen[c];
        const grace = e.room.started ? 2500 : 6000;
        if (now - e.seen > grace) { delete roomSeen[c]; return; }
        rooms.push(e.room);
    });
    rooms.sort((a, b) => (b.ts || 0) - (a.ts || 0));
    window.CAHIK_ROOMS_JSON = JSON.stringify(rooms);
}
setInterval(lobbyPublishRooms, 1000);

let lobbyWatchArgs = null;    // argumen terakhir cahikLobbyWatch (untuk refresh otomatis)

// ---- Penjaga akun: dua akun berbeda di browser yang sama berbagi satu sesi login.
// Kalau login di tab lain mengganti akun, tab ini dihentikan supaya tidak "menyamar" jadi akun itu.
let authGuardFor = null;
function installAuthGuard(userId) {
    // hanya aktif bila id yang dipakai game berbentuk UUID akun Supabase (kalau bukan, jangan menebak)
    if (!userId || authGuardFor || typeof sb === 'undefined' || !sb.auth || !sb.auth.onAuthStateChange) return;
    if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(String(userId))) return;
    authGuardFor = String(userId);
    sb.auth.onAuthStateChange((event, session) => {
        const uid = session && session.user && session.user.id;
        if (uid && String(uid) !== authGuardFor) cahikAccountConflict(
            'Akun lain baru saja login di browser ini, sehingga tab ini dihentikan agar game tidak kacau. ' +
            'Untuk memakai dua akun sekaligus, buka akun kedua di jendela Incognito atau browser lain, lalu muat ulang tab ini.');
    });
}

window.cahikAccountConflict = function (message) {
    try { if (cahikChannel) sb.removeChannel(cahikChannel); } catch (e) { }
    try { if (roomCh) sb.removeChannel(roomCh); } catch (e) { }
    try { if (lobbyWatch) sb.removeChannel(lobbyWatch); } catch (e) { }
    cahikChannel = null; roomCh = null; lobbyWatch = null;
    if (document.getElementById('cahik-conflict')) return;
    const d = document.createElement('div');
    d.id = 'cahik-conflict';
    d.style.cssText = 'position:fixed;inset:0;z-index:2147483647;background:rgba(0,0,0,.92);color:#fff;' +
        'display:flex;align-items:center;justify-content:center;text-align:center;padding:24px;' +
        'font:18px/1.5 sans-serif';
    d.textContent = message;
    document.body.appendChild(d);
};

window.cahikLobbyWatch = function (username, userId) {
    installAuthGuard(userId);
    lobbyWatchArgs = [username, userId];
    if (lobbyWatch) return;
    const ch = sb.channel(CAHIK_LOBBY_CHANNEL, { config: { presence: { key: String(userId) } } });
    lobbyWatch = ch;
    ch.on('presence', { event: 'sync' }, () => {
        if (lobbyWatch !== ch) return;
        lobbyCollect(ch);
    });
    ch.subscribe((status) => {
        if (lobbyWatch !== ch) return;
        if (status === 'SUBSCRIBED') {
            lobbyWatchReady = true;
            lobbyApplyAd();
        }
    });
};

// Sambungkan ulang channel daftar room (dipanggil tombol Refresh dan pemeriksa otomatis).
// Iklan room milik host (lobbyAd) dipertahankan, jadi room tetap muncul setelah tersambung lagi.
window.cahikLobbyRefresh = function () {
    if (!lobbyWatchArgs) return;
    const old = lobbyWatch;
    lobbyWatch = null;
    lobbyWatchReady = false;
    Object.keys(roomSeen).forEach((c) => delete roomSeen[c]);
    window.CAHIK_ROOMS_JSON = '[]';
    if (old) { try { sb.removeChannel(old); } catch (e) { } }
    window.cahikLobbyWatch(lobbyWatchArgs[0], lobbyWatchArgs[1]);
};

// Pemeriksa kesehatan: kalau koneksi daftar room terputus (HP tidur, sinyal putus), sambungkan ulang;
// host juga menyegarkan iklan room-nya tiap 5 detik supaya pemain baru selalu melihatnya.
setInterval(() => {
    if (lobbyWatch && lobbyWatch.state !== 'joined' && lobbyWatch.state !== 'joining') {
        console.warn('[CAHIK] channel lobby tidak aktif, menyambung ulang');
        window.cahikLobbyRefresh();
    } else if (lobbyWatch && lobbyWatchReady && (gameAd || lobbyAd)) {
        lobbyApplyAd();
    }
}, 5000);

window.cahikLobbyUnwatch = function () {
    lobbyWatchArgs = null;
    if (!lobbyWatch) return;
    const ch = lobbyWatch;
    lobbyWatch = null;
    lobbyWatchReady = false;
    lobbyAd = null;
    gameAd = null;
    Object.keys(roomSeen).forEach((c) => delete roomSeen[c]);
    window.CAHIK_ROOMS_JSON = '[]';
    Promise.resolve(ch.untrack()).catch(() => { }).finally(() => { sb.removeChannel(ch); });
};

// Dipanggil Python saat game dimulai (semua pemain): room tetap muncul di daftar sebagai "Sedang bermain"
// selama masih ada satu pemain di dalam game, supaya pemain yang terputus bisa masuk kembali.
window.cahikGameAdvertise = function (adJson, username, userId) {
    try { gameAd = JSON.parse(adJson); } catch (e) { return; }
    if (!lobbyWatch) window.cahikLobbyWatch(username, userId);
    lobbyApplyAd();
};

window.cahikGameAdClear = function () {
    gameAd = null;
    lobbyApplyAd();
};

function advertise(count) {
    if (gameAd) return;
    if (!roomState || !roomState.isHost) return;
    if (count === null) lobbyAd = null;
    else lobbyAd = Object.assign({}, roomState.room, { count: count });
    lobbyApplyAd();
}

function trackMe() {
    // track() hanya boleh dipanggil setelah channel SUBSCRIBED.
    if (!roomCh || !roomState || !roomState.subscribed) return;
    const meta = {
        id: roomState.me.id,
        username: roomState.me.username,
        ready: roomState.ready,
        host: roomState.isHost,
        ts: roomState.ts,
    };
    // Konfigurasi role hanya diumumkan host, supaya semua pemain bisa melihatnya.
    if (roomState.isHost && roomState.cfg) meta.cfg = roomState.cfg;
    roomCh.track(meta);
}

function onRoomSync(ch) {
    if (roomCh !== ch || !roomState) return;
    const rs = roomState;
    const members = [];
    Object.values(ch.presenceState()).forEach((metas) => {
        const m = metas[metas.length - 1];
        if (m && m.id) members.push(m);
    });
    members.sort((a, b) => (a.ts || 0) - (b.ts || 0));
    window.CAHIK_MEMBERS_JSON = JSON.stringify(members);

    // Tunggu sampai track() saya sendiri sudah terlihat di state.
    if (!members.some((m) => m.id === rs.me.id)) return;
    const hostPresent = members.some((m) => m.host);

    if (!rs.joined) {
        if (!rs.isHost && !hostPresent) {
            lobbyEmit('error', { message: 'Room tidak ditemukan atau sudah ditutup' });
            leaveRoomChannel();
            return;
        }
        const idx = members.findIndex((m) => m.id === rs.me.id);
        if (!rs.isHost && idx >= rs.room.max) {
            lobbyEmit('error', { message: 'Room penuh' });
            leaveRoomChannel();
            return;
        }
        rs.joined = true;
        lobbyEmit('joined');
    } else if (!rs.isHost && !hostPresent && !rs.starting) {
        lobbyEmit('closed', { message: 'Host keluar, room ditutup' });
        leaveRoomChannel();
        return;
    }

    // Setelah Start, jangan pasang iklan lagi walau ada anggota yang keluar.
    if (rs.isHost && !rs.starting && rs.lastCount !== members.length) {
        rs.lastCount = members.length;
        advertise(members.length);
    }
}

function joinRoomChannel(room, me, isHost) {
    leaveRoomChannel();
    const ch = sb.channel('lobby_' + room.code, {
        config: { presence: { key: String(me.id) }, broadcast: { self: false } },
    });
    roomCh = ch;
    roomState = {
        room: room, me: me, isHost: isHost, joined: false, ready: false,
        ts: Date.now(), starting: false, lastCount: -1, subscribed: false, cfg: null,
    };
    ch.on('presence', { event: 'sync' }, () => onRoomSync(ch));
    ch.on('broadcast', { event: 'start' }, (msg) => {
        if (roomCh !== ch || !roomState) return;
        roomState.starting = true;
        lobbyEmit('start', {
            roles: (msg.payload && msg.payload.roles) || {},
            names: (msg.payload && msg.payload.names) || {}, code: room.code
        });
    });
    ch.subscribe((status) => {
        if (roomCh !== ch) return;
        if (status === 'SUBSCRIBED') {
            roomState.subscribed = true;
            trackMe();
        } else if (status === 'CHANNEL_ERROR' || status === 'TIMED_OUT') {
            lobbyEmit('error', { message: 'Gagal terhubung ke room' });
            leaveRoomChannel();
        }
    });
}

function leaveRoomChannel() {
    const ch = roomCh;
    if (roomState && roomState.isHost) advertise(null);
    roomCh = null;
    roomState = null;
    window.CAHIK_MEMBERS_JSON = '[]';
    if (ch) {
        Promise.resolve(ch.untrack()).catch(() => { }).finally(() => { sb.removeChannel(ch); });
    }
}

// Python: lobby.create_room(room)  -> room = {code,name,host,host_id,max}
window.cahikCreateRoom = function (roomJson, username, userId) {
    const room = JSON.parse(roomJson);
    room.ts = Date.now();
    joinRoomChannel(room, { id: String(userId), username: username }, true);
};

// Python: lobby.join_room(room)
window.cahikJoinRoomLobby = function (roomJson, username, userId) {
    joinRoomChannel(JSON.parse(roomJson), { id: String(userId), username: username }, false);
};

window.cahikSetReady = function (value) {
    if (!roomCh || !roomState) return;
    roomState.ready = !!value;
    trackMe();
};

// Host: umumkan konfigurasi role (JSON string) ke anggota room.
window.cahikSetConfig = function (cfgJson) {
    if (!roomCh || !roomState || !roomState.isHost) return;
    try { roomState.cfg = JSON.parse(cfgJson); } catch (e) { return; }
    trackMe();   // kalau belum SUBSCRIBED, nilai ikut terkirim saat SUBSCRIBED
};

// Host menekan Start. rolesJson = {"<userId>": "villager"|"cindaku", ...}
window.cahikStartGame = function (rolesJson, namesJson) {
    if (!roomCh || !roomState || !roomState.isHost) return;
    const ch = roomCh;
    roomState.starting = true;
    let names = {};
    try { names = JSON.parse(namesJson || '{}'); } catch (e) { }
    ch.send({ type: 'broadcast', event: 'start', payload: { roles: JSON.parse(rolesJson), names: names } });
    advertise(null);   // room yang sudah main tidak muncul lagi di daftar
    // Beri waktu broadcast terkirim sebelum host benar-benar keluar dari channel.
    setTimeout(() => { if (roomCh === ch) leaveRoomChannel(); }, 1500);
};

window.cahikLeaveLobby = function () {
    leaveRoomChannel();
};
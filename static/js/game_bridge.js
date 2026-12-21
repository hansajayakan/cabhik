// game_bridge.js
// Jembatan JS <-> Python (pygbag) untuk realtime multiplayer + lobby.
// WAJIB dimuat SETELAH auth.js (butuh variabel global `sb` dari sana).

// ===== CABHIK: cegah SDL/pygame "mencuri" keyboard saat user mengetik di form HTML =====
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
// ===== /CABHIK =====

window.cabhikIncoming = [];          // antrean event realtime, dibaca+dikosongkan Python
window.cabhikGameEvents = [];        // antrean event alur game (siang/malam), dibaca+dikosongkan Python

let cabhikChannel = null;
let cabhikRoomArgs = null;           // [username, roomId] room game yang sedang dimainkan
window.cabhikNetState = 'off';       // 'off' | 'ok' | 'reconnecting'  (dibaca Python untuk menampilkan petunjuk)
window.cabhikLastRx = 0;             // waktu (ms) paket realtime terakhir dari pemain lain

function gameChannelBuild() {
    if (!cabhikRoomArgs) return;
    const roomId = cabhikRoomArgs[1];
    const old = cabhikChannel;
    const ch = sb.channel(`room_${roomId}`, { config: { broadcast: { self: false } } });
    cabhikChannel = ch;               // set DULU: callback channel lama jadi diabaikan saat dibuang
    ch.on('broadcast', { event: 'player_move' }, (msg) => {
        window.cabhikLastRx = Date.now();
        window.cabhikIncoming.push(JSON.stringify(msg.payload));
    });
    ch.on('broadcast', { event: 'game_event' }, (msg) => {
        window.cabhikLastRx = Date.now();
        window.cabhikGameEvents.push(JSON.stringify(msg.payload));
    });
    window.cabhikNetState = 'reconnecting';
    ch.subscribe((status) => {
        if (cabhikChannel !== ch) return;
        if (status === 'SUBSCRIBED') {
            window.cabhikNetState = 'ok';
            window.cabhikLastRx = Date.now();
        } else if (status === 'CHANNEL_ERROR' || status === 'TIMED_OUT' || status === 'CLOSED') {
            window.cabhikNetState = 'reconnecting';
            setTimeout(() => { if (cabhikChannel === ch) gameChannelBuild(); }, 1500);
        }
    });
    if (old) { try { sb.removeChannel(old); } catch (e) { } }
}

// Dipanggil Python lewat platform.window.cabhikJoinRoom(username, roomId)
window.cabhikJoinRoom = function (username, roomId) {
    cabhikRoomArgs = [username, roomId];
    gameChannelBuild();
};

// Python memanggil ini bila lama tidak ada paket sama sekali padahal pemain lain seharusnya ada
// (koneksi diam-diam putus): bangun ulang channel room game.
window.cabhikGameReconnect = function () {
    if (!cabhikRoomArgs) return;
    console.warn('[CABHIK] menyambung ulang channel game');
    gameChannelBuild();
};

window.cabhikLeaveRoom = function () {
    cabhikRoomArgs = null;
    window.cabhikNetState = 'off';
    const ch = cabhikChannel;
    cabhikChannel = null;
    if (ch) { try { sb.removeChannel(ch); } catch (e) { } }
};

// Pemeriksa channel game: kalau statusnya bukan joined/joining, sambungkan ulang.
setInterval(() => {
    if (cabhikRoomArgs && cabhikChannel && cabhikChannel.state !== 'joined' && cabhikChannel.state !== 'joining') {
        gameChannelBuild();
    } else if (cabhikChannel && cabhikChannel.state === 'joined' && window.cabhikNetState !== 'ok') {
        window.cabhikNetState = 'ok';
    }
}, 4000);

// Dipanggil Python lewat platform.window.cabhikSendPosition(jsonString)
window.cabhikSendPosition = function (jsonStr) {
    if (!cabhikChannel) return;
    const payload = JSON.parse(jsonStr);
    cabhikChannel.send({ type: 'broadcast', event: 'player_move', payload });
};

// Dipanggil Python lewat platform.window.cabhikSendEvent(jsonString): alur game (sync/act/out)
window.cabhikSendEvent = function (jsonStr) {
    if (!cabhikChannel) return;
    const payload = JSON.parse(jsonStr);
    cabhikChannel.send({ type: 'broadcast', event: 'game_event', payload });
};

// Dipanggil Python setelah layar AUTH pygame selesai -- jaga-jaga kalau
// overlay belum sempat disembunyikan oleh auth.js sendiri (mis. race
// singkat sebelum window.CABHIK_SESSION_JSON dibaca Python).
window.cabhikGameReady = function () {
    const overlay = document.getElementById('cabhik-auth-overlay');
    if (overlay) overlay.style.display = 'none';
};


// =====================================================================
// LOBBY: daftar room + ruang tunggu, memakai Supabase Realtime PRESENCE.
//
// Dua jenis channel:
//   1. 'cabhik_lobby_v1'  -> channel global. Setiap HOST "mengiklankan" room-nya
//      di sini (presence.track). Semua pemain yang membuka dialog Play
//      membaca presenceState() -> itulah daftar room. Kalau host menutup tab,
//      presence-nya hilang sendiri.
//   2. 'lobby_<KODE>'    -> channel per room. Tiap anggota track({id, username,
//      ready, host}). Host menyiarkan event 'start' berisi pembagian role.
//
// Python membaca state lewat:
//   window.CABHIK_ROOMS_JSON    (string JSON, array room)
//   window.CABHIK_MEMBERS_JSON  (string JSON, array anggota room saya)
//   window.cabhikLobbyEvents    (antrean JSON: joined | error | closed | start)
// =====================================================================
window.CABHIK_ROOMS_JSON = '[]';
window.CABHIK_MEMBERS_JSON = '[]';
window.cabhikLobbyEvents = [];

const CABHIK_LOBBY_CHANNEL = 'cabhik_lobby_v1';

let lobbyWatch = null;        // channel global
let lobbyWatchReady = false;  // sudah SUBSCRIBED?
let lobbyAd = null;           // iklan room yang sedang dipasang host
let roomCh = null;            // channel room tempat saya berada
let roomState = null;         // {room, me, isHost, joined, ready, ts, starting, lastCount}

function lobbyEmit(type, data) {
    window.cabhikLobbyEvents.push(JSON.stringify(Object.assign({ type: type }, data || {})));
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
    } catch (e) { console.warn('[CABHIK] lobby ad gagal', e); }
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
    window.CABHIK_ROOMS_JSON = JSON.stringify(rooms);
}
setInterval(lobbyPublishRooms, 1000);

let lobbyWatchArgs = null;    // argumen terakhir cabhikLobbyWatch (untuk refresh otomatis)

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
        if (uid && String(uid) !== authGuardFor) cabhikAccountConflict(
            'Akun lain baru saja login di browser ini, sehingga tab ini dihentikan agar game tidak kacau. ' +
            'Untuk memakai dua akun sekaligus, buka akun kedua di jendela Incognito atau browser lain, lalu muat ulang tab ini.');
    });
}

window.cabhikAccountConflict = function (message) {
    try { if (cabhikChannel) sb.removeChannel(cabhikChannel); } catch (e) { }
    try { if (roomCh) sb.removeChannel(roomCh); } catch (e) { }
    try { if (lobbyWatch) sb.removeChannel(lobbyWatch); } catch (e) { }
    cabhikChannel = null; roomCh = null; lobbyWatch = null;
    if (document.getElementById('cabhik-conflict')) return;
    const d = document.createElement('div');
    d.id = 'cabhik-conflict';
    d.style.cssText = 'position:fixed;inset:0;z-index:2147483647;background:rgba(0,0,0,.92);color:#fff;' +
        'display:flex;align-items:center;justify-content:center;text-align:center;padding:24px;' +
        'font:18px/1.5 sans-serif';
    d.textContent = message;
    document.body.appendChild(d);
};

window.cabhikLobbyWatch = function (username, userId) {
    installAuthGuard(userId);
    lobbyWatchArgs = [username, userId];
    if (lobbyWatch) return;
    const ch = sb.channel(CABHIK_LOBBY_CHANNEL, { config: { presence: { key: String(userId) } } });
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
window.cabhikLobbyRefresh = function () {
    if (!lobbyWatchArgs) return;
    const old = lobbyWatch;
    lobbyWatch = null;
    lobbyWatchReady = false;
    Object.keys(roomSeen).forEach((c) => delete roomSeen[c]);
    window.CABHIK_ROOMS_JSON = '[]';
    if (old) { try { sb.removeChannel(old); } catch (e) { } }
    window.cabhikLobbyWatch(lobbyWatchArgs[0], lobbyWatchArgs[1]);
};

// Pemeriksa kesehatan: kalau koneksi daftar room terputus (HP tidur, sinyal putus), sambungkan ulang;
// host juga menyegarkan iklan room-nya tiap 5 detik supaya pemain baru selalu melihatnya.
setInterval(() => {
    if (lobbyWatch && lobbyWatch.state !== 'joined' && lobbyWatch.state !== 'joining') {
        console.warn('[CABHIK] channel lobby tidak aktif, menyambung ulang');
        window.cabhikLobbyRefresh();
    } else if (lobbyWatch && lobbyWatchReady && (gameAd || lobbyAd)) {
        lobbyApplyAd();
    }
}, 5000);

window.cabhikLobbyUnwatch = function () {
    lobbyWatchArgs = null;
    if (!lobbyWatch) return;
    const ch = lobbyWatch;
    lobbyWatch = null;
    lobbyWatchReady = false;
    lobbyAd = null;
    gameAd = null;
    Object.keys(roomSeen).forEach((c) => delete roomSeen[c]);
    window.CABHIK_ROOMS_JSON = '[]';
    Promise.resolve(ch.untrack()).catch(() => { }).finally(() => { sb.removeChannel(ch); });
};

// Dipanggil Python saat game dimulai (semua pemain): room tetap muncul di daftar sebagai "Sedang bermain"
// selama masih ada satu pemain di dalam game, supaya pemain yang terputus bisa masuk kembali.
window.cabhikGameAdvertise = function (adJson, username, userId) {
    try { gameAd = JSON.parse(adJson); } catch (e) { return; }
    if (!lobbyWatch) window.cabhikLobbyWatch(username, userId);
    lobbyApplyAd();
};

window.cabhikGameAdClear = function () {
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
    window.CABHIK_MEMBERS_JSON = JSON.stringify(members);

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
    window.CABHIK_MEMBERS_JSON = '[]';
    if (ch) {
        Promise.resolve(ch.untrack()).catch(() => { }).finally(() => { sb.removeChannel(ch); });
    }
}

// Python: lobby.create_room(room)  -> room = {code,name,host,host_id,max}
window.cabhikCreateRoom = function (roomJson, username, userId) {
    const room = JSON.parse(roomJson);
    room.ts = Date.now();
    joinRoomChannel(room, { id: String(userId), username: username }, true);
};

// Python: lobby.join_room(room)
window.cabhikJoinRoomLobby = function (roomJson, username, userId) {
    joinRoomChannel(JSON.parse(roomJson), { id: String(userId), username: username }, false);
};

window.cabhikSetReady = function (value) {
    if (!roomCh || !roomState) return;
    roomState.ready = !!value;
    trackMe();
};

// Host: umumkan konfigurasi role (JSON string) ke anggota room.
window.cabhikSetConfig = function (cfgJson) {
    if (!roomCh || !roomState || !roomState.isHost) return;
    try { roomState.cfg = JSON.parse(cfgJson); } catch (e) { return; }
    trackMe();   // kalau belum SUBSCRIBED, nilai ikut terkirim saat SUBSCRIBED
};

// Host menekan Start. rolesJson = {"<userId>": "villager"|"cindaku", ...}
window.cabhikStartGame = function (rolesJson, namesJson) {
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

window.cabhikLeaveLobby = function () {
    leaveRoomChannel();
};

// ======================================================================
// Akun: statistik (level/XP), ganti nama, klaim XP. Hasil ditaruh di variabel global
// (string JSON) yang dibaca Python lewat js_get; status "pending" selama menunggu server.
// ======================================================================
window.CABHIK_STATS_JSON = null;     // {"xp","level","matches","wins"}
window.CABHIK_RENAME_JSON = null;    // {"status":"pending|ok|err","name","msg"}
window.CABHIK_XP_JSON = null;        // {"status":"pending|ok|err","xp","level","msg"}

window.cabhikLoadStats = async function (userId) {
    window.CABHIK_STATS_JSON = null;
    try {
        const { data, error } = await sb.from('player_stats').select('xp, level, coins, total_matches, total_wins').eq('id', userId).maybeSingle();
        if (error) throw error;
        const d = data || {};
        window.CABHIK_STATS_JSON = JSON.stringify({ xp: d.xp || 0, level: d.level || 1, coins: d.coins || 0, matches: d.total_matches || 0, wins: d.total_wins || 0 });
    } catch (e) {
        console.warn('[CABHIK] statistik gagal dimuat:', e && e.message);
        window.CABHIK_STATS_JSON = JSON.stringify({ xp: 0, level: 1, matches: 0, wins: 0, err: true });
    }
};

window.cabhikRename = async function (userId, newName) {
    console.log('[CABHIK] cabhikRename mulai:', userId, newName);
    window.CABHIK_RENAME_JSON = JSON.stringify({ status: 'pending' });
    const fail = (msg) => { console.warn('[CABHIK] rename gagal:', msg); window.CABHIK_RENAME_JSON = JSON.stringify({ status: 'err', msg: msg }); };
    try {
        const name = String(newName || '').trim();
        if (!/^[A-Za-z0-9_]{3,16}$/.test(name)) return fail('Nama 3-16 karakter: huruf, angka, atau _');
        const { data: taken } = await sb.from('profiles').select('id').ilike('username', name).neq('id', userId);
        if (taken && taken.length) return fail('Nama sudah dipakai orang lain');
        const { data: upd, error } = await sb.from('profiles').update({ username: name }).eq('id', userId).select('id');
        if (error) console.warn('[CABHIK] rename update error:', error);
        if (error) return fail(/duplicate|unique/i.test(error.message || '') ? 'Nama sudah dipakai orang lain' : ('Gagal: ' + error.message));
        if (!upd || !upd.length) return fail('Ditolak server (kebijakan RLS profiles belum mengizinkan update)');
        try { await sb.auth.updateUser({ data: { username: name } }); } catch (e) { }
        window.CABHIK_SESSION_JSON = JSON.stringify({ id: userId, username: name });
        window.CABHIK_RENAME_JSON = JSON.stringify({ status: 'ok', name: name });
    } catch (e) {
        fail('Gagal: ' + (e && e.message));
    }
};

window.cabhikAwardXp = async function (gameId, xp, win, coins) {
    window.CABHIK_XP_JSON = JSON.stringify({ status: 'pending' });
    for (let i = 0; i < 3; i++) {                     // ulangi bila jaringan putus sebentar
        try {
            const { data, error } = await sb.rpc('award_xp', { p_game: String(gameId), p_xp: Math.round(xp), p_win: !!win, p_coins: Math.round(coins || 0) });
            if (error) throw error;
            window.CABHIK_XP_JSON = JSON.stringify({ status: 'ok', xp: data.xp, level: data.level, coins: data.coins || 0, dup: !!data.dup });
            return;
        } catch (e) {
            if (i === 2) {
                console.warn('[CABHIK] klaim XP gagal:', e && e.message);
                window.CABHIK_XP_JSON = JSON.stringify({ status: 'err', msg: (e && e.message) || 'gagal' });
            } else {
                await new Promise(r => setTimeout(r, 1500));
            }
        }
    }
};

// ======================================================================
// Teman (menu Social). Fungsi server ada di supabase/friends.sql. Semua hasil masuk ke antrean
// window.cabhikFriendEvents (JSON string), dibaca + dikosongkan Python (core/friends.py):
//   {kind:'list',   status:'ok|err', list:[{id,username,rel}], msg}
//   {kind:'search', status:'ok|err', q, list:[{id,username,rel}], msg}
//   {kind:'act',    status:'ok|err', op:'add|accept|reject', id, name, rel, msg}
// rel: none | sent | incoming | friend
// ======================================================================
window.cabhikFriendEvents = [];

function cabhikFriendPush(obj) {
    window.cabhikFriendEvents.push(JSON.stringify(obj));
}

function cabhikFriendErr(e) {
    const m = (e && e.message) || 'gagal';
    if (/could not find the function|does not exist/i.test(m)) return 'Fitur teman belum aktif di server (jalankan supabase/friends.sql)';
    return m;
}

window.cabhikFriendList = async function () {
    try {
        const { data, error } = await sb.rpc('friend_list');
        if (error) throw error;
        cabhikFriendPush({ kind: 'list', status: 'ok', list: data || [] });
    } catch (e) {
        console.warn('[CABHIK] daftar teman gagal:', e && e.message);
        cabhikFriendPush({ kind: 'list', status: 'err', msg: cabhikFriendErr(e) });
    }
};

window.cabhikFriendSearch = async function (q) {
    q = String(q || '').trim();
    try {
        const { data, error } = await sb.rpc('friend_search', { p_q: q });
        if (error) throw error;
        cabhikFriendPush({ kind: 'search', status: 'ok', q: q, list: data || [] });
    } catch (e) {
        console.warn('[CABHIK] cari pemain gagal:', e && e.message);
        cabhikFriendPush({ kind: 'search', status: 'err', q: q, msg: cabhikFriendErr(e) });
    }
};

// ======================================================================
// Shop skin (fungsi server di supabase/shop.sql). Hasil ke antrean window.cabhikShopEvents (JSON string),
// dibaca + dikosongkan Python (core/shop.py):
//   {kind:'state'|'buy'|'equip', status:'ok|err', skin, role, state:{coins, owned, equipped, prices}, msg}
// ======================================================================
window.cabhikShopEvents = [];

function cabhikShopErr(e) {
    const m = (e && e.message) || 'gagal';
    if (/could not find the function|does not exist/i.test(m)) return 'Shop belum aktif di server (jalankan supabase/shop.sql)';
    if (/failed to fetch|network/i.test(m)) return 'Koneksi terputus, coba lagi';
    return m;
}

async function cabhikShopCall(kind, rpc, args, extra) {
    const base = Object.assign({ kind: kind }, extra || {});
    try {
        const { data, error } = await sb.rpc(rpc, args || {});
        if (error) throw error;
        window.cabhikShopEvents.push(JSON.stringify(Object.assign(base, { status: 'ok', state: data || {} })));
    } catch (e) {
        console.warn('[CABHIK] shop ' + kind + ' gagal:', e && e.message);
        window.cabhikShopEvents.push(JSON.stringify(Object.assign(base, { status: 'err', msg: cabhikShopErr(e) })));
    }
}

window.cabhikShopLoad = function () {
    return cabhikShopCall('state', 'shop_state');
};

window.cabhikShopBuy = function (skinId) {
    return cabhikShopCall('buy', 'buy_skin', { p_skin: String(skinId) }, { skin: String(skinId) });
};

// skinId '' = kembali ke skin default
window.cabhikShopEquip = function (role, skinId) {
    return cabhikShopCall('equip', 'equip_skin', { p_role: String(role), p_skin: String(skinId || '') },
        { role: String(role), skin: String(skinId || '') });
};

// op: 'add' (kirim permintaan) | 'accept' | 'reject' (jawab permintaan masuk)
window.cabhikFriendAct = async function (op, otherId, name) {
    const base = { kind: 'act', op: String(op), id: String(otherId), name: String(name || '') };
    try {
        const res = (op === 'add')
            ? await sb.rpc('friend_request', { p_target: String(otherId) })
            : await sb.rpc('friend_respond', { p_other: String(otherId), p_accept: op === 'accept' });
        if (res.error) throw res.error;
        cabhikFriendPush(Object.assign(base, { status: 'ok', rel: String(res.data || '') }));
    } catch (e) {
        console.warn('[CABHIK] aksi teman gagal:', op, e && e.message);
        cabhikFriendPush(Object.assign(base, { status: 'err', msg: cabhikFriendErr(e) }));
    }
};


// ======================================================================
// Audio versi web: HTML5 Audio (BUKAN pygame.mixer). Mixer pygbag memakai ScriptProcessorNode di thread utama
// sehingga suara kresek saat frame berat. File ada di static/audio/ (disalin tools/gen_audio.py).
// ======================================================================
const CABHIK_AUDIO = { music: null, name: '', mvol: 0.33, svol: 0.8, mute: false, base: {}, fade: null, urls: {} };

// Python membaca file dari paket game lalu mengirimnya (base64) -> Blob URL, jadi tidak bergantung pada folder static/audio.
window.cabhikAudioLoad = function (name, b64) {
    try {
        const bin = atob(b64);
        const bytes = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
        CABHIK_AUDIO.urls[name] = URL.createObjectURL(new Blob([bytes], { type: 'audio/ogg' }));
    } catch (e) { console.warn('[CABHIK] audio load gagal:', name, e); }
};
function cabhikAudioUrl(name, isMusic) {
    return CABHIK_AUDIO.urls[name] || ('audio/' + (isMusic ? 'music_' : '') + name + '.ogg');   // cadangan: file static
}

function cabhikAudioApply() {
    if (CABHIK_AUDIO.music) CABHIK_AUDIO.music.volume = CABHIK_AUDIO.mute ? 0 : Math.max(0, Math.min(1, CABHIK_AUDIO.mvol));
}

function cabhikAudioTryPlay() {
    const m = CABHIK_AUDIO.music;
    if (m && CABHIK_AUDIO.name && m.paused) {
        const p = m.play();
        if (p && p.catch) p.catch(() => { });          // diblokir browser sampai ada sentuhan: dicoba lagi di bawah
    }
}
['pointerdown', 'keydown', 'touchstart'].forEach(ev => window.addEventListener(ev, cabhikAudioTryPlay, { passive: true }));

window.cabhikAudioVol = function (musicVol, sfxVol, mute) {
    CABHIK_AUDIO.mvol = Number(musicVol);
    CABHIK_AUDIO.svol = Number(sfxVol);
    CABHIK_AUDIO.mute = !!mute;
    cabhikAudioApply();
};

window.cabhikAudioMusic = function (name) {
    name = String(name || '');
    if (name === CABHIK_AUDIO.name) return;
    CABHIK_AUDIO.name = name;
    if (CABHIK_AUDIO.fade) { clearInterval(CABHIK_AUDIO.fade); CABHIK_AUDIO.fade = null; }
    const old = CABHIK_AUDIO.music;
    const next = name ? new Audio(cabhikAudioUrl('music_' + name, false)) : null;
    if (next) {
        next.loop = true; next.preload = 'auto';
        next.onerror = () => console.warn('[CABHIK] musik gagal diputar:', name, next.error && next.error.message);
    }
    // pergantian lagu: lagu lama memudar, lagu baru langsung mulai
    CABHIK_AUDIO.music = next;
    cabhikAudioApply();
    if (old) {
        let v = old.volume;
        const t = setInterval(() => {
            v -= 0.05;
            if (v <= 0) { clearInterval(t); old.pause(); old.src = ''; } else old.volume = v;
        }, 60);
    }
    cabhikAudioTryPlay();
};

window.cabhikSfx = function (name, vol) {
    if (CABHIK_AUDIO.mute || CABHIK_AUDIO.svol <= 0) return;
    let b = CABHIK_AUDIO.base[name];
    if (!b) { b = CABHIK_AUDIO.base[name] = new Audio(cabhikAudioUrl(name, false)); b.preload = 'auto'; }
    try {
        const a = b.cloneNode();
        a.volume = Math.max(0, Math.min(1, CABHIK_AUDIO.svol * Number(vol || 1)));
        const p = a.play();
        if (p && p.catch) p.catch(() => { });
    } catch (e) { }
};

// ---------------------------------------------------------------------------
// Input teks buatan sendiri (window.prompt() diblokir di iframe tanpa allow-modals)
// ---------------------------------------------------------------------------
window.CABHIK_JS_VERSION = '2026-12-21-b';
console.log('[CABHIK] game_bridge.js versi ' + window.CABHIK_JS_VERSION + (window.self !== window.top ? ' (di dalam iframe)' : ''));

window.cabhikTextPrompt = function (title, def, maxLen) {
    console.log('[CABHIK] cabhikTextPrompt dibuka:', title);
    window.CABHIK_PROMPT_JSON = JSON.stringify({ status: 'pending' });
    const old = document.getElementById('cabhik-prompt');
    if (old) old.remove();
    const wrap = document.createElement('div');
    wrap.id = 'cabhik-prompt';
    wrap.style.cssText = 'position:fixed;inset:0;z-index:99999;background:rgba(0,0,0,.65);display:flex;align-items:center;justify-content:center;font-family:monospace;';
    const box = document.createElement('div');
    box.style.cssText = 'background:#403028;border:4px solid #60483e;padding:16px;width:min(86vw,360px);color:#fff;box-sizing:border-box;';
    const lbl = document.createElement('div');
    lbl.textContent = title || '';
    lbl.style.cssText = 'margin-bottom:10px;font-size:15px;line-height:1.3;';
    const inp = document.createElement('input');
    inp.type = 'text';
    inp.value = def || '';
    inp.maxLength = maxLen || 60;
    inp.autocomplete = 'off';
    inp.style.cssText = 'width:100%;box-sizing:border-box;padding:10px;font-size:16px;border:2px solid #222;background:#fff;color:#000;';
    const row = document.createElement('div');
    row.style.cssText = 'display:flex;gap:10px;margin-top:12px;';
    const mk = (t) => {
        const b = document.createElement('button');
        b.textContent = t;
        b.style.cssText = 'flex:1;padding:10px;font-size:15px;font-family:monospace;background:#8b8b8b;color:#fff;border:3px solid #333;cursor:pointer;';
        return b;
    };
    const ok = mk('OK'), cancel = mk('Batal');
    // SDL/pygbag memasang listener keyboard (fase capture) yang bisa memakan ketikan -> potong di window lebih dulu
    const kb = (e) => { if (e.target === inp) e.stopImmediatePropagation(); };
    const evs = ['keydown', 'keyup', 'keypress', 'beforeinput', 'input'];
    evs.forEach((n) => window.addEventListener(n, kb, true));
    const keep = setInterval(() => {                    // kanvas sering merebut fokus kembali
        if (document.activeElement !== inp && document.activeElement !== ok && document.activeElement !== cancel) {
            try { inp.focus(); } catch (e) { }
        }
    }, 400);
    const done = (status) => {
        clearInterval(keep);
        evs.forEach((n) => window.removeEventListener(n, kb, true));
        console.log('[CABHIK] cabhikTextPrompt selesai:', status);
        window.CABHIK_PROMPT_JSON = JSON.stringify({ status: status, text: inp.value });
        wrap.remove();
        try { const c = document.querySelector('canvas'); if (c) c.focus(); } catch (e) { }
    };
    ok.onclick = () => done('ok');
    cancel.onclick = () => done('cancel');
    inp.addEventListener('keydown', (e) => {
        e.stopPropagation();                            // jangan bocor ke kontrol game
        if (e.key === 'Enter') done('ok');
        else if (e.key === 'Escape') done('cancel');
    });
    inp.addEventListener('keyup', (e) => e.stopPropagation());
    row.append(ok, cancel);
    box.append(lbl, inp, row);
    wrap.append(box);
    document.body.appendChild(wrap);
    setTimeout(() => { try { inp.focus(); inp.select(); } catch (e) { } }, 50);
};

// Layar penuh; di dalam iframe (situs lain tanpa allowfullscreen) -> buka game di tab baru.
window.cabhikFullscreen = function () {
    const inFrame = (window.self !== window.top);
    const el = document.documentElement;
    const fallback = () => { if (inFrame) { try { window.open(location.href, '_blank'); } catch (e) { } } };
    try {
        if (document.fullscreenElement) { document.exitFullscreen(); return; }
        if (!el.requestFullscreen) return fallback();
        Promise.resolve(el.requestFullscreen({ navigationUI: 'hide' })).catch(fallback);
    } catch (e) { fallback(); }
};
(function () {
    if (window.self !== window.top) document.documentElement.classList.add('in-frame');
})();

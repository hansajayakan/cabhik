// Konfigurasi Klien Supabase
const SUPABASE_URL = 'https://ckfhopanlonbqppseoqt.supabase.co';
const SUPABASE_KEY = 'sb_publishable_Xg6yvPiOqr7GRbtYLApeUQ_Z9U9RkhW';

// PENTING: nama variabel TIDAK BOLEH "supabase" lagi -- itu membayangi objek
// global `supabase` yang dibawa CDN (window.supabase), jadi baris lama
// `const supabase = supabase.createClient(...)` selalu gagal dengan
// "ReferenceError: Cannot access 'supabase' before initialization".
const sb = supabase.createClient(SUPABASE_URL, SUPABASE_KEY);

// HP: layar penuh + kunci landscape (hanya berhasil dari sentuhan pengguna; kalau ditolak browser, diabaikan --
// overlay "putar HP" di template tetap meminta pemain memutar sendiri).
function cabhikGoLandscape() {
    try {
        if (!(window.matchMedia && window.matchMedia('(pointer: coarse)').matches)) return;
        const el = document.documentElement;
        const fs = el.requestFullscreen ? el.requestFullscreen({ navigationUI: 'hide' }) : Promise.resolve();
        Promise.resolve(fs).catch(() => { }).then(() => {
            if (screen.orientation && screen.orientation.lock) return screen.orientation.lock('landscape');
        }).catch(() => { });
    } catch (e) { }
}

// Fungsi Ganti Tab UI (Masuk vs Daftar)
function pindahTab(tab) {
    document.querySelectorAll('.form-section').forEach(el => el.classList.remove('aktif'));
    document.querySelectorAll('.tab-btn').forEach(el => el.classList.remove('aktif'));
    document.getElementById('notifikasi').innerText = '';

    if (tab === 'login') {
        document.getElementById('form-login').classList.add('aktif');
        document.querySelectorAll('.tab-btn')[0].classList.add('aktif');
    } else {
        document.getElementById('form-signup').classList.add('aktif');
        document.querySelectorAll('.tab-btn')[1].classList.add('aktif');
    }
}

// Fungsi Menampilkan Notifikasi
function tunjukkanNotif(pesan, tipe) {
    const notifEl = document.getElementById('notifikasi');
    notifEl.innerText = pesan;
    notifEl.className = 'pesan-notif ' + tipe;
}

// Sembunyikan overlay login & serahkan sesi ke Python (dibaca lewat
// platform.window.CABHIK_SESSION_JSON di core/web_bridge.py)
function masukKeGame(userId, username) {
    if (window.MM) {
        window.MM.UME = true;
    }
    window.CABHIK_SESSION_JSON = JSON.stringify({ id: userId, username: username });

    const overlay = document.getElementById('cabhik-auth-overlay') || document.querySelector('.gapura-container');
    if (overlay) overlay.style.display = 'none';
    const container = document.querySelector('.gapura-container');
    if (container) container.style.display = 'none';

    // Berikan fokus kembali ke canvas game
    const canvas = document.getElementById('canvas');
    if (canvas) {
        canvas.focus();
    }
}

// Logika Pendaftaran (Signup)
async function prosesSignup() {
    const user = document.getElementById('sig-username').value;
    const email = document.getElementById('sig-email').value;
    const pass = document.getElementById('sig-password').value;
    const repass = document.getElementById('sig-retype').value;

    if (!user || !email || !pass || !repass) {
        return tunjukkanNotif('Semua gulungan harus diisi!', 'error');
    }
    if (pass !== repass) {
        return tunjukkanNotif('Mantra sandi tidak selaras!', 'error');
    }

    tunjukkanNotif('Sedang mengikat perjanjian...', 'sukses');

    // Cek Username di Database
    const { data: cekUser } = await sb.from('profiles').select('username').eq('username', user);
    if (cekUser && cekUser.length > 0) {
        return tunjukkanNotif('Nama samaran sudah dipakai orang lain!', 'error');
    }

    // Proses Daftar Supabase Auth
    const { data, error } = await sb.auth.signUp({
        email: email,
        password: pass,
        options: { data: { username: user } }
    });

    if (error) {
        tunjukkanNotif(error.message, 'error');
    } else {
        tunjukkanNotif('Perjanjian terikat! Silakan Masuk Desa.', 'sukses');
        setTimeout(() => pindahTab('login'), 2000);
    }
}

// Logika Masuk (Login)
async function prosesLogin() {
    let email = document.getElementById('log-email').value.trim();
    const pass = document.getElementById('log-password').value;

    if (!email || !pass) {
        return tunjukkanNotif('Nama/Email dan Sandi tidak boleh kosong!', 'error');
    }

    cabhikGoLandscape();                      // harus di dalam sentuhan pengguna, sebelum await apa pun
    tunjukkanNotif('Mengetuk gerbang desa...', 'sukses');

    if (email && !email.includes('@')) {            // login dengan nama: cari emailnya di server
        const { data: mail, error: mailErr } = await sb.rpc('email_for_login', { p_name: email });
        if (mailErr) {
            console.error('[CABHIK] email_for_login gagal:', mailErr.message);
            return tunjukkanNotif('Login dengan nama belum aktif. Gunakan email Anda.', 'error');
        }
        if (!mail) return tunjukkanNotif('Akses ditolak! Nama / Email atau Sandi salah.', 'error');
        email = mail;
    }

    const { data, error } = await sb.auth.signInWithPassword({ email: email, password: pass });

    if (error) {
        console.error('[CABHIK] login gagal:', error.status, error.code, error.message);
        const m = (error.message || '').toLowerCase();
        if (m.includes('invalid login')) return tunjukkanNotif('Akses ditolak! Email atau Sandi salah.', 'error');
        if (m.includes('not confirmed')) return tunjukkanNotif('Email belum dikonfirmasi. Cek kotak masuk email Anda.', 'error');
        return tunjukkanNotif('Gagal masuk: ' + error.message, 'error');   // mis. kunci API salah / jaringan / CORS
    }

    const { data: profile, error: profileError } = await sb
        .from('profiles')
        .select('username')
        .eq('id', data.user.id)
        .single();

    if (profileError || !profile) {
        return tunjukkanNotif('Login berhasil, tapi profil tidak ditemukan. Jalankan migrasi SQL / hubungi admin.', 'error');
    }

    tunjukkanNotif(`Selamat datang kembali, ${profile.username}!`, 'sukses');

    // Serahkan sesi ke game pygame (WASM) & sembunyikan form
    setTimeout(() => masukKeGame(data.user.id, profile.username), 800);
}
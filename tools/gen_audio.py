"""
Buat efek suara & musik latar CABHIK lewat sintesis kode (bebas lisensi, buatan sendiri).
Jalankan dari folder proyek (butuh numpy + ffmpeg):   python tools/gen_audio.py
Hasil: assets/audio/*.ogg. Anda bebas MENGGANTI file-file itu dengan suara lain (nama file sama, format OGG/WAV).
"""
import os
import subprocess
import tempfile
import wave

import numpy as np

SR = 44100
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "assets", "audio")
WEB_OUT = os.path.join(ROOT, "static", "audio")
rng = np.random.default_rng(7)


def t_(d):
    return np.arange(int(SR * d)) / SR


def env(n, a=0.005, d=0.1, s=0.0, r=0.05):
    """Envelope ADSR sederhana (detik); s = level sustain."""
    e = np.ones(n)
    na, nd, nr = int(a * SR), int(d * SR), int(r * SR)
    e[:na] = np.linspace(0, 1, max(1, na))
    if nd:
        e[na:na + nd] = np.linspace(1, s, nd)[:max(0, n - na)]
        e[na + nd:] = s
    if nr:
        e[-nr:] *= np.linspace(1, 0, nr)[:n]
    return e


def osc(f, d, kind="sine"):
    t = t_(d)
    ph = 2 * np.pi * (f if np.ndim(f) else f * t) * (1 if np.ndim(f) else 1)
    if np.ndim(f):
        ph = 2 * np.pi * np.cumsum(f) / SR
    if kind == "sine":
        return np.sin(ph)
    if kind == "square":       # dilunakkan (low-pass) agar tidak ada aliasing "kresek"
        return lp(np.sign(np.sin(ph)) * 0.6, 12)
    if kind == "tri":
        return 2 / np.pi * np.arcsin(np.sin(ph))
    if kind == "saw":
        return lp(2 * ((ph / (2 * np.pi)) % 1) - 1, 12)
    return np.sin(ph)


def noise(d):
    return rng.uniform(-1, 1, int(SR * d))


def lp(x, k):
    """Low-pass sederhana (moving average k sampel)."""
    k = max(1, int(k))
    return np.convolve(x, np.ones(k) / k, mode="same")


def hp(x, k):
    return x - lp(x, k)


def sweep(f0, f1, d):
    return np.linspace(f0, f1, int(SR * d))


def norm(x, peak=0.8):
    m = np.max(np.abs(x)) or 1
    return x / m * peak


def pad(x, d):
    out = np.zeros(int(SR * d))
    out[:len(x)] = x[:len(out)]
    return out


# ---------------------------------------------------------------- efek suara
def s_chop():
    n = noise(0.18)
    thud = osc(sweep(180, 70, 0.18), 0.18, "sine") * env(int(SR * 0.18), 0.002, 0.15, 0, 0.02)
    crack = lp(n, 6) * env(len(n), 0.001, 0.05, 0.0, 0.02)
    return norm(thud * 0.9 + crack * 0.8)


def s_splash():
    n = hp(noise(0.5), 12) * env(int(SR * 0.5), 0.01, 0.4, 0.0, 0.1)
    bub = osc(sweep(400, 900, 0.12), 0.12, "sine") * env(int(SR * 0.12), 0.002, 0.1, 0, 0.02)
    return norm(n * 0.6 + pad(bub, 0.5) * 0.5)


def s_rustle():
    n = hp(lp(noise(0.35), 3), 30) * (env(int(SR * 0.35), 0.03, 0.3, 0.0, 0.05))
    return norm(n * (0.6 + 0.4 * np.sin(t_(0.35) * 60)))


def s_spark():
    a = osc(2400, 0.06, "square") * env(int(SR * 0.06), 0.001, 0.05, 0, 0.01)
    b = noise(0.08) * env(int(SR * 0.08), 0.001, 0.06, 0, 0.01)
    return norm(pad(a, 0.1) * 0.5 + pad(b, 0.1) * 0.6)


def s_pickup():
    a = osc(660, 0.08, "tri") * env(int(SR * 0.08), 0.002, 0.07, 0, 0.01)
    b = osc(990, 0.12, "tri") * env(int(SR * 0.12), 0.002, 0.1, 0, 0.02)
    return norm(np.concatenate([a, b]) * 0.8)


def s_deliver():
    a = osc(sweep(300, 200, 0.12), 0.12, "sine") * env(int(SR * 0.12), 0.002, 0.1, 0, 0.02)
    n = lp(noise(0.12), 8) * env(int(SR * 0.12), 0.001, 0.08, 0, 0.02)
    return norm(a * 0.8 + n * 0.5)


def s_ignite():
    n = lp(noise(0.9), 10) * env(int(SR * 0.9), 0.15, 0.6, 0.2, 0.2)
    w = osc(sweep(120, 380, 0.9), 0.9, "saw") * env(int(SR * 0.9), 0.2, 0.6, 0.15, 0.2) * 0.25
    return norm(n * 0.7 + w)


def s_sabotage():
    n = hp(noise(0.7), 6) * env(int(SR * 0.7), 0.02, 0.6, 0.0, 0.1)
    d = osc(sweep(220, 60, 0.7), 0.7, "saw") * env(int(SR * 0.7), 0.01, 0.6, 0, 0.1) * 0.35
    return norm(n * 0.5 + d)


def s_kill():
    g = osc(sweep(140, 45, 0.55), 0.55, "saw") * env(int(SR * 0.55), 0.01, 0.5, 0.1, 0.1)
    g = lp(g, 3)
    n = hp(noise(0.25), 5) * env(int(SR * 0.25), 0.001, 0.2, 0, 0.03)
    return norm(g * 0.9 + pad(n, 0.55) * 0.6)


def s_death():
    a = osc(sweep(440, 110, 0.7), 0.7, "tri") * env(int(SR * 0.7), 0.01, 0.6, 0, 0.1)
    return norm(a)


def s_jump():
    return norm(osc(sweep(260, 520, 0.14), 0.14, "square") * env(int(SR * 0.14), 0.002, 0.12, 0, 0.02) * 0.5)


def s_click():
    return norm(osc(900, 0.04, "square") * env(int(SR * 0.04), 0.001, 0.03, 0, 0.01) * 0.5, 0.5)


def s_popup():
    a = osc(523, 0.1, "tri") * env(int(SR * 0.1), 0.003, 0.09, 0, 0.01)
    b = osc(784, 0.18, "tri") * env(int(SR * 0.18), 0.003, 0.16, 0, 0.03)
    return norm(np.concatenate([a, b]), 0.6)


def s_vote():
    a = osc(330, 0.12, "square") * env(int(SR * 0.12), 0.002, 0.1, 0, 0.02) * 0.5
    b = osc(247, 0.2, "square") * env(int(SR * 0.2), 0.002, 0.18, 0, 0.03) * 0.5
    return norm(np.concatenate([a, b]), 0.6)


def s_reward():
    out = []
    for f in (523, 659, 784, 1047):
        out.append(osc(f, 0.1, "tri") * env(int(SR * 0.1), 0.002, 0.09, 0, 0.01))
    return norm(np.concatenate(out), 0.65)


def s_dawn():
    out = []
    for f, d in ((392, 0.18), (523, 0.18), (659, 0.18), (784, 0.5)):
        out.append(osc(f, d, "tri") * env(int(SR * d), 0.005, d * 0.8, 0.0, 0.05))
    return norm(np.concatenate(out), 0.65)


def s_night():
    a = osc(110, 1.4, "sine") * env(int(SR * 1.4), 0.05, 1.3, 0.0, 0.2)
    b = osc(165, 1.4, "sine") * env(int(SR * 1.4), 0.05, 1.3, 0.0, 0.2) * 0.5
    return norm(a + b, 0.7)


def s_win():
    out = []
    for f, d in ((523, 0.15), (659, 0.15), (784, 0.15), (1047, 0.55)):
        out.append(osc(f, d, "square") * env(int(SR * d), 0.003, d * 0.8, 0.1, 0.05) * 0.5)
    return norm(np.concatenate(out), 0.65)


def s_lose():
    out = []
    for f, d in ((392, 0.25), (330, 0.25), (262, 0.7)):
        out.append(osc(f, d, "tri") * env(int(SR * d), 0.005, d * 0.9, 0.0, 0.1))
    return norm(np.concatenate(out), 0.65)


def s_ability():
    return norm(osc(sweep(500, 1200, 0.2), 0.2, "sine") * env(int(SR * 0.2), 0.005, 0.18, 0, 0.03), 0.6)


SFX = {"chop": s_chop, "splash": s_splash, "rustle": s_rustle, "spark": s_spark, "pickup": s_pickup,
       "deliver": s_deliver, "ignite": s_ignite, "sabotage": s_sabotage, "kill": s_kill, "death": s_death,
       "jump": s_jump, "click": s_click, "popup": s_popup, "vote": s_vote, "reward": s_reward, "dawn": s_dawn,
       "night": s_night, "win": s_win, "lose": s_lose, "ability": s_ability}


# ---------------------------------------------------------------- musik (loop mulus)
def note(f, d, kind="tri", a=0.01, vol=1.0):
    n = int(SR * d)
    return osc(f, d, kind) * env(n, a, d * 0.9, 0.0, min(0.08, d * 0.3)) * vol


def place(buf, x, start):
    i = int(SR * start)
    j = min(len(buf), i + len(x))
    buf[i:j] += x[:j - i]


def midi(m):
    return 440.0 * 2 ** ((m - 69) / 12.0)


def music_day():
    bpm, bars = 84, 8
    beat = 60.0 / bpm
    dur = bars * 4 * beat
    buf = np.zeros(int(SR * dur) + SR)
    # akor: C  Am  F  G  (tiap 2 bar), arpeggio lembut + pad
    chords = [(60, 64, 67), (57, 60, 64), (53, 57, 60), (55, 59, 62)]
    for ci, ch in enumerate(chords):
        t0 = ci * 8 * beat
        for k, m in enumerate(ch):
            place(buf, note(midi(m - 12), 8 * beat, "sine", 0.3, 0.12), t0)
        for i in range(16):
            m = ch[i % 3] + (12 if i % 4 == 3 else 0)
            place(buf, note(midi(m + 12), beat * 0.5, "tri", 0.005, 0.18), t0 + i * beat * 0.5)
    mel = [(76, 2), (79, 1), (77, 1), (76, 2), (72, 2), (74, 2), (72, 1), (69, 1), (72, 4), (77, 2), (76, 1), (74, 1),
           (72, 2), (69, 2), (71, 2), (74, 2), (79, 4), (74, 4)]
    t = 0.0
    for m, b in mel:
        place(buf, note(midi(m), b * beat * 0.9, "square", 0.01, 0.07), t)
        t += b * beat
        if t >= dur:
            break
    return buf[:int(SR * dur)]


def music_night():
    bpm, bars = 66, 8
    beat = 60.0 / bpm
    dur = bars * 4 * beat
    buf = np.zeros(int(SR * dur) + SR)
    roots = [45, 41, 43, 40]                                    # A F G E (rendah, murung)
    for ci, r in enumerate(roots):
        t0 = ci * 8 * beat
        place(buf, note(midi(r), 8 * beat, "sine", 0.6, 0.3), t0)
        place(buf, note(midi(r + 7), 8 * beat, "sine", 0.8, 0.12), t0)
        for i in range(4):                                       # denyut jantung pelan
            place(buf, note(midi(r - 12), beat * 0.4, "sine", 0.01, 0.35), t0 + i * 2 * beat)
    mel = [(69, 3), (0, 1), (72, 2), (71, 2), (0, 2), (64, 4), (0, 4), (65, 3), (0, 1), (69, 2), (68, 2), (0, 2),
           (64, 6), (0, 2), (67, 2), (64, 2), (62, 4), (0, 4), (64, 8)]
    t = 0.0
    for m, b in mel:
        if m:
            place(buf, note(midi(m), b * beat * 0.9, "tri", 0.15, 0.10), t)
        t += b * beat
        if t >= dur:
            break
    wind = lp(noise(dur), 40) * 0.05                             # desir angin
    wind *= (0.6 + 0.4 * np.sin(t_(dur) * 0.7))
    buf[:len(wind)] += wind
    return buf[:int(SR * dur)]


MUSIC = {"day": music_day, "night": music_night}


def finish(x, peak, loop=False):
    """Soft-limit (tanh) lalu normalisasi ke `peak`; musik diberi fade 30 ms di tepi agar loop tidak berdetak."""
    x = np.tanh(1.6 * x / (np.max(np.abs(x)) or 1)) 
    x = x - np.mean(x)                                           # buang offset DC
    if loop:
        n = int(0.03 * SR)
        x[:n] *= np.linspace(0, 1, n)
        x[-n:] *= np.linspace(1, 0, n)
    return norm(x, peak)


def write_ogg(name, x, peak=0.85, loop=False):
    x = np.clip(finish(x, peak, loop), -1, 1)
    pcm = (x * 32767).astype(np.int16)
    with tempfile.TemporaryDirectory() as d:
        wav = os.path.join(d, name + ".wav")
        with wave.open(wav, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes(pcm.tobytes())
        dst = os.path.join(OUT, name + ".ogg")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", wav, "-c:a", "libvorbis", "-q:a", "5", dst], check=True)
    os.makedirs(WEB_OUT, exist_ok=True)               # salinan untuk versi web (diputar lewat HTML5 Audio dari static/)
    with open(dst, "rb") as src, open(os.path.join(WEB_OUT, name + ".ogg"), "wb") as out:
        out.write(src.read())
    return dst


def main():
    os.makedirs(OUT, exist_ok=True)
    total = 0
    for name, fn in SFX.items():
        total += os.path.getsize(write_ogg(name, fn(), 0.8))
    for name, fn in MUSIC.items():
        total += os.path.getsize(write_ogg("music_" + name, fn(), 0.55, loop=True))
    print("selesai: %d file di %s (%.0f KB)" % (len(SFX) + len(MUSIC), OUT, total / 1024))


if __name__ == "__main__":
    main()

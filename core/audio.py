"""
Suara & musik latar. Semua aman dipanggil walau mixer/file tidak ada (jadi no-op).
File ada di assets/audio/ (dibuat tools/gen_audio.py; boleh diganti suara lain dengan nama sama, OGG/WAV).

Pengaturan (disimpan di localStorage lewat web_bridge.pref_*): vol_music, vol_sfx (0-10), mute (0/1).
"""
import base64
import os
import time

import pygame

from . import web_bridge

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FOLDER = os.path.join(ROOT, "assets", "audio")
MIN_GAP = 0.06                      # jeda minimum untuk efek yang sama (cegah numpuk)
MUSIC_SCALE = 0.55                  # musik dibuat lebih pelan dari efek


def _find(name):
    for ext in (".ogg", ".wav"):
        p = os.path.join(FOLDER, name + ext)
        if os.path.exists(p):
            return p
    return None


class Audio:
    def __init__(self):
        self.ok = False
        self.web = False
        self._sent = set()
        self.vol_music = 6
        self.vol_sfx = 8
        self.mute = False
        self._snd = {}
        self._last = {}
        self._track = None

    def init(self):
        """Panggil sekali di awal. Mengambil pengaturan tersimpan."""
        try:
            self.vol_music = max(0, min(10, int(web_bridge.pref_get("vol_music", 6))))
            self.vol_sfx = max(0, min(10, int(web_bridge.pref_get("vol_sfx", 8))))
            self.mute = str(web_bridge.pref_get("mute", "0")) == "1"
        except Exception:
            pass
        if web_bridge.IS_WEB:
            # Versi web: suara lewat HTML5 Audio (game_bridge.js). pygame.mixer di pygbag memakai ScriptProcessorNode
            # di thread utama -> kresek saat frame berat, jadi dimatikan.
            try:
                pygame.mixer.quit()
            except Exception:
                pass
            self.web = True
            self.ok = True
            self._apply()
            return
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init(44100, -16, 2, 2048)       # buffer besar: mencegah suara putus-putus
            self.ok = bool(pygame.mixer.get_init())
        except Exception as e:
            web_bridge.log("audio: mixer tidak tersedia:", e)
            self.ok = False
        self._apply()

    # ------------------------------------------------------------ pengaturan
    def _web_load(self, name):
        """Versi web: kirim file audio dari paket game ke JS (Blob). True bila terkirim."""
        if name in self._sent:
            return True
        p = _find(name)
        if not p:
            web_bridge.log("audio: file tidak ada:", name)
            self._sent.add(name)
            return False
        try:
            with open(p, "rb") as f:
                web_bridge.js_call("cabhikAudioLoad", name, base64.b64encode(f.read()).decode("ascii"))
            self._sent.add(name)
            return True
        except Exception as e:
            web_bridge.log("audio: gagal membaca", name, e)
            self._sent.add(name)
            return False

    def _apply(self):
        if not self.ok:
            return
        if self.web:
            web_bridge.js_call("cabhikAudioVol", self.vol_music / 10.0 * MUSIC_SCALE, self.vol_sfx / 10.0, self.mute)
            return
        try:
            pygame.mixer.music.set_volume(0.0 if self.mute else self.vol_music / 10.0 * MUSIC_SCALE)
        except Exception:
            pass

    def set_music(self, v):
        self.vol_music = max(0, min(10, v))
        web_bridge.pref_set("vol_music", self.vol_music)
        self._apply()

    def set_sfx(self, v):
        self.vol_sfx = max(0, min(10, v))
        web_bridge.pref_set("vol_sfx", self.vol_sfx)

    def toggle_mute(self):
        self.mute = not self.mute
        web_bridge.pref_set("mute", "1" if self.mute else "0")
        self._apply()
        return self.mute

    # ------------------------------------------------------------ pemutaran
    def play(self, name, volume=1.0):
        if not self.ok or self.mute or self.vol_sfx <= 0:
            return
        now = time.time()
        if now - self._last.get(name, 0.0) < MIN_GAP:
            return
        self._last[name] = now
        if self.web:
            self._web_load(name)
            web_bridge.js_call("cabhikSfx", name, float(volume))
            return
        snd = self._snd.get(name)
        if snd is None and name not in self._snd:
            p = _find(name)
            try:
                snd = pygame.mixer.Sound(p) if p else None
            except Exception as e:
                web_bridge.log("audio: gagal memuat", name, e)
                snd = None
            self._snd[name] = snd
        if snd:
            try:
                snd.set_volume(max(0.0, min(1.0, self.vol_sfx / 10.0 * volume)))
                snd.play()
            except Exception:
                pass

    def music(self, name):
        """Mainkan lagu latar `name` (loop). Pergantian lagu memudar halus. None = berhenti."""
        if not self.ok or name == self._track:
            return
        self._track = name
        if self.web:
            if name:
                self._web_load("music_" + name)
            web_bridge.js_call("cabhikAudioMusic", name or "")
            return
        try:
            if name is None:
                pygame.mixer.music.fadeout(600)
                return
            p = _find("music_" + name)
            if not p:
                return
            pygame.mixer.music.load(p)
            pygame.mixer.music.play(-1, fade_ms=800)
            self._apply()
        except Exception as e:
            web_bridge.log("audio: musik gagal:", e)


AUDIO = Audio()

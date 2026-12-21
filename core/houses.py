"""
Pembagian rumah pemain.

Tiap pemain mendapat satu rumah (nomor 1..10 sesuai folder House1..House_10 di peta desa).
Pembagian diacak tapi DETERMINISTIK dari kode room + daftar id pemain, jadi semua klien
menghasilkan pembagian yang sama persis tanpa perlu mengirim data tambahan lewat jaringan.

Aturan masuk: pemain hanya boleh masuk rumahnya sendiri, dan hanya selama ia masih hidup.
Rumah tanpa penghuni (pemain kurang dari 10) atau yang penghuninya sudah mati tidak bisa dimasuki.
"""
import random

MAX_HOUSES = 10
NIGHT_SHELTER_SECONDS = 40      # malam: total detik boleh bersembunyi di rumah (dihitung setelah serangan dibuka)


class NightShelter:
    """Batas bersembunyi di rumah tiap malam (tanpa pygame, bisa dites).

    Waktu hanya berkurang saat aku di dalam rumah DAN serangan sudah dibuka (`counting`). Bila habis, aku harus
    keluar dan pintu rumahku terkunci sampai pagi -- jadi warga tidak bisa aman seharian di rumah."""

    def __init__(self, limit=NIGHT_SHELTER_SECONDS):
        self.limit = float(limit)
        self.cycle = None
        self.used = 0.0
        self.expired = False

    def update(self, night, cycle, inside, counting, dt):
        """Panggil tiap frame. Return True SEKALI saat waktunya baru saja habis (aku harus dikeluarkan)."""
        if not night:
            self.cycle, self.used, self.expired = None, 0.0, False
            return False
        if cycle != self.cycle:                      # malam baru: jatah penuh lagi
            self.cycle, self.used, self.expired = cycle, 0.0, False
        if inside and counting and not self.expired:
            self.used += dt
            if self.used >= self.limit:
                self.expired = True
                return True
        return False

    def left(self):
        return max(0.0, self.limit - self.used)

    def locked(self):
        """Pintu rumahku terkunci (jatah malam ini habis)."""
        return self.expired


class HouseRegistry:
    def __init__(self, room_code, user_ids, n_houses=MAX_HOUSES):
        ids = sorted(str(u) for u in user_ids)
        numbers = list(range(1, n_houses + 1))
        random.Random(f"cabhik-houses:{room_code}").shuffle(numbers)
        self.owner_house = dict(zip(ids, numbers))       # user_id -> nomor rumah
        self.house_owner = {h: u for u, h in self.owner_house.items()}
        self.dead = set()                                # user_id yang sudah mati

    def house_of(self, user_id):
        return self.owner_house.get(str(user_id))

    def kill(self, user_id):
        """Panggil dari logika game saat pemain mati (mis. diterkam Cindaku)."""
        self.dead.add(str(user_id))

    def revive(self, user_id):
        self.dead.discard(str(user_id))

    def is_alive(self, user_id):
        return str(user_id) not in self.dead

    def can_enter(self, user_id, house_no):
        """(boleh, alasan). Alasan dipakai untuk pesan ke pemain."""
        owner = self.house_owner.get(house_no)
        if owner is None:
            return False, "Rumah ini kosong."
        if owner != str(user_id):
            return False, "Ini bukan rumahmu."
        if not self.is_alive(user_id):
            return False, "Kamu sudah tidak bisa pulang."
        return True, ""
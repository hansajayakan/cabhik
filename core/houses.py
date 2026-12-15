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
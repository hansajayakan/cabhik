# CABHIK - Kartu Hantu Nusantara

Game Werewolf RPG 2D top-down (Pygame + Supabase Realtime), jalan di desktop dan di browser (pygbag), termasuk HP.

## Menjalankan di laptop
Butuh Python 3 (diuji dengan Python 3.14 di Windows) dan koneksi internet (login dan multiplayer memakai Supabase).
Buka terminal di folder `CABHIK`, lalu siapkan sekali saja:
```
python -m venv env
env\Scripts\activate
pip install -r requirements.txt
```
Di macOS/Linux, ganti baris kedua dengan `source env/bin/activate`.

**Versi browser (untuk bermain bersama):**
```
python -m pygbag --template templates/cabhik.tmpl .
```
Tunggu sampai server berjalan, lalu buka `http://localhost:8000` di Chrome.

**Versi desktop (untuk melihat tampilan dan menu):** `python main.py`.
Lobby di versi desktop hanya simulasi di satu komputer, jadi tidak bisa bermain dengan laptop lain. Shop dan teman juga hanya aktif di versi browser.

Permainan baru bisa dimulai dengan **minimal 6 pemain**. Untuk mencoba dengan lebih sedikit pemain, ubah `TEST_MODE` menjadi `True` di `core/roles.py`.

## Kontrol
| Aksi | PC | HP |
|---|---|---|
| Gerak | WASD / panah | joystick (sentuh separuh kiri layar) |
| Lompat | Spasi | tombol Lompat |
| Kemampuan / voting | E | tombol E |
| Kerja quest (tahan) | F | tombol Kerja |
| Info api unggun | I | tombol i (dekat api unggun) |
| Quest bar buka/tutup | Q | tombol Q |
| Chat | Enter | tombol Chat |
| Minimap | M | - |
Uji kontrol sentuh di PC: tekan F8.

## Peta
Host memilih peta saat **Create Room** (pratinjau tampil di dialog). Daftar peta ada di `core/maps.py`:
- **Desa Cindaku**: `assets/maps/Cindaku_Village.tmx`
- **Desa Tepi Sungai**: `assets/maps/Riverside_Village.tmx`

Dalam rumah memakai satu peta untuk semua (`House1.5.tmx`). Menambah peta: lihat petunjuk di `core/maps.py`, lalu jalankan
`python tools/gen_quest_points.py <id>` dan `python tools/gen_map_previews.py`. Cek semua peta: `python tests/test_maps.py`.

## Quest malam
Saat malam semua non-Cindaku mendapat quest utama (bagian api unggun tim) dan quest sampingan (hadiah pribadi).
Logika: `core/quests.py`, tampilan: `core/quest_ui.py`, titik: `assets/maps/quest_points.json`.
Tes logika: `python tests/test_quests.py`.

## Build web (HP + PC)
1. Folder proyek sebaiknya bernama `CABHIK` (pygbag memakai nama folder untuk nama paket dan memilih `templates/cabhik.tmpl`).
2. `pip install pygbag`, lalu dari folder induk: `pygbag --build CABHIK`
3. Hasil di `CABHIK/build/web`. Unggah folder itu ke hosting statis (GitHub Pages / Netlify / Cloudflare Pages).
4. Buka URL-nya di Chrome HP, lalu menu > "Tambahkan ke layar utama". Posisikan HP landscape.

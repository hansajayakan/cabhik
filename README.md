# CABHIK - Kartu Hantu Nusantara

Game Werewolf RPG 2D top-down (Pygame + Supabase Realtime), jalan di desktop dan di browser (pygbag), termasuk HP.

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

## Quest malam
Saat malam semua non-Cindaku mendapat quest utama (bagian api unggun tim) dan quest sampingan (hadiah pribadi).
Logika: `core/quests.py`, tampilan: `core/quest_ui.py`, titik: `assets/maps/quest_points.json`.
Tes logika: `python tests/test_quests.py`.

## Build web (HP + PC)
1. Folder proyek sebaiknya bernama `CABHIK` (pygbag memakai nama folder untuk nama paket dan memilih `templates/cabhik.tmpl`).
2. `pip install pygbag`, lalu dari folder induk: `pygbag --build CABHIK`
3. Hasil di `CABHIK/build/web`. Unggah folder itu ke hosting statis (GitHub Pages / Netlify / Cloudflare Pages).
4. Buka URL-nya di Chrome HP, lalu menu > "Tambahkan ke layar utama". Posisikan HP landscape.

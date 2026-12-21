# CABHIK – Ringkasan Proyek (bahan proposal)

Dokumen ini berisi fakta tentang proyek CABHIK sesuai kondisinya per 21 Desember 2026. Isinya bisa langsung diolah menjadi bagian-bagian proposal. Bagian yang belum diketahui (tim, jadwal, anggaran, dan sebagainya) ada di bagian terakhir, **"Yang perlu dilengkapi"**.

---

## 1. Gambaran singkat

**CABHIK** adalah game multipemain *social deduction* bergaya **Werewolf**. Bentuknya RPG 2D *top-down* dengan grafis *pixel art* dan bertema legenda Nusantara.

Ceritanya, para pemain adalah warga sebuah desa. Di antara mereka ada **Cindaku** (manusia harimau jadi-jadian) yang menyamar sebagai warga biasa. Warga harus menemukan dan mengusir Cindaku lewat diskusi dan voting. Sementara itu, Cindaku berburu warga satu per satu di malam hari.

Bedanya dengan Werewolf versi kartu atau obrolan: di CABHIK pemain **berjalan bebas di peta desa**. Malam hari berlangsung dalam kegelapan dengan jarak pandang terbatas. Cindaku harus benar-benar mengejar korbannya, dan warga bisa bersembunyi di rumah atau bekerja sama menyalakan api unggun.

- **Jumlah pemain:** 6–10 orang per room.
- **Platform:** browser di PC maupun HP (Android/iOS), tanpa instalasi. Bisa juga ditambahkan ke layar utama HP seperti aplikasi.
- **Bahasa:** Indonesia.

---

## 2. Alur permainan

Satu game berjalan dalam siklus berikut sampai salah satu pihak menang:

```
Hari ke-1 (perkenalan, tanpa voting) → Malam ke-1 → Subuh
→ Hari ke-2 → Voting → Malam ke-2 → Subuh → Hari ke-3 → ...
```

| Fase | Lama | Yang terjadi |
|---|---|---|
| **Siang** | 2 menit | Pemain berkeliling desa dan berdiskusi lewat chat. Pemain bisa mengusulkan "percepat"; kalau disetujui lebih dari separuh pemain, fase langsung lanjut. |
| **Voting** | 30 detik | Setiap pemain hidup memilih satu orang untuk dikeluarkan dari desa. Seseorang baru tersingkir kalau mendapat **lebih dari 50%** suara. Kalau seri atau kurang dari separuh, tidak ada yang keluar. |
| **Malam** | 2 menit | Desa gelap dan pandangan terbatas. Pemain otomatis masuk ke rumahnya, lalu boleh keluar. Peran khusus memakai kemampuannya. Warga mengerjakan quest api unggun. |
| **Subuh** | – | Korban malam diumumkan. |

**Kondisi menang**
- **Warga menang** kalau semua Cindaku sudah tersingkir.
- **Cindaku menang** kalau jumlah Cindaku sama dengan atau lebih banyak dari warga yang masih hidup.

Pemain yang tewas menjadi **hantu**. Hantu tetap bisa melayang dan menonton, tapi hanya terlihat oleh sesama hantu. Chat hantu juga hanya terbaca oleh sesama hantu.

---

## 3. Peran

| Peran | Pihak | Kemampuan |
|---|---|---|
| **Cindaku** (Werewolf) | Cindaku | Menerkam satu warga di malam hari dengan mengejarnya di peta. Satu terkaman per malam untuk seluruh tim Cindaku. Pandangannya di malam hari lebih luas, dan ia bisa menyabotase api unggun. Ada 1 Cindaku per game, atau 2 kalau pemain ≥ 9. |
| **Warga Kampung** | Warga | Tidak punya kemampuan khusus. Berperan lewat diskusi, voting, dan quest. |
| **Hansip** (Bodyguard) | Warga | Di awal malam memilih satu orang untuk dilindungi sampai pagi. |
| **Dukun** (Seer) | Warga | Setiap malam boleh mengetahui peran satu pemain. |
| **Pemburu** (Hunter) | Warga | Menembak satu pemain per malam dengan mendekatinya di peta. |
| **Kepala Desa** (Mayor) | Warga | Sekali per game boleh **menolak** hasil voting untuk menyelamatkan orang yang akan dikeluarkan. |

Host room bisa mengatur peran mana saja yang dipakai. Peran pemain dirahasiakan; di layar semua karakter terlihat seperti warga biasa.

---

## 4. Fitur utama

### Dalam game
- **Peta desa** dengan 10 rumah. Setiap pemain punya rumah sendiri, dan rumah adalah tempat aman di malam hari.
- **Siklus siang–malam** dengan efek gelap, jarak pandang terbatas, dan nama pemain yang disembunyikan di malam hari.
- **Quest malam (kerja sama warga):**
  - *Quest utama, api unggun bersama:* warga mengumpulkan bahan (kayu, ranting, air, jerami, batu api) dari berbagai titik di peta lalu menyetorkannya. Makin besar api, makin luas pandangan semua warga. Api terbawa ke malam berikutnya tapi meredup.
  - *Quest sampingan pribadi:* hadiahnya antara lain perisai, lari lebih cepat, lentera, sulit terlihat Cindaku, peta titik quest, dan lompatan tinggi.
  - *Sabotase:* Cindaku bisa merusak api unggun (terbatas per malam).
- **Chat** di siang hari dan saat voting.
- **Minimap**, efek suara, dan musik siang/malam.
- **Kontrol PC dan HP:** keyboard di PC; joystick dan tombol sentuh di HP.

### Di luar game
- **Akun pemain:** daftar dan login.
- **Lobby multipemain:** daftar room, buat room, ruang tunggu dengan status siap, dan pengaturan peran oleh host.
- **XP & level:** hadiah di akhir game dihitung dari hasil (menang/kalah) dan kontribusi (bahan yang disetor, quest, sabotase, korban).
- **Koin & Shop:** koin dari bermain dipakai untuk membeli **skin** (pakaian alternatif) tiap peran.
- **Social:** cari pemain, kirim dan terima permintaan pertemanan, notifikasi.
- **Ketahanan koneksi:** pemain bisa masuk kembali ke game yang sedang berjalan. Kalau pemain yang mengatur jalannya game (host) terputus, pemain lain otomatis menggantikannya tanpa menghentikan game.

---

## 5. Teknologi

| Bagian | Teknologi |
|---|---|
| Bahasa & engine | **Python** dengan **Pygame (pygame-ce)** |
| Versi web | **pygbag**: menjalankan game Python di browser lewat WebAssembly |
| Peta | Dibuat di editor **Tiled** (.tmx), dibaca dengan PyTMX |
| Server / backend | **Supabase**: Auth (akun), Realtime (lobby dan sinkronisasi game), database PostgreSQL dengan fungsi SQL (XP, koin, shop, teman) |
| Hosting | Hosting statis (GitHub Pages / Netlify / Cloudflare Pages) |
| Audio | Efek suara dan musik dibuat sendiri lewat sintesis kode (bebas lisensi) |

**Cara kerja multipemain (ringkas):** salah satu pemain (host) menjadi "juru acara" yang menjalankan jam dan aturan game. Host menyiarkan keadaan game ke semua pemain setiap detik. Pemain lain hanya mengirim aksinya, misalnya voting atau kemampuan malam. Data yang perlu dijaga dari kecurangan (XP, koin, pembelian skin) diputuskan di server, bukan di perangkat pemain.

**Pengujian:** aturan inti (voting, quest, XP, shop, peran) punya tes otomatis.

---

## 6. Status pengembangan

- Pengembangan dimulai **8 Desember 2026**.
- Saat ini game **sudah bisa dimainkan penuh dari awal sampai akhir** di browser PC dan HP: akun, lobby, game, XP, koin, shop, dan teman.
- Masih dalam **tahap uji coba**. Batas minimal pemain saat ini diturunkan untuk keperluan tes dan akan dikembalikan ke 6 sebelum rilis.

### Rencana pengembangan berikutnya
1. **Keseimbangan malam hari:** saat ini bersembunyi di rumah 100% aman, sehingga warga bisa menghindari Cindaku sepenuhnya. Rencananya ditambah konsekuensi, misalnya kalau api unggun gagal dinyalakan, rumah tidak lagi sepenuhnya aman.
2. **Keseimbangan peran Pemburu:** saat ini Pemburu tidak menanggung risiko kalau salah tembak.
3. Kembalikan batas minimal 6 pemain dan lakukan uji coba dengan pemain sungguhan sebelum rilis.

---

## 7. Yang perlu dilengkapi (belum ada di dokumen ini)

Informasi berikut tidak tercatat di proyek, jadi perlu ditanyakan atau ditentukan sendiri:

- Nama tim, anggota, dan pembagian peran
- Tujuan proposal (tugas kuliah, lomba, pendanaan, dan sebagainya) serta pihak penerimanya
- Latar belakang dan masalah yang ingin dijawab (misalnya pengenalan legenda Nusantara lewat game, atau game sosial berbahasa Indonesia)
- Target pengguna
- Jadwal dan target rilis
- Anggaran, jika diperlukan (misalnya biaya server Supabase atau hosting)
- Link demo dan tangkapan layar game

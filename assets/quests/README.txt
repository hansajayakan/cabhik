Ikon item quest (opsional). Taruh PNG di folder ini untuk MENGGANTI ikon bawaan yang digambar lewat kode.
Nama file = jenis item, ukuran bebas (disesuaikan otomatis; disarankan 24x24 atau 32x32, latar transparan):

  wood.png      kayu / pohon        twig.png     ranting          water.png    air / sumur
  straw.png     jerami              flint.png    batu api         herb.png     herbal
  amulet.png    jimat               lantern.png  lentera          mappiece.png pecahan peta
  pouch.png     kantong             bonfire.png  (ikon api unggun)

Api unggun di dunia memakai assets/maps/tilesets/Bonfire_02-Sheet.png (dasar) dan Fire_01-Sheet.png (api).
Titik quest: assets/maps/quest_points.json (koordinat px dunia, bebas Anda geser), atau buat object layer
bernama "Quest" di Tiled (nama tiap objek = jenis titik, mis. "wood"); bila layer itu ada, JSON diabaikan.
Buat ulang titik otomatis: python tools/gen_quest_points.py

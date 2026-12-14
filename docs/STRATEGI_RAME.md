# Strategi Rame — Rosa / Rahasia Dunia

Dokumen usulan, 14 Desember 2026. Isinya strategi pertumbuhan berdasarkan data
channel sendiri. Dokumen ini **tidak mengubah** workflow, config, atau jadwal
produksi yang sedang jalan; perubahan pipeline di bagian akhir berstatus usulan
dan baru diterapkan setelah Bos menyetujui.

## Data pendukung (14 Des 2026)

- YouTube @rahasiaduniaxyz: 22 video panjang, view tertinggi 102
  ("Rahasia Langit dan Luar Angkasa"), berikutnya 95, 86, 75, 65.
- 43 Shorts, view tertinggi 1.501 — sekitar 15x video panjang terbaik.
- 5 Short teratas semuanya antariksa/laut/alam berskala besar:
  pohon satu sistem akar (1.501), oksigen dari laut (1.445),
  cincin Saturnus (1.431), Andromeda & Bima Sakti (1.426),
  wajah Bulan terkunci (1.382).
- Kesimpulan: Short adalah mesin penemuan penonton; video panjang adalah
  tempat penonton tinggal. Topik antariksa dan laut terbukti paling dicari
  penonton Rosa.

## Aturan hook Short (paling penting)

1. Dua detik pertama menentukan: kalimat paling aneh/mengejutkan ditaruh di
   depan, bukan pembukaan atau sapaan. Contoh pola: "Separuh oksigen yang
   kamu hirup bukan dari pohon." baru penjelasan.
2. Teks di layar 3-6 kata, sama dengan hook lisan, muncul sejak frame pertama.
3. Potong tepat sebelum jawaban lengkap bila Short menautkan video panjang:
   penonton yang penasaran pindah ke video panjang, bukan merasa sudah cukup.
4. Satu Short = satu fakta. Jangan menumpuk dua fakta dalam satu Short.
5. Akhir Short beri alasan lanjut: "Versi lengkapnya ada di video hari ini."
   Variasikan redaksinya agar tidak dianggap konten massal.
6. Suara tetap manusia (Charon, tempo natural), tanpa hook "jangan skip",
   tanpa suara robot cadangan. Kalau kuota suara habis, tunda, jangan ganti.

## Pemilihan topik

- Bobot topik diusulkan: antariksa ~40%, laut ~25%, tubuh manusia ~15%,
  alam/hutan ~10%, sisanya misteri/sejarah ~10%. Bobot ini mengikuti data,
  bukan selera; evaluasi ulang tiap bulan dari view Short per topik.
- Fakta harus bisa diringkas jadi satu kalimat mengejutkan. Kalau hook-nya
  tidak bisa ditulis dalam 12 kata, faktanya kurang kuat untuk Short.
- Video panjang mengambil tema yang Short-nya sudah terbukti ramai minggu
  sebelumnya (validasi dulu lewat Short, baru dibuat panjang).

## Judul dan thumbnail

- Judul video panjang: rasa penasaran spesifik, bukan umum. "Cincin Saturnus
  Setipis Kertas" mengalahkan "Fakta Antariksa".
- Thumbnail: satu objek besar, maksimal 3 kata, kontras tinggi, wajah/objek
  tidak tertutup teks. Variasikan komposisi antarvideo.
- Judul Short dan teks layar tidak boleh identik berurutan antarhari.

## Jadwal dan distribusi

- YouTube tetap: Short 06:43 & 19:43 WITA, video panjang 07:00 WITA.
- FB Page Rahasia dunia + IG @riplexyzrd mengikuti jadwal YouTube yang sama
  (mirror harian), bukan upload massal beruntun. Batch besar hanya untuk
  mengisi Page baru; setelah itu ritme harian agar video tidak saling
  kanibal dan tidak terlihat spam.
- Cross-promo: caption FB/IG menautkan YouTube; deskripsi/komentar pin
  YouTube menyebut FB/IG. Penonton lama adalah sumber pengikut baru
  termurah untuk Page yang masih kecil.
- Share ke grup FB relevan (fakta/misteri/antariksa) secukupnya, 2-3 grup,
  pakai akun pribadi dan ikut berdiskusi. Jangan spam link.

## Komentar

- Balas komentar pada 1 jam pertama setelah tayang; pin satu komentar
  pertanyaan yang memancing jawaban ("Menurut kalian, fakta mana yang paling
  nggak masuk akal?").
- Komentar adalah sinyal distribusi di YouTube, FB, dan IG sekaligus.

## Metrik dicek mingguan

| Metrik | Kenapa | Target arah |
| --- | --- | --- |
| View Short vs video panjang | Validasi topik | Short tetap 5-15x panjang |
| Retensi 2 detik pertama Short | Kualitas hook | Naik dari minggu ke minggu |
| CTR thumbnail video panjang | Kualitas judul/thumbnail | Naik; ganti pola bila stagnan |
| Komentar per video | Keterlibatan | Ada komentar pin yang dijawab |
| Pengikut/subscriber baru per platform | Konversi penonton lewat | Tumbuh tiap minggu |
| View per topik (antariksa/laut/dll) | Bobot topik | Sesuaikan bobot tiap bulan |

## Usulan perubahan pipeline (belum diterapkan)

1. `facts.json`: tambah field `topik` dan `hook` (kalimat pembuka 12 kata)
   pada tiap fakta, dan bobot pemilihan mengikuti distribusi topik di atas.
2. Pemilihan fakta Short memprioritaskan fakta ber-hook kuat; fakta tanpa
   hook ditulis ulang dulu sebelum masuk antrean.
3. Generator judul/thumbnail: batasi teks thumbnail maksimal 3 kata dan
   larang pola judul yang sama dua hari berurutan.
4. Laporan mingguan otomatis: view per topik + retensi awal Short, supaya
   bobot topik bisa disesuaikan dari data, bukan tebakan.
5. Caption FB/IG mirror menyertakan tautan YouTube dan pertanyaan pin.

Semua usulan di atas menunggu persetujuan Bos sebelum menyentuh config atau
workflow produksi.

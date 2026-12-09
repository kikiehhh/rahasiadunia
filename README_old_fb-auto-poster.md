# FB Auto-Poster (Rahasia dunia)

Setiap jadwal, aplikasi ini merakit **satu video asli 9:16 (~50–90 detik, kecepatan bicara natural tanpa di-speed up)** lalu mengunggahnya ke **Facebook Reels + Story** halaman **Rahasia dunia**, dan ke **YouTube Shorts** (video yang sama). Unggahan TikTok dan Instagram Reels bersifat opsional, dimatikan secara default, dan dilewati jika flag-nya belum aktif atau akunnya belum siap.

Gaya visual tetap sinematik: klip dengan grade gelap, hard cut, teks serif kapital di tengah, layar hitam pada punchline, lalu outro bicara yang singkat dan bidikan senyap dengan logo RAHASIA DUNIA. Isi episode kembali ke **fakta dunia yang menarik** (hewan, alam, luar angkasa, sejarah, tempat, tubuh manusia, dan sains), dalam nada yang sama dengan video gurita yang sudah tayang.

Narator default memakai **Gemini TTS** (suara prebuilt `Charon`, bahasa Indonesia) untuk semua video Rosa: satu aktor, satu jenis suara, dari hook sampai akhir dan dari video ke video. Gaya ucapan dikunci tetap (timbre, volume, nada, dan tempo tidak berubah antar take). Shorts sedikit lebih pelan (~12%): instruksi gaya Gemini plus tempo ringan per kalimat, tanpa memperpanjang jeda antar kalimat; video panjang tetap di tempo yang sudah disetujui. Naskah dipoles ke bahasa Indonesia lisan. Hook tidak memakai frasa *jangan skip* / *don't skip*. Jeda hanya di batas kalimat/klausa dan tetap pendek (~0,26 dtk antar kalimat, maksimal ~0,30 dtk), tanpa mempercepat ucapan, dan tanpa jeda di dalam frasa. Kalau kuota Gemini habis, episode **ditunda dan dicoba lagi** (kunci digilir, jeda backoff, take yang sudah jadi di-cache); tidak pindah ke suara/aktor lain di tengah video. Cadangan Microsoft Edge TTS `id-ID-ArdiNeural` hanya jika `ROSA_ALLOW_EDGE_TTS=1`, dan hanya untuk seluruh video yang belum mulai dengan Charon. Outro teks tetap hanya di Facebook/Instagram/TikTok. Ini bukan kloning suara orang sungguhan.

Musik latar wajib ada di setiap video, diambil dari folder tema (misalnya `music/ocean`, seperti `bavarian-seascape.mp3` pada video gurita). Trek boleh berbeda tiap episode, tetapi tidak boleh dirender tanpa musik. Jika berkas pilihan gagal, dipakai trek cadangan lokal. Campuran menormalisasi musik sekitar `-15` LUFS, menurunkannya sekitar `-11` dB di bawah narasi, lalu memakai sidechain yang lebih lembut plus lantai musik kering supaya bed tidak hilang di jeda atau di titik loop trek pendek. Suara tetap harus jelas, dan musik tetap kedengaran di sela maupun di bawah narasi.

Isi setiap episode:

- **4–8 klip Pixabay** yang cocok dengan narasi, digabung jadi satu video vertikal
- **Narasi bahasa Indonesia** yang jelas dan mengalir, menjelaskan satu fakta dengan sebab yang bisa dicek, bukan motivasi puitis
- **Teks di layar** (caption yang sinkron dengan narasi, plus logo singkat di akhir). Di Facebook, Instagram, dan TikTok, video ditutup **outro** singkat (jeda sama seperti isi):
  1. *Jika kalian belum mengikuti kami, mungkin ini akan jadi terakhir kita bertemu.*
  2. *Tapi jika kalian sudah mengikuti kami, selamat, anda sedang berkembang setiap saat.*
  Video YouTube (Shorts dan video panjang) **tidak** memakai outro ini, dan **tidak** memakai ajakan subscribe/like/komen di narasi, stiker, atau deskripsi.
- **Musik latar** (CC0, sesuai tema) yang selalu ada dan tetap kedengaran di sela narasi
- **Keterangan Facebook** memakai hook fakta tersebut; judul YouTube memakai hook yang sama plus `#Shorts`. Setiap Short dibuka hook rasa penasaran (teks besar di awal + narasi Ardi yang sama dari awal sampai akhir). Di Facebook, Instagram, dan TikTok ada ajakan singkat *follow, like, dan komen* plus stiker. Hook dibuat per fakta (LLM dengan cadangan templat) dan tidak boleh menambah klaim yang tidak ada di naskah.

Tema dipilih acak: **space**, **mystery** (sejarah dan tempat), **nature**, **ocean**, **tubuh**, dan **sains**. Klip Pixabay dipilih dari kata kunci khusus tiap fakta (yang paling spesifik dulu), supaya gambar sesuai narasi; fakta tanpa cukup footage yang cocok dilewati. Bank fakta ada di `facts.json`. Topik yang sudah tayang tidak diulang: `ocean-gurita`, `mystery-tentara-terakota`, dan `mystery-petra`. Jika narasi atau musik latar gagal terdengar di hasil mix, proses **dibatalkan** dan tidak ada unggahan. Fakta dan klip yang sudah dipakai tercatat di `posted.json` agar tidak diulang. Tiap hari WITA ada dua slot (pagi 05.00–15.59, malam 16.00–04.59 hari berikutnya). Jika slot itu sudah ada Reel yang sukses, unggahan berikutnya dilewati supaya jadwal GitHub yang telat atau cadangan tidak dobel-posting.

Jika unggahan YouTube gagal, unggahan Facebook yang sudah berhasil **tetap dihitung sukses** (job tetap hijau, peringatan tampil di ringkasan job). TikTok dan Instagram juga tidak boleh menggagalkan Facebook, YouTube, atau satu sama lain. Jika slot WITA yang sama sudah punya Reel Instagram yang sukses, unggahan Instagram berikutnya dilewati.

Jadwal di GitHub Actions (gratis, tanpa Grok):

- Poster: sekitar **06.43 WITA** dan **19.43 WITA** (cron lebih awal karena antrean GitHub, target terbit mendekati 07.00 dan 20.00 WITA)
- Laporan email harian: pukul **06.30 WITA** (22:30 UTC), ke `kiki.tanjung45@gmail.com`

---

## Yang perlu diisi di repositori

Di Settings → Secrets and variables → Actions:

Wajib untuk poster Facebook:

- `FB_PAGE_TOKEN` (secret) — token halaman
- `PIXABAY_API_KEY` (secret) — kunci API Pixabay
- `PAGE_ID` (variable) — `1541912895665344`

Untuk YouTube Shorts (dilewati jika kosong):

- `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN`

Untuk email laporan dan peringatan (dilewati jika kosong atau app password bukan 16 karakter):

- `GMAIL_USER` — `kiki.tanjung45@gmail.com`
- `GMAIL_APP_PASSWORD` — app password Gmail 16 karakter (bukan password biasa)

Opsional TikTok Content Posting API (tetap dilewati sampai flag-nya diaktifkan; kegagalan TikTok tidak membatalkan Facebook/YouTube):

- Secret: `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`, `TIKTOK_REFRESH_TOKEN`
- Variabel: `TIKTOK_ENABLED` (set `1` hanya setelah OAuth selesai dan unggahan TikTok memang ingin jalan), `TIKTOK_PRIVACY` (default `SELF_ONLY`), `TIKTOK_AUDITED` (set `1` hanya setelah aplikasi lolos audit Content Posting API)

Sebelum audit, TikTok hanya mengizinkan unggahan `SELF_ONLY` ke akun yang sedang Private. Jangan set `TIKTOK_AUDITED` atau `PUBLIC_TO_EVERYONE` sebelum audit lolos. Alur login, teks formulir review, dan langkah yang harus dilakukan pemilik akun ada di `TIKTOK_SETUP.md`. Tukar kode OAuth dengan `python tiktok_oauth.py exchange 'URL_CALLBACK'` (tanpa menampilkan token).

Opsional Instagram Reels (tetap dilewati sampai flag-nya diaktifkan; kegagalan Instagram tidak membatalkan Facebook/YouTube/TikTok):

- Variabel: `IG_ENABLED` (set `1` hanya setelah page token punya izin `instagram_basic` + `instagram_content_publish` dan akun IG bisa diakses), `IG_USER_ID` (wajib jika field `instagram_business_account` di halaman masih kosong, misalnya akun hanya tertaut lewat portofolio Business), `IG_VIDEO_URL` (opsional; URL publik yang bisa diunduh Instagram. Jika kosong, video diunggah lewat rupload resumable).
- Token yang dipakai tetap `FB_PAGE_TOKEN` (page token yang sama).
- Cek kesiapan tanpa unggah: `python ig_upload.py --check`
- Login ulang Facebook untuk menambah izin Instagram: `python ig_oauth.py url`, lalu `python ig_oauth.py exchange 'URL_CALLBACK'` (tanpa menampilkan token). Redirect yang dipakai sama dengan TikTok: `https://kikiehhh.github.io/callback/`

Jangan pernah menaruh token, kunci, atau app password di `config.json`, di README, atau di commit.

### Catatan YouTube (mode Testing)

Aplikasi Google masih di mode Testing, jadi **refresh token biasanya kedaluwarsa sekitar 7 hari**. Jika muncul `invalid_grant`, ulangi OAuth atau publikasikan aplikasi (Branding: homepage + URL kebijakan privasi; jika video dikunci private, mungkin perlu formulir audit YouTube API). Cakupan token saat ini hanya `youtube.upload`, jadi laporan harian **tidak** mengambil jumlah tayangan YouTube.

---

## Menjalankan manual

Di tab **Actions** → **Post to Facebook, YouTube, and optional TikTok/Instagram** → **Run workflow**:

- Biarkan **dry_run** tercentang untuk tes (unduh + narasi + ffmpeg + musik, **tidak** unggah).
- Hilangkan centang dry_run hanya jika Anda memang ingin mengunggah sekarang.

Untuk mengirim laporan email sekarang: tab **Actions** → **Daily report email** → **Run workflow**.

---

## Menjalankan di komputer sendiri

Perlu Python 3.10+, ffmpeg, dan font DejaVu Sans (di Ubuntu: `fonts-dejavu-core`). Isi `config.json` (salin dari contoh di bawah) atau set env yang sesuai. Rahasia YouTube/Gmail/TikTok boleh lewat env atau file di folder `secrets/` (folder ini di-gitignore).

```json
{
  "page_id": "1541912895665344",
  "page_token": "",
  "pixabay_api_key": ""
}
```

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python post_one.py --dry-run                 # tes, tidak unggah
.venv/bin/python post_one.py --dry-run --output test_inspire.mp4
.venv/bin/python post_one.py                           # unggah Reel + Story + YouTube (TikTok/IG jika flag on)
.venv/bin/python post_one.py --youtube-only --video file.mp4 --fact ID
.venv/bin/python daily_report.py                       # laporan harian (email jika rahasia ada)
```

Di server Grok, perintah rutin tetap `python3 /workspace/fbreels/post_one.py` (skrip akan memakai `.venv` jika perlu).

Video/fakta yang sudah diunggah tercatat di `posted.json` agar tidak diulang. Workflow poster akan meng-commit file ini kembali ke repo setelah jalan sukses.

Musik di folder `music/` berlisensi CC0 1.0 (katalog FreePD). Rincian: `music/LICENSES.txt`.

---

## Agar jadwal tidak dimatikan GitHub

GitHub menonaktifkan workflow terjadwal jika repositori tidak ada aktivitas selama 60 hari. Setiap jalan sukses meng-commit `posted.json` (jika ada id baru) dan `.github/last-run.txt`. Commit itu cukup agar jadwal tetap hidup.

## Video YouTube panjang (harian)

Selain Shorts, workflow terpisah `.github/workflows/yt_long.yml` merakit **satu video 16:9 sekitar 14–14.75 menit** (ketat di bawah 15:00) dari topik listicle acak bertipe 'Top 7' (misalnya *7 Misteri Alam yang Belum Terpecahkan*). Tempo bicara video panjang diselaraskan ke kecepatan efektif Short yang sudah tayang (setelah pas 60 dtk). Jeda antar bab dibuat pendek (setara napas koma/titik di Shorts, tanpa jeda bab 1,6–9,6 dtk). Naskah di `listicles.json` cukup panjang supaya durasi tetap di target itu tanpa padding sunyi. Judul YouTube adalah judul topik itu saja, tanpa awalan `Rahasia Dunia:`. Jadwal cron mulai **05:15 WITA** agar setelah render dan antre GitHub, video tayang sekitar **07:00 WITA**. Kegagalan workflow ini tidak membatalkan postingan Facebook/Shorts/TikTok/Instagram. Satu video per hari WITA; topik yang sudah dipakai dicatat di `yt_long_posted.json` dan tidak diulang.

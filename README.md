# rahasiadunia — Rosa / Rahasia Dunia auto-poster

Dipindah dari `kikiehhh/fb-auto-poster` branch `main` (9 Des 2026, t859u), riwayat git ikut.
Konten: Rosa Shorts (FB Reels + Story, YouTube Shorts, TikTok/IG bila aktif) 2x sehari, video panjang ~15 menit
1x setiap dua hari kalender WITA sejak unggahan panjang terakhir berhasil, statistik channel untuk Loki, penjaga harian, laporan email.

| Workflow | Jadwal (WITA) | Isi |
|---|---|---|
| `post.yml` | 06:43, 19:43 (+ catch-up 09:13, 22:13) | 1 Plan → 2-4 Naskah & Suara → Render → Publikasi → Salin ke Drive review |
| `yt_long.yml` | cek harian, tayang setiap 2 hari WITA | produksi dilewati pada hari jeda |
| `yt_stats.yml` | 14:00 | statistik semua channel → branch `loki-stats` (dibaca Loki) |
| `watchdog.yml` | 12:30, 23:45 | upload Rosa terlewat → dijalankan ulang + Issue |
| `daily_report.yml`, `yt_manage.yml`, `guard_selftest.yml` | | laporan, kelola video (manual), tes guard |

Naskah, suara, render dan unggah Rosa sengaja tetap **satu job atomik** per slot: `post_one.py` memegang gerbang
slot Facebook (tidak ada backfill FB), `posted.json` dan `yt_guard` (branch `guard-state`) supaya tidak pernah
dobel posting. Salinan Drive review (`Loki Review / Rahasia Dunia`) jalan di job terpisah dan tidak pernah
memblokir upload.

Saklar: variabel repo `REPO_ACTIVE=1` menyalakan semua jadwal di repo ini (cutover dari fb-auto-poster). Sebelum cutover, sinkronkan ledger publikasi/guard terbaru dan hentikan jadwal publikasi repo lama agar tidak terjadi upload ganda.
Kunci Gemini utama: `GEMINI_API_KEY`, `GEMINI_API_KEY_9` (+ `_12`, `_1` bila ditambah); kunci lain = cadangan.

Secrets sudah disalin dari fb-auto-poster (24). Belum ada: `LOKI_GDRIVE_CLIENT_ID`, `LOKI_GDRIVE_CLIENT_SECRET`,
`LOKI_GDRIVE_REFRESH_TOKEN` (Drive review), opsional `GEMINI_API_KEY_4/5/10/11/12`, `INSTAGRAM_*` bila IG dipakai.

Repo lain: `kikiehhh/bayu-projek` (Bayu Vlog), `kikiehhh/nicolas-projek` (Komplek Diamond / Nicol),
`kikiehhh/drama-shared` (cast bersama). Lihat README drama-shared untuk peta lengkap.

Kids Family dihapus pemilik (t870u): tidak ada workflow, kode, maupun secret Kids di repo ini.

## Standar naskah Rosa

- Buka dengan objek atau kejadian yang jelas dan pertanyaan yang akan dijawab. Setiap naskah memberi satu cara untuk mengamati, membandingkan, atau memakai penjelasannya.
- Sebelum menambah naskah, cek premis utamanya di `facts.json`, `posted.json`, `listicles.json`, dan `yt_long_posted.json`. Judul baru untuk premis yang sama tetap dihitung sebagai pengulangan. Gunakan `covered_in_long` pada Short lama yang premisnya sudah dijelaskan dalam episode panjang.
- Untuk video panjang, setiap bab menjawab pertanyaan berbeda dan menambah langkah atau bukti. Isi durasi dengan penjelasan yang dibutuhkan, contoh yang berbeda, dan batas pengamatan.
- Pada setiap bagian, pakai kata kunci visual yang menyebut subjeknya. Prioritaskan subjek yang sedang dijelaskan pada gambar utama. Sertakan sumber yang bisa dibuka pada naskah baru.
- Jika stok topik baru atau visual yang cocok habis, proses berhenti dengan pesan yang bisa ditindaklanjuti. Isi bank sebelum jadwal berikutnya.

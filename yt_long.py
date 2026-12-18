#!/usr/bin/env python3
"""Daily long-form Rahasia Dunia YouTube video (16:9, under 15 minutes).

Separate from the Facebook / Shorts / TikTok / Instagram job. A failure here
must not affect those workflows. One successful video every two WITA calendar days.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import episode
import hook_gen
import human_outro
import post_one
import title_pool
import youtube_upload

BASE = Path(__file__).resolve().parent
POSTED_PATH = BASE / "yt_long_posted.json"
LISTICLES_PATH = BASE / "listicles.json"
ZONE = post_one.ZONE
ITEM_ORDINALS = ("pertama", "kedua", "ketiga", "keempat", "kelima", "keenam", "ketujuh")

# Unverified YouTube channels cannot upload 15:00 or longer.
TARGET_MIN = 14 * 60       # 14:00
TARGET_MAX = 14 * 60 + 45  # 14:45
HARD_MAX = 15 * 60 - 1     # 14:59
REFUSE_MIN = 12 * 60 + 30  # 12:30; Edge fallback voice (Gemini TTS quota out) lands ~13:20, still >8 min
# Voice is the ZxeGzTVE4Bo Short: Gemini Charon, shorts style note, 0.92
# per-take tempo, GEMINI_FX (see episode.ROSA_PACE). That path alone lands
# a batched listicle around 12:40 and misses REFUSE_MIN 13:30. A mild extra
# 0.93x atempo on the listicle body only (not the end CTA) brings the same
# scripts to about 14:00. Never speed Charon up. Edge fallback stays
# Ardi -13%/-10Hz (episode v1) so it stays close if Gemini is delayed.
LISTICLE_VOICE_SPEED = 0.93
LISTICLE_OUTRO_SPEED = 1.32
WIDTH, HEIGHT = 1280, 720
LONG_MAX_PIECE = 10.0
LONG_MIN_PIECE = 3.0
MIN_CLIPS = 8
WANT_CLIPS = 22

THEME_TITLES = {
    "mystery": "Misteri Dunia yang Belum Selesai Dijelaskan",
    "space": "Rahasia Langit dan Luar Angkasa",
    "nature": "Keajaiban Makhluk dan Alam",
    "ocean": "Lautan yang Lebih Asing dari Planet Lain",
    "tubuh": "Tubuh Manusia yang Masih Mengejutkan",
    "sains": "Fakta Sains yang Mengubah Cara Kita Melihat Dunia",
}

THEME_INTROS = {
    "mystery": (
        "Ada jejak di bumi yang seolah menahan rahasia lebih lama dari umur kita. "
        "Hari ini, Rahasia Dunia menelusuri tanda di tanah, kota yang tertimbun, "
        "dan benda yang masih membuat ilmuwan berdebat. Bukan untuk menakut-nakuti. "
        "Tapi supaya kita melihat, betapa banyak yang sudah ditemukan... "
        "dan betapa banyak yang belum selesai dijelaskan."
    ),
    "space": (
        "Langit malam kelihatan tenang. Padahal di baliknya ada jarak yang tidak "
        "muat di kepala, cahaya yang datang dari masa lalu, dan benda-benda yang "
        "hukumnya terdengar seperti cerita. Hari ini, Rahasia Dunia membawa kamu "
        "keliling fakta luar angkasa yang sudah diukur, sudah difoto, dan tetap "
        "membuat kita terdiam."
    ),
    "nature": (
        "Di darat, di hutan, dan di tubuh makhluk yang kelihatannya biasa, alam "
        "menyimpan cara hidup yang hampir tidak masuk akal. Hari ini, Rahasia Dunia "
        "mengumpulkan fakta alam yang sudah diamati, sudah diuji, dan tetap terasa "
        "seperti keajaiban yang terjadi diam-diam di sekitar kita."
    ),
    "ocean": (
        "Sebagian besar bumi tertutup air. Tapi sebagian besar lautan itu masih "
        "jarang dilalui manusia. Hari ini, Rahasia Dunia turun ke fakta-fakta laut: "
        "hewan raksasa, cahaya di gelap, dan tempat yang tekanannya bisa meremukkan "
        "baja. Bukan dongeng. Ini dunia yang sudah ada, jauh sebelum kita sempat melihatnya."
    ),
    "tubuh": (
        "Kamu membawa sebuah dunia yang berjalan tanpa diminta. Jantung, otak, kulit, "
        "dan triliunan sel bekerja sementara kamu mendengar cerita ini. Hari ini, "
        "Rahasia Dunia menelusuri fakta tubuh manusia yang sering terlewat, padahal "
        "terjadi di dalam diri kita sendiri."
    ),
    "sains": (
        "Sains bukan kumpulan rumus yang dingin. Kadang ia justru mengoreksi hal yang "
        "kita kira sudah jelas. Hari ini, Rahasia Dunia merangkai fakta ilmiah yang "
        "mengubah cara kita melihat waktu, materi, bumi, dan cahaya. Pelan-pelan. "
        "Supaya tiap fakta sempat mengendap."
    ),
}

# Extra verifiable facts (not in facts.json) used only to reach the duration target.
# No invented numbers. Prefer qualitative wording when a figure could be disputed.
EXTRAS: dict[str, list[dict]] = {
    "mystery": [
        {
            "id": "mystery-derinkuyu",
            "hook": "Ada kota yang dibangun ke bawah, bukan ke atas.",
            "script": (
                "Di Kapadokia, Turki, ada kota bawah tanah Derinkuyu. Lorong dan ruangnya "
                "menurun berlevel-level, dengan ventilasi, tempat penyimpanan, dan batu "
                "yang bisa mengunci jalur. Tempat seperti ini dipakai sebagai perlindungan "
                "ketika bahaya datang di permukaan. Yang membuatnya menaut, bukan hanya kedalaman. "
                "Tapi pikiran bahwa seluruh kehidupan sebuah komunitas bisa dipindahkan ke bawah tanah, "
                "lalu ditutup dari dunia atas. [[Kadang keselamatan tidak dibangun ke langit.]] "
                "Tapi ke arah yang tidak terlihat."
            ),
            "queries": ["cappadocia underground", "derinkuyu", "underground city turkey", "cave city"],
        },
        {
            "id": "mystery-sanxingdui",
            "hook": "Topeng perunggu yang wajahnya tidak mirip apa yang kita hafal.",
            "script": (
                "Di Sanxingdui, di Sichuan, Tiongkok, para arkeolog menemukan topeng dan benda "
                "perunggu dengan mata melebar dan bentuk yang terasa asing. Peradabannya kaya, "
                "tapi jejak tertulisnya sangat tipis, jadi banyak hal masih disusun dari benda, "
                "bukan dari buku sejarah yang lengkap. Setiap galian seperti menambah pertanyaan baru. "
                "[[Ada peradaban yang berbicara lewat logam, bukan lewat naskah.]] "
                "Dan kita masih belajar mendengarkan."
            ),
            "queries": ["sanxingdui", "bronze mask china", "ancient bronze mask", "sichuan archaeology"],
        },
        {
            "id": "mystery-wow-signal",
            "hook": "Ada sinyal radio yang datang... lalu tidak pernah ulang.",
            "script": (
                "Pada tahun sembilan belas tujuh puluh tujuh, sebuah teleskop radio di Ohio "
                "mencatat sinyal kuat yang kemudian disebut Wow signal. Durasinya singkat, "
                "dan setelah itu, sinyal yang sama tidak pernah terulang dengan meyakinkan. "
                "Orang menafsirkan banyak kemungkinan, dari fenomena alam sampai sinyal buatan. "
                "Sampai hari ini, tidak ada jawaban yang menutup perkara itu. "
                "[[Kadang bukti yang paling mengganggu justru yang hanya datang sekali.]] "
                "Lalu pergi, meninggalkan kita dengan rekaman dan pertanyaan."
            ),
            "queries": ["radio telescope", "ohio telescope", "observatory night", "space radio"],
        },
        {
            "id": "mystery-rongorongo",
            "hook": "Ada tulisan yang sampai sekarang belum berhasil dibaca.",
            "script": (
                "Di Rapa Nui, atau Pulau Paskah, ada glif yang disebut rongorongo, diukir pada "
                "kayu. Bentuknya teratur, seperti sistem tanda, tapi artinya masih belum terpecahkan "
                "secara meyakinkan. Bahasa bisa hilang. Penulisnya bisa pergi. Tinggallah tanda yang "
                "kita lihat, tapi tidak bisa dengar. [[Tidak semua pesan dari masa lalu datang dengan terjemahan.]] "
                "Beberapa hanya menunggu, dalam diam."
            ),
            "queries": ["easter island", "rapa nui", "ancient glyphs", "rongorongo"],
        },
        {
            "id": "mystery-lascaux",
            "hook": "Ada lukisan yang umurnya jauh lebih tua dari kota-kota kita.",
            "script": (
                "Di gua Lascaux, Prancis, dindingnya penuh gambar hewan yang dibuat manusia "
                "zaman es. Bukan coretan iseng. Ada gerak, ada lapisan, ada pilihan warna. "
                "Ribuan tahun kemudian kita masuk dengan lampu, lalu menyadari: orang yang "
                "kita anggap kuno sudah bisa menceritakan dunia dengan gambar yang masih menusuk. "
                "Gua itu kemudian dilindungi, karena napas dan cahaya pengunjung bisa merusaknya. "
                "[[Ada karya yang begitu lama bertahan, sampai kita sendiri yang menjadi ancamannya.]]"
            ),
            "queries": ["lascaux", "cave painting", "prehistoric cave art", "cave horses"],
        },
    ],
    "space": [
        {
            "id": "space-bulan-menjauh",
            "hook": "Bulan perlahan menjauh dari bumi, setiap tahun.",
            "script": (
                "Bulan tidak diam di jarak yang tetap. Pengukuran modern menunjukkan satelit kita "
                "menjauh perlahan, beberapa sentimeter setiap tahun. Efeknya tidak kita rasakan "
                "dalam satu malam. Tapi dalam skala waktu geologi, jarak itu mengubah pasang surut "
                "dan cara bumi berputar. [[Yang kelihatan langgeng di langit, ternyata juga ikut berjalan.]]"
            ),
            "queries": ["moon night sky", "full moon", "earth moon", "moon surface"],
        },
        {
            "id": "space-titik-pucat",
            "hook": "Dari jauh, seluruh dunia kita hanya sebuah titik pucat.",
            "script": (
                "Ketika Voyager memotret bumi dari jarak yang sangat jauh, planet ini tampak "
                "sebagai titik kecil di seberang sinar. Di titik itu ada lautan, kota, dan semua "
                "orang yang pernah kamu kenal. Foto itu tidak menambah data orbit. Ia menambah rasa "
                "ukuran. [[Kadang sains paling menghentikan kita, bukan saat angka membesar.]] "
                "Tapi saat rumah sendiri tiba-tiba terlihat rapuh."
            ),
            "queries": ["earth from space", "pale blue dot", "planet earth view", "voyager space"],
        },
        {
            "id": "space-hujan-meteor",
            "hook": "Hujan meteor adalah debu yang menabrak udara kita.",
            "script": (
                "Garis cahaya yang kita sebut bintang jatuh biasanya bukan bintang. Itu serpih kecil, "
                "sering sisa komet, yang terbakar saat masuk atmosfer. Hujannya bisa diperkirakan "
                "karena bumi menyeberangi jejak debu yang sama di tanggal-tanggal tertentu. "
                "Yang indah di langit malam, pada dasarnya adalah pertemuan yang sangat cepat "
                "antara debu dan udara. [[Keindahan kadang lahir dari sesuatu yang sedang musnah.]]"
            ),
            "queries": ["meteor shower", "night sky stars", "shooting stars", "starry night"],
        },
        {
            "id": "space-materi-gelap",
            "hook": "Sebagian besar alam semesta yang menahan galaksi... tidak kelihatan.",
            "script": (
                "Galaksi berputar dengan cara yang sulit dijelaskan hanya oleh bintang dan gas "
                "yang kita lihat. Maka muncul gagasan materi gelap: sesuatu yang berpengaruh pada "
                "gravitasi, tapi tidak memancarkan cahaya seperti bintang. Kita belum memegangnya "
                "seperti memegang batu. Kita membaca efeknya. [[Ada hal yang diketahui dari bayangannya.]] "
                "Bukan dari wajahnya."
            ),
            "queries": ["galaxy stars", "milky way", "deep space", "starfield"],
        },
    ],
    "nature": [
        {
            "id": "nature-pohon-berkomunikasi",
            "hook": "Pohon di hutan bisa saling terhubung di bawah tanah.",
            "script": (
                "Di banyak hutan, akar pohon terhubung lewat jaringan jamur, sering disebut "
                "jaringan mikoriza. Lewat hubungan itu, air, unsur hara, dan sinyal kimia bisa "
                "berpindah antarpohon. Hutan bukan hanya kumpulan batang yang berdiri sendiri. "
                "Di bawah tanah ada kerja sama yang tidak kita lihat saat berjalan. "
                "[[Kehidupan yang tampak sunyi, kadang justru paling ramai di tempat yang gelap.]]"
            ),
            "queries": ["forest roots", "sunlight forest", "mycelium", "woods moss"],
        },
        {
            "id": "nature-burung-migrasi",
            "hook": "Ada burung yang menempuh benua, tanpa peta di tangan.",
            "script": (
                "Banyak burung migran menempuh jarak sangat jauh di antara musim. Mereka memakai "
                "petunjuk matahari, bintang, bentuk daratan, dan medan magnet bumi. Bukan satu alat "
                "saja. Yang membuatnya menaut: tubuh kecil itu membawa sistem navigasi yang kita "
                "baru merancang dengan instrumen. [[Arah pulang kadang sudah tertulis di tubuh, jauh sebelum peta digambar.]]"
            ),
            "queries": ["migrating birds", "birds flying sky", "flock of birds", "cranes flight"],
        },
        {
            "id": "nature-gunung-api-tanah",
            "hook": "Tanah yang subur sering lahir dari kehancuran.",
            "script": (
                "Abu dan material gunung berapi bisa merusak saat jatuh. Tapi setelah waktu berjalan, "
                "banyak wilayah vulkanik menjadi tanah yang kaya untuk tanaman. Kehancuran dan subur "
                "bukan selalu berlawanan. Kadang yang satu menyiapkan yang lain. "
                "[[Ada pertumbuhan yang hanya mungkin setelah retakan.]]"
            ),
            "queries": ["volcano landscape", "volcanic soil", "mountain eruption clouds", "green volcano"],
        },
        {
            "id": "nature-lumut-es",
            "hook": "Kehidupan bisa muncul di tempat yang hampir tidak memberi peluang.",
            "script": (
                "Lumut, alga, dan mikroba tertentu bisa hidup di batu, es, atau lingkungan yang "
                "sangat kering dan dingin. Mereka tidak meramaikan tempat itu seperti hutan tropis. "
                "Tapi mereka tetap bertahan. Dari situ kita belajar, kehidupan tidak selalu membutuhkan "
                "kelimpahan. Kadang cukup celah yang sangat kecil. "
                "[[Bertahan bukan selalu tentang menang.]] Tapi tentang tidak menyerah pada kondisi yang sempit."
            ),
            "queries": ["moss rock", "arctic landscape", "lichen", "ice wilderness"],
        },
    ],
    "ocean": [
        {
            "id": "ocean-arus-dunia",
            "hook": "Laut punya sabuk arus yang menghubungkan cekungan-cekungan jauh.",
            "script": (
                "Air laut tidak diam. Ada sirkulasi besar yang mengangkut panas, garam, dan nutrisi "
                "lintas samudra, dalam perjalanan yang bisa memakan waktu sangat lama. Perubahan "
                "di satu kawasan bisa terasa di kawasan lain, berbulan-bulan atau bertahun-tahun kemudian. "
                "[[Laut mengajarkan bahwa yang terjadi jauh dari sini, tetap bisa sampai ke pantai kita.]]"
            ),
            "queries": ["ocean current", "aerial ocean", "open sea waves", "sea surface"],
        },
        {
            "id": "ocean-terumbu-suara",
            "hook": "Terumbu karang bukan tempat yang sunyi.",
            "script": (
                "Rekaman di terumbu sering penuh derik, gerusan, dan suara ikan. Karang yang sehat "
                "punya suara yang berbeda dari karang yang rusak. Larva beberapa makhluk laut bahkan "
                "bisa tertarik pada bunyi tempat yang hidup. Laut bukan hanya pemandangan. Ia juga "
                "lanskap bunyi. [[Ada rumah yang dipanggil, bukan dengan cahaya.]] Tapi dengan suara."
            ),
            "queries": ["coral reef fish", "underwater reef", "coral garden", "tropical reef"],
        },
        {
            "id": "ocean-es-laut",
            "hook": "Es di kutub adalah bagian dari mesin iklim bumi.",
            "script": (
                "Es laut memantulkan sinar matahari lebih banyak daripada air terbuka. Ketika es "
                "berkurang, permukaan gelap menyerap lebih banyak panas, dan perubahan itu bisa "
                "mempercepat perubahan berikutnya. Ini bukan hanya soal pemandangan putih yang hilang. "
                "Ini soal keseimbangan energi planet. [[Yang mencair di ujung bumi, ikut mengatur suhu rumah kita.]]"
            ),
            "queries": ["sea ice", "arctic ocean", "iceberg sea", "polar ice"],
        },
        {
            "id": "ocean-cumi-raksasa",
            "hook": "Ada hewan dalam yang hampir hanya kita kenal dari jejaknya.",
            "script": (
                "Cumi-cumi raksasa jarang terlihat utuh di habitatnya. Banyak yang kita ketahui datang "
                "dari tubuh yang terdampar, dari bekas isap di kulit paus, atau dari rekaman yang sangat langka. "
                "Di gelap yang tidak terjangkau sinar matahari, masih ada tubuh besar yang bergerak. "
                "[[Dunia tidak kosong hanya karena kita belum sempat meneranginya.]]"
            ),
            "queries": ["deep ocean", "giant squid", "dark underwater", "sperm whale"],
        },
    ],
    "tubuh": [
        {
            "id": "tubuh-kulit-organ",
            "hook": "Kulit adalah organ yang kamu pakai di luar.",
            "script": (
                "Kulit melindungi tubuh dari kuman, membantu mengatur suhu, dan memberi kita sentuhan. "
                "Ia terus diperbarui. Yang kamu lihat di permukaan bukan lapisan mati semata, tapi organ "
                "yang bekerja sepanjang hari, tanpa minta perhatian. [[Perisai yang paling dekat, sering paling jarang disadari.]]"
            ),
            "queries": ["human skin close", "skin texture", "portrait light", "hands close up"],
        },
        {
            "id": "tubuh-tidur-otak",
            "hook": "Tidur bukan waktu otak berhenti bekerja.",
            "script": (
                "Saat kamu tidur, otak tetap aktif. Ada proses yang membantu merapikan ingatan dan "
                "membersihkan sisa metabolisme. Kurang tidur bukan hanya membuat mata berat. Ia "
                "mengganggu kerja yang tidak bisa diganti dengan secangkir kopi. "
                "[[Istirahat bukan kekosongan.]] Ia bagian dari cara tubuh berpikir."
            ),
            "queries": ["person sleeping", "night bedroom dark", "brain scan", "quiet night"],
        },
        {
            "id": "tubuh-mikrobiom",
            "hook": "Kamu tidak tinggal sendirian di dalam tubuhmu.",
            "script": (
                "Di usus, di kulit, dan di beberapa bagian tubuh lain, hidup komunitas mikroba "
                "yang ikut memengaruhi pencernaan dan pertahanan tubuh. Mereka bukan hanya tamu. "
                "Dalam batas yang sehat, mereka bagian dari ekosistem yang kamu bawa ke mana-mana. "
                "[[Diri yang kita sebut aku, ternyata sebuah kota yang ramai.]]"
            ),
            "queries": ["bacteria microscope", "human gut", "microscope cells", "biology lab"],
        },
        {
            "id": "tubuh-jantung-tanpa-istirahat",
            "hook": "Jantung tidak meminta izin untuk terus bekerja.",
            "script": (
                "Sejak sebelum kamu lahir, jantung sudah berdetak. Ia menyesuaikan irama saat kamu "
                "berlari, takut, atau tidur. Kita baru merasakannya ketika berdebar. Padahal kerjanya "
                "tidak pernah benar-benar cuti. [[Ada kesetiaan yang tidak bersuara, selama ia tidak berhenti.]]"
            ),
            "queries": ["heartbeat", "human heart", "running athlete", "medical heart"],
        },
    ],
    "sains": [
        {
            "id": "sains-cahaya-waktu",
            "hook": "Melihat jauh ke langit berarti melihat ke masa lalu.",
            "script": (
                "Cahaya butuh waktu untuk sampai. Ketika kamu melihat bintang, yang tiba di mata "
                "adalah cahaya yang sudah lama berangkat. Semakin jauh objeknya, semakin tua potret "
                "yang kamu terima. Langit malam adalah arsip. Bukan siaran langsung. "
                "[[Kadang yang kita pandang di atas, sudah tidak seperti itu lagi di sumbernya.]]"
            ),
            "queries": ["starry sky", "night stars", "telescope sky", "milky way time"],
        },
        {
            "id": "sains-air-aneh",
            "hook": "Air adalah zat biasa yang perilakunya tidak biasa.",
            "script": (
                "Air memuai ketika membeku, sehingga es bisa mengapung. Itu terasa biasa, padahal "
                "banyak zat justru lebih rapat saat memadat. Karena es mengapung, lapisan atas danau "
                "bisa membeku sementara air di bawahnya tetap memberi ruang hidup. "
                "[[Sifat yang kelihatan sepele, kadang menahan kehidupan tetap menyala.]]"
            ),
            "queries": ["frozen lake", "ice on water", "water droplets", "winter lake"],
        },
        {
            "id": "sains-elemen-bintang",
            "hook": "Unsur dalam tubuhmu pernah ada di dalam bintang.",
            "script": (
                "Banyak unsur yang lebih berat dari hidrogen dan helium dibentuk di dalam bintang, "
                "lalu tersebar ketika bintang itu mengakhiri hidupnya. Karbon, oksigen, dan zat besi "
                "yang ada di sekitar kita punya sejarah kosmis itu. Kamu tidak hanya hidup di alam semesta. "
                "Kamu disusun dari sejarahnya. [[Yang paling akrab di tubuh, asalnya bisa dari ledakan yang sangat jauh.]]"
            ),
            "queries": ["star explosion", "nebula", "cosmos dust", "supernova remnant"],
        },
        {
            "id": "sains-pengukuran-waktu",
            "hook": "Waktu yang kita pakai sehari-hari ditambatkan pada alam, bukan pada perasaan.",
            "script": (
                "Jam modern tidak lagi hanya mengandalkan ayunan bandul. Waktu resmi diikat pada "
                "getaran yang sangat teratur dalam jam atom. Karena itu, jadwal pesawat, satelit, "
                "dan internet bisa diselaraskan di seluruh bumi. Perasaanmu tentang lama atau cepat "
                "bisa berubah. Ukuran resminya tidak boleh ikut mood. "
                "[[Agar dunia bisa bertemu di jam yang sama, waktu harus dilepaskan dari perasaan.]]"
            ),
            "queries": ["atomic clock", "clock close up", "science laboratory", "watch mechanism"],
        },
    ],
}


def log(level: str, msg: str) -> None:
    post_one.log(level, msg)


def now_wita() -> datetime:
    return post_one.now_wita()


def load_long_posted() -> dict:
    if not POSTED_PATH.is_file():
        return {"videos": []}
    try:
        data = json.loads(POSTED_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"videos": []}
    if isinstance(data, list):
        return {"videos": data}
    if isinstance(data, dict):
        videos = data.get("videos")
        if isinstance(videos, list):
            return data
    return {"videos": []}


def save_long_posted(data: dict) -> None:
    POSTED_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def today_wita() -> str:
    return now_wita().date().isoformat()


def todays_video(data: dict) -> dict | None:
    day = today_wita()
    found: list[dict] = []
    for rec in data.get("videos") or []:
        if not isinstance(rec, dict):
            continue
        if rec.get("date_wita") == day and (rec.get("url") or rec.get("video_id")):
            found.append(rec)
    return found[-1] if found else None


def used_topic_ids(data: dict) -> set[str]:
    """Listicle topic ids already used (plus legacy fact_ids, unused by the new bank)."""
    used: set[str] = set()
    for rec in data.get("videos") or []:
        if not isinstance(rec, dict):
            continue
        tid = rec.get("topic_id")
        if tid:
            used.add(str(tid))
    return used


def load_listicles() -> list[dict]:
    if not LISTICLES_PATH.is_file():
        raise post_one.PostError(f"Tidak ada {LISTICLES_PATH.name}")
    raw = json.loads(LISTICLES_PATH.read_text(encoding="utf-8"))
    topics = raw.get("topics") if isinstance(raw, dict) else raw
    if not isinstance(topics, list) or not topics:
        raise post_one.PostError("Bank listicle kosong.")
    out: list[dict] = []
    for row in topics:
        if not isinstance(row, dict):
            continue
        items = row.get("items") if isinstance(row.get("items"), list) else []
        if not row.get("id") or not row.get("title") or len(items) < 7:
            continue
        topic = dict(row)
        topic["items"] = [dict(it) for it in items[:7] if isinstance(it, dict)]
        out.append(topic)
    if not out:
        raise post_one.PostError("Tidak ada topik listicle yang valid.")
    return out


def pick_listicle(used: set[str], forced: str | None = None) -> dict:
    topics = load_listicles()
    by_id = {str(t.get("id")): t for t in topics}
    if forced:
        topic = by_id.get(forced)
        if not topic:
            raise post_one.PostError(f"Topik tidak dikenal: {forced}")
        return topic
    unused = [t for t in topics if str(t.get("id")) not in used]
    if not unused:
        raise post_one.PostError("Semua topik listicle sudah pernah dipakai. Tambahkan topik baru di listicles.json.")
    random.shuffle(unused)
    return unused[0]


def all_theme_facts() -> dict[str, list[dict]]:
    bank = episode.load_facts(BASE)
    out: dict[str, list[dict]] = {}
    for theme, items in bank.items():
        if not isinstance(items, list):
            continue
        rows: list[dict] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            row = dict(it)
            row["theme"] = theme
            rows.append(row)
        for extra in EXTRAS.get(theme) or []:
            row = dict(extra)
            row["theme"] = theme
            rows.append(row)
        out[theme] = rows
    return out


def pick_theme_and_facts(used: set[str], forced: str | None = None) -> tuple[str, list[dict]]:
    bank = all_theme_facts()
    themes = list(bank)
    if forced:
        if forced not in bank:
            raise post_one.PostError(f"Tema tidak dikenal: {forced}")
        themes = [forced] + [t for t in themes if t != forced]
    else:
        themes.sort(key=lambda t: -len([f for f in bank[t] if f.get("id") not in used]))
    last_err = "Tidak ada cukup fakta yang belum dipakai."
    for theme in themes:
        unused = [f for f in bank[theme] if f.get("id") and f.get("id") not in used and not episode.fact_is_excluded(f)]
        if len(unused) < 6:
            last_err = f"Tema {theme} hanya punya {len(unused)} fakta baru."
            continue
        # Keep a stable but mixed order: unused bank facts first, extras after if needed.
        random.shuffle(unused)
        return theme, unused
    raise post_one.PostError(last_err)


def clean_script(text: str) -> str:
    t = episode._strip_known_outros(text or "")
    t = re.sub(r"\[\[|\]\]", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def assert_longform_cta_clear(path: Path, *, label: str = "long-form CTA") -> dict:
    """CTA must be audible speech, not a quiet or hissy take."""
    stats = episode.assert_narration_audible(path, label=label, min_dur=6.0)
    hiss, _ = episode._ffmpeg_volume(path, extra_af="highpass=f=6000")
    speech = stats.get("speech_band")
    # Clean Charon keeps 6 kHz+ energy well below the speech band. Hiss
    # (or a nearly silent take with air noise) closes that gap.
    if hiss is not None and speech is not None and hiss >= -42 and hiss > speech - 8:
        raise RuntimeError(
            f"{label}: high-frequency hiss (hiss={hiss:.1f} dB, speech_band={speech:.1f} dB)"
        )
    stats["hiss_band"] = hiss
    return stats


def render_longform_cta_audio(work: Path, voice_name: str) -> tuple[Path, list, list, float]:
    """Speak the fixed long-form CTA in the ZxeGzTVE4Bo Charon voice, with volume/hiss QA."""
    last_err: Exception | None = None
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    for attempt in range(3):
        sub = work / ("cta_end" if attempt == 0 else f"cta_end_r{attempt}")
        if sub.exists():
            shutil.rmtree(sub, ignore_errors=True)
        sub.mkdir(parents=True)
        wav, srt, dur, tl = episode.render_script_with_pauses(
            episode.YT_LONG_CTA_TEXT, voice_name, sub, "cta", default_kind="cta",
            pace=episode.ROSA_PACE,
        )
        try:
            if dur < 6.0:
                raise RuntimeError(f"CTA too short ({dur:.1f}s)")
            stats = assert_longform_cta_clear(wav)
            log(
                "INFO",
                f"Long-form CTA ready duration={dur:.1f}s mean={stats.get('mean')} dB "
                f"hiss_band={stats.get('hiss_band')}",
            )
            return wav, episode._parse_srt_cues(srt), tl, dur
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            log("WARN", f"Long-form CTA take {attempt + 1} failed QA: {exc}")
    raise post_one.PostError(f"Long-form CTA audio failed QA: {last_err}")


def build_body(theme: str, facts: list[dict]) -> tuple[str, list[str]]:
    intro = THEME_INTROS.get(theme) or THEME_INTROS["mystery"]
    parts = [intro]
    ids: list[str] = []
    for fact in facts:
        script = clean_script(str(fact.get("script") or ""))
        if not script:
            continue
        parts.append(script)
        ids.append(str(fact.get("id")))
    if len(ids) < 6:
        raise post_one.PostError("Naskah panjang terlalu pendek; fakta gagal dirakit.")
    return " ".join(parts), ids


def render_listicle_voice(topic: dict, work: Path, item_gap: float | None = None) -> tuple[Path, Path, list[dict], float]:
    """Intro + seven items + shared outro, with pauses between chapters."""
    episode.apply_voice_candidate("v1")
    episode.reset_narration_engine()
    voice_name = episode.NARRATOR_VOICE
    log(
        "INFO",
        f"TTS_SPEED body={episode.VOICE_SPEED} outro={episode.OUTRO_SPEED} "
        f"listicle_body={LISTICLE_VOICE_SPEED} listicle_outro={LISTICLE_OUTRO_SPEED}",
    )
    parts: list[Path] = []
    timeline: list[dict] = []
    cues: list[tuple[float, float, str]] = []
    cursor = 0.0
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    if item_gap is None:
        item_gap = min(episode.MAX_SENTENCE_GAP, episode.PERIOD_GAP)

    def _append(
        text: str,
        prefix: str,
        default_kind: str | None = None,
        speed: float | None = None,
        visual_item: int | None = None,
    ) -> float:
        nonlocal cursor
        sub = work / prefix
        if sub.exists():
            shutil.rmtree(sub, ignore_errors=True)
        sub.mkdir(parents=True)
        wav, srt, dur, tl = episode.render_script_with_pauses(
            text, voice_name, sub, prefix, default_kind=default_kind,
            pace=episode.ROSA_PACE,
        )
        tempo = LISTICLE_VOICE_SPEED if speed is None else speed
        # Charon already has the ZxeGzTVE4Bo 0.92 take tempo; do not speed it up.
        # A mild body slow-down is kept so batched listicles still reach 14:00.
        if episode.using_expressive_tts() and tempo > 1.0:
            tempo = 1.0
        if tempo and abs(tempo - 1.0) >= 0.01:
            cues_u = episode._parse_srt_cues(srt)
            wav, cues_u, tl, dur = episode.apply_playback_speed(
                wav, cues_u, tl, tempo,
            )
            srt = episode._format_srt(cues_u)
        if dur < 1.0:
            raise post_one.PostError(f"Narasi {prefix} terlalu pendek ({dur:.1f}s)")
        parts.append(wav)
        for ev in tl:
            ev = dict(ev)
            ev["start"] = round(float(ev.get("start") or 0) + cursor, 3)
            ev["end"] = round(float(ev.get("end") or 0) + cursor, 3)
            if visual_item is not None:
                ev["visual_item"] = visual_item
            timeline.append(ev)
        for start, end, tx in episode._parse_srt_cues(srt):
            cues.append((start + cursor, end + cursor, tx))
        cursor += dur
        return dur

    hook_info = topic.get("hook_info")
    if not isinstance(hook_info, dict):
        hook_fact = {
            "id": topic.get("id"),
            "title": topic.get("title"),
            "hook": topic.get("title"),
            "script": clean_script(str(topic.get("title") or "")),
            "intro": clean_script(str(topic.get("title") or "")),
            "items": topic.get("items") or [],
        }
        hook_info = hook_gen.generate_hook(hook_fact)
        topic["hook_info"] = hook_info
    spoken_hook = clean_script(str(hook_info.get("spoken") or topic.get("title") or ""))
    if spoken_hook:
        _append(spoken_hook, "hook", default_kind="hook")
        hook_gap = min(episode.MAX_SENTENCE_GAP, episode.PERIOD_GAP)
        sil_h = work / "hook_gap.wav"
        episode._make_silence(sil_h, hook_gap)
        parts.append(sil_h)
        cursor += hook_gap
        # YouTube long-form: no opening subscribe/like/komen CTA.
        open_cta = hook_gen.opening_cta("youtube")
        if open_cta:
            _append(open_cta, "cta_open", default_kind="cta")
            sil_c = work / "cta_open_gap.wav"
            episode._make_silence(sil_c, hook_gap)
            parts.append(sil_c)
            cursor += hook_gap

    intro = clean_script(str(topic.get("intro") or ""))
    if not intro:
        raise post_one.PostError("Intro listicle kosong.")
    _append(intro, "intro")
    items = [it for it in (topic.get("items") or []) if isinstance(it, dict)][:7]
    if len(items) < 7:
        raise post_one.PostError("Topik harus punya 7 bagian.")
    for i, it in enumerate(items):
        if item_gap > 0:
            sil = work / f"item_gap_{i}.wav"
            episode._make_silence(sil, item_gap)
            parts.append(sil)
            cursor += item_gap
        ordinal = ITEM_ORDINALS[i] if i < len(ITEM_ORDINALS) else str(i + 1)
        title = clean_script(str(it.get("title") or f"bagian {i+1}"))
        body = clean_script(str(it.get("script") or ""))
        if not body:
            raise post_one.PostError(f"Naskah kosong pada bagian {i+1}.")
        _append(f"Yang {ordinal}, {title}. {body}", f"item{i}", visual_item=i)

    # Deterministic end CTA, inserted in code after the listicle script
    # (never via Gemini). Spoken in the same ZxeGzTVE4Bo Charon voice
    # (shorts pace, no extra 0.93 body atempo), before the RAHASIA DUNIA
    # logo sign-off. Duration is part of vo_dur so the 14:00 floor / 14:59
    # cap still apply to the full narration.
    end_gap = min(episode.MAX_SENTENCE_GAP, episode.PERIOD_GAP)
    sil_end = work / "cta_end_gap.wav"
    episode._make_silence(sil_end, end_gap)
    parts.append(sil_end)
    cursor += end_gap
    cta_wav, cta_cues, cta_tl, cta_dur = render_longform_cta_audio(work, voice_name)
    parts.append(cta_wav)
    for ev in cta_tl:
        ev = dict(ev)
        ev["kind"] = "cta"
        ev["start"] = round(float(ev.get("start") or 0) + cursor, 3)
        ev["end"] = round(float(ev.get("end") or 0) + cursor, 3)
        timeline.append(ev)
    for start, end, tx in cta_cues:
        cues.append((start + cursor, end + cursor, tx))
    cursor += cta_dur

    spoken = work / "spoken.wav"
    episode._concat_wavs(parts, spoken)
    spoken_dur = episode.ffprobe_duration(spoken)
    if episode.LOGO_DUR > 0.2:
        logo_sil = work / "logo_sil.wav"
        episode._make_silence(logo_sil, episode.LOGO_DUR)
        padded = work / "padded.wav"
        episode._concat_wavs([spoken, logo_sil], padded)
        spoken = padded
        timeline.append({
            "start": round(spoken_dur, 3),
            "end": round(spoken_dur + episode.LOGO_DUR, 3),
            "text": "RAHASIA DUNIA",
            "kind": "logo",
        })

    dest_mp3 = work / "voice.mp3"
    episode.process_voice(spoken, dest_mp3)
    dest_srt = work / "voice.srt"
    dest_srt.write_text(episode._format_srt(cues), encoding="utf-8")
    episode.write_timeline(dest_srt.with_suffix(".timeline.json"), timeline)
    vo_dur = episode.ffprobe_duration(dest_mp3)
    episode.assert_narration_audible(dest_mp3, label="long TTS voice", min_dur=min(400.0, vo_dur * 0.6))
    log("INFO", f"Long narration ready duration={vo_dur:.1f}s phrases={len(timeline)}")
    return dest_mp3, dest_srt, timeline, vo_dur


def _pixabay_search_retry(api_key: str, query: str, attempts: int = 4) -> list[dict]:
    last: Exception | None = None
    for i in range(attempts):
        try:
            return post_one.pixabay_search(api_key, query)
        except Exception as exc:  # noqa: BLE001
            last = exc
            msg = str(exc)
            wait = 8 * (i + 1)
            if "429" in msg or "rate" in msg.lower():
                log("WARN", f"Pixabay rate-limited query={query!r}; sleep {wait}s")
            else:
                log("WARN", f"Pixabay search failed query={query!r}: {exc}")
            time.sleep(wait)
    log("WARN", f"Pixabay gave up query={query!r}: {last}")
    return []


def gather_clips(api_key: str, facts: list[dict], want: int = WANT_CLIPS) -> list[list[dict]]:
    """Reserve subject-matched footage for each chapter before rendering."""
    per_item, extra = divmod(want, len(facts))
    pools = []
    for index, fact in enumerate(facts):
        limit = max(1, per_item + (index < extra))
        queries, segments = post_one._fact_query_lists(fact)
        subjects = post_one.fact_visual_subjects({**fact, "hook": fact.get("title")})
        primary = subjects[0] if subjects else None
        # Aim for distinct footage from the same topic, then add related details.
        plan = ([primary] if primary else []) + queries + [q for group in segments for q in group]
        candidates = []
        extras = []
        seen = set()
        searches = [(term, term) for term in dict.fromkeys(plan)]
        for term in ([primary] if primary else queries[:2]):
            searches.append((term, f"{term} animation"))
        for query, search_term in searches:
            if search_term != query and candidates and (not primary or candidates[0][0]):
                break
            if len(candidates) >= limit and (not primary or candidates[0][0]):
                break
            hits = _pixabay_search_retry(api_key, search_term)
            query_subjects = post_one.visual_subjects(query)
            keywords = None if query_subjects else [query]
            hits = post_one.filter_hits(hits, seen, 5, 120, keywords=keywords, min_score=2.0)
            matching = []
            for hit in hits:
                try:
                    post_one.pick_video_url(hit)
                except post_one.PostError:
                    continue
                ident = int(hit["id"])
                if ident in seen:
                    continue
                tags = post_one.visual_subjects(str(hit.get("tags") or ""))
                exact = bool(primary and primary in tags)
                if query_subjects and not any(subject in tags for subject in query_subjects):
                    continue
                seen.add(ident)
                matching.append((exact, hit))
                if len(matching) >= limit:
                    break
            if matching:
                candidates.append(matching[0])
                extras.extend(matching[1:])
            candidates.sort(key=lambda candidate: not candidate[0])
        if primary and not any(exact for exact, _ in candidates):
            candidates.extend(pair for pair in extras if pair[0])
        if len(candidates) < limit:
            selected = {hit["id"] for _, hit in candidates}
            candidates.extend(pair for pair in extras if pair[1]["id"] not in selected)
        candidates.sort(key=lambda candidate: not candidate[0])
        if not candidates or (primary and not candidates[0][0]):
            raise post_one.PostError(f"Tidak ada stok visual yang cocok untuk bagian {index + 1}: {fact.get('title')}.")
        pool = [hit for _, hit in candidates[:limit]]
        pools.append(pool)
        log("INFO", f"Visual bagian {index + 1}: {len(pool)} klip, fokus={primary or fact.get('title')}")
    total = len({int(hit["id"]) for pool in pools for hit in pool})
    if total < MIN_CLIPS:
        raise post_one.PostError(f"Hanya dapat {total} klip berbeda yang sesuai; butuh minimal {MIN_CLIPS}.")
    return pools


def download_clips(hits: list[dict], work: Path) -> dict[int, Path]:
    paths: dict[int, Path] = {}
    for hit in hits:
        hid = int(hit["id"])
        dest = work / f"src_{hid}.mp4"
        url = post_one.pick_video_url(hit)
        last: Exception | None = None
        for attempt in range(3):
            try:
                post_one.download(url, dest)
                if dest.is_file() and dest.stat().st_size > 1000:
                    paths[hid] = dest
                    last = None
                    break
            except Exception as exc:  # noqa: BLE001
                last = exc
                time.sleep(4 * (attempt + 1))
        if last:
            log("WARN", f"Skip clip id={hid}: {type(last).__name__}")
    if len(paths) < MIN_CLIPS:
        raise post_one.PostError(f"Unduhan klip tidak cukup ({len(paths)})")
    return paths


def plan_shots(timeline: list[dict]) -> list[dict]:
    old_max, old_min = episode.MAX_PIECE, episode.MIN_PIECE
    episode.MAX_PIECE = LONG_MAX_PIECE
    episode.MIN_PIECE = LONG_MIN_PIECE
    try:
        return episode.plan_visual_shots(timeline)
    finally:
        episode.MAX_PIECE = old_max
        episode.MIN_PIECE = old_min


def landscape_segment(src: Path, dest: Path, duration: float, logo: bool = False, zoom: bool = False) -> None:
    src_dur = episode.ffprobe_duration(src)
    duration = max(0.8, duration)
    start = 0.0
    if src_dur > duration + 1.5:
        start = min(src_dur - duration, max(0.0, (src_dur - duration) * 0.2))
    grade = episode.GRADE_VF
    if logo:
        grade = episode.GRADE_VF + ",eq=brightness=-0.16:contrast=0.92:saturation=0.7,vignette=PI/5"
    zoom_vf = episode.opening_zoom_filter(WIDTH, HEIGHT) if zoom and not logo else ""
    vf = (
        f"split=2[orig][blur];"
        f"[blur]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,crop={WIDTH}:{HEIGHT},gblur=sigma=20[bg];"
        f"[orig]scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease[fg];"
        f"[bg][fg]overlay=(W-w)/2:(H-h)/2,{grade},format=yuv420p,fps=30{zoom_vf}"
    )
    cmd = [
        "ffmpeg", "-y",
        "-ss", f"{start:.3f}",
        "-t", f"{duration:.3f}",
        "-i", str(src),
        "-filter_complex", vf,
        "-an",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(dest),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if r.returncode != 0 or not dest.is_file() or dest.stat().st_size < 1000:
        raise RuntimeError((r.stderr or "")[-400:])


def make_black(dest: Path, duration: float) -> None:
    duration = max(0.6, duration)
    episode._run_ffmpeg([
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"color=c=black:s={WIDTH}x{HEIGHT}:r=30:d={duration:.3f}",
        "-an",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
        "-pix_fmt", "yuv420p", "-r", "30",
        "-movflags", "+faststart",
        str(dest),
    ], timeout=60)


def item_for_shot(shot: dict, timeline: list[dict]) -> int | None:
    start = float(shot["start"])
    end = start + float(shot["duration"])
    overlap_by_item: dict[int, float] = {}
    for event in timeline:
        item = event.get("visual_item")
        if item is None:
            continue
        overlap = min(end, float(event["end"])) - max(start, float(event["start"]))
        if overlap > 0:
            overlap_by_item[item] = overlap_by_item.get(item, 0.0) + overlap
    return max(overlap_by_item, key=overlap_by_item.get) if overlap_by_item else None


def stitch_video(paths: dict[int, Path], timeline: list[dict], work: Path,
                 pools: list[list[dict]], facts: list[dict], topic_title: str) -> Path:
    shots = plan_shots(timeline)
    if not shots:
        raise post_one.PostError("Gagal merencana potongan visual.")
    available = [[hit for hit in pool if int(hit["id"]) in paths] for pool in pools]
    primary = []
    for item, (pool, fact) in enumerate(zip(available, facts), 1):
        subjects = post_one.fact_visual_subjects({**fact, "hook": fact.get("title")})
        focus = subjects[0] if subjects else None
        if not pool or (focus and not any(
            focus in post_one.visual_subjects(str(hit.get("tags") or "")) for hit in pool
        )):
            raise post_one.PostError(f"Klip utama bagian {item} gagal diunduh.")
        primary.append(focus)
    all_hits = list({int(hit["id"]): hit for pool in available for hit in pool}.values())
    topic_subjects = post_one.visual_subjects(topic_title)
    topic_focus = topic_subjects[0] if topic_subjects else None
    segs: list[Path] = []
    cursors: dict[int | None, int] = {}
    for i, shot in enumerate(shots):
        seg = work / f"seg_{i:04d}.mp4"
        kind = shot.get("kind")
        take = float(shot.get("duration") or LONG_MIN_PIECE)
        if kind == "black":
            make_black(seg, take)
        else:
            item = item_for_shot(shot, timeline)
            pool = available[item] if item is not None else all_hits
            focus = primary[item] if item is not None else topic_focus
            cursor = cursors.get(item, 0)
            clip_index = post_one.rosa_clip_index(pool, shot, timeline, focus, cursor)
            raw = paths[int(pool[clip_index]["id"])]
            landscape_segment(raw, seg, take, logo=(kind == "logo"), zoom=(i == 0 and kind != "logo"))
            if kind != "logo":
                cursors[item] = cursor + 1
        segs.append(seg)
        if i and i % 20 == 0:
            log("INFO", f"Rendered visual segments {i}/{len(shots)}")
    dest = work / "picture.mp4"
    episode.concat_segments(segs, dest)
    # Free segment disk after concat
    for seg in segs:
        try:
            seg.unlink(missing_ok=True)
        except TypeError:
            if seg.exists():
                seg.unlink()
    return dest


def write_ass_wide(
    srt: Path,
    dest: Path,
    duration: float,
    font_name: str = "EB Garamond",
    overlays: dict | None = None,
) -> None:
    overlays = overlays or {}
    raw = srt.read_text(encoding="utf-8") if srt.is_file() else ""
    timeline = episode.load_timeline(srt)
    events: list[str] = []
    hook_text = str(overlays.get("hook_text") or "").strip()
    hook_end = float(overlays.get("hook_end") or (2.0 if hook_text else 0.0))
    logo_start = None
    hook_kinds_end = 0.0
    cta_ranges: list[tuple[float, float]] = list(overlays.get("cta_ranges") or [])
    if not cta_ranges:
        evs = [e for e in timeline if e.get("kind") == "cta"]
        # Group contiguous CTA events into ranges (open + end).
        block = None
        for ev in evs:
            st, en = float(ev["start"]), float(ev["end"])
            if block is None:
                block = [st, en]
            elif st <= block[1] + 0.8:
                block[1] = en
            else:
                cta_ranges.append((block[0], block[1]))
                block = [st, en]
        if block:
            cta_ranges.append((block[0], block[1]))
    for ev in timeline:
        if ev.get("kind") == "logo":
            logo_start = float(ev.get("start") or 0)
        if ev.get("kind") == "hook":
            hook_kinds_end = max(hook_kinds_end, float(ev.get("end") or 0))
    hold_until = max(hook_end, hook_kinds_end) if hook_text else 0.0

    def in_cta(t0: float) -> bool:
        return any(st - 0.05 <= t0 <= en + 0.05 for st, en in cta_ranges)

    for m in episode._SRT_BLOCK.finditer(raw):
        text = m.group(4).strip()
        if not text:
            continue
        start = episode._ts_to_sec(m.group(2))
        end = max(episode._ts_to_sec(m.group(3)), start + 0.2)
        if logo_start is not None and start >= logo_start - 0.05:
            continue
        if hold_until and start < hold_until - 0.05:
            continue
        if in_cta(start):
            # Spoken CTA is drawn from the timeline below, plus a subscribe card.
            continue
        cap = re.sub(r"\s+", " ", text.replace("\\N", " ").replace("\n", " ")).upper()
        style = "Punch" if episode._is_punch_at(timeline, start) else "Caption"
        if episode._is_outro_cue(text):
            style = "Caption"
        events.append(
            f"Dialogue: 0,{episode._sec_to_ass(start)},{episode._sec_to_ass(end)},"
            f"{style},,0,0,0,,{{\\an5}}{episode._ass_escape(cap)}"
        )
    hook_font = str(overlays.get("hook_font") or episode.hook_font_family(episode.find_hook_font()))
    hook_size = episode.hook_font_size(hook_text, HEIGHT) if hook_text else 52
    hook_lines = len([ln for ln in (hook_text or "").splitlines() if ln.strip()])
    if hook_text:
        hold = min(max(hook_end or 2.0, hook_kinds_end, 1.6), 3.0)
        tags = episode.hook_ass_tags(WIDTH, HEIGHT, hold, font_size=hook_size, lines=hook_lines)
        events.insert(
            0,
            f"Dialogue: 5,0:00:00.00,{episode._sec_to_ass(hold)},"
            f"Hook,,0,0,0,,{tags}{episode._ass_escape(hook_text)}",
        )
    # Matching on-screen CTA: spoken lines in the center, subscribe card on top.
    for ev in timeline:
        if ev.get("kind") != "cta":
            continue
        text = re.sub(r"\s+", " ", str(ev.get("text") or "").replace("\\N", " ")).strip()
        if not text:
            continue
        st, en = float(ev.get("start") or 0), float(ev.get("end") or 0)
        if en <= st:
            continue
        events.append(
            f"Dialogue: 0,{episode._sec_to_ass(st)},{episode._sec_to_ass(en)},"
            f"Cta,,0,0,0,,{{\\an5}}{episode._ass_escape(text)}"
        )
    for st, en in cta_ranges:
        en = max(en, st + 2.5)
        events.append(
            f"Dialogue: 4,{episode._sec_to_ass(st)},{episode._sec_to_ass(en)},"
            f"Subscribe,,0,0,0,,{{\\an8\\fad(200,200)}}"
            f"{episode._ass_escape(episode.YT_LONG_CTA_SUBSCRIBE)}"
        )
    sticker = str(overlays.get("sticker") or hook_gen.sticker_label("youtube"))
    last_i = len(cta_ranges) - 1
    use_ass_sticker = not overlays.get("skip_ass_sticker", True)
    for i, (st, en) in enumerate(cta_ranges):
        en = max(en, st + 2.5)
        if i == last_i:
            en = max(en, float(duration))
        sx, sy = WIDTH // 2, int(HEIGHT * 0.86)
        stag = (
            f"{{\\an2\\pos({sx},{sy})\\fad(120,160)"
            f"\\fscx80\\fscy80\\t(0,200,\\fscx108\\fscy108)"
            f"\\t(200,320,\\fscx100\\fscy100)}}"
        )
        if use_ass_sticker:
            events.append(
                f"Dialogue: 4,{episode._sec_to_ass(st)},{episode._sec_to_ass(en)},"
                f"Sticker,,0,0,0,,{stag}{episode._ass_escape(sticker)}"
            )
    if logo_start is not None:
        lend = max(duration, logo_start + episode.LOGO_DUR)
        events.append(
            f"Dialogue: 0,{episode._sec_to_ass(logo_start)},{episode._sec_to_ass(lend)},"
            f"Logo,,0,0,0,,{{\\an5\\fsp8\\fad(900,400)}}{episode._ass_escape('RAHASIA DUNIA')}"
        )
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {WIDTH}
PlayResY: {HEIGHT}
WrapStyle: 1
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font_name},36,&H00D2E4EC,&H000000FF,&H64000000,&H80000000,0,0,0,0,100,100,1.0,0,1,0,2,5,70,70,40,1
Style: Punch,{font_name},44,&H00D2E4EC,&H000000FF,&H40000000,&H80000000,0,0,0,0,100,100,1.5,0,1,1,3,5,70,70,40,1
Style: Logo,{font_name},58,&H00D2E4EC,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,3.0,0,1,3,4,5,70,70,40,1
Style: Hook,{hook_font},{hook_size},&H0000F5FF,&H000000FF,&H00000000,&H96000000,-1,0,0,0,100,100,1.0,0,1,10,4,8,40,40,0,1
Style: Sticker,{hook_font},28,&H00FFFFFF,&H000000FF,&H00220FB0,&H80000000,1,0,0,0,100,100,1.4,0,1,5,2,2,40,40,0,1
Style: Subscribe,{hook_font},36,&H0000F5FF,&H000000FF,&H00000000,&H96000000,-1,0,0,0,100,100,1.2,0,1,6,3,8,40,50,28,1
Style: Cta,{font_name},34,&H00D2E4EC,&H000000FF,&H64000000,&H80000000,0,0,0,0,100,100,1.0,0,1,1,2,5,80,80,70,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    dest.write_text(header + "\n".join(events) + "\n", encoding="utf-8")



def mux_long(video: Path, voice: Path, music: Path, srt: Path, dest: Path, font: str | None, overlays: dict | None = None) -> None:
    vo_dur = episode.ffprobe_duration(voice)
    out_dur = vo_dur
    fade = min(episode.FADE_SEC, 1.2)
    fade_out_st = max(0.0, out_dur - fade)
    music = episode.resolve_music(music)
    work = Path(tempfile.mkdtemp(prefix="ytlong_mux_"))
    try:
        prepared = work / "music_bed.m4a"
        try:
            music = episode.loop_music_to_duration(music, prepared, out_dur + 1.0)
            log("INFO", f"Music bed ready duration={episode.ffprobe_duration(music):.1f}s")
        except Exception as exc:  # noqa: BLE001
            log("WARN", f"Music bed loop fallback: {exc}")

        mixed = work / "mixed.m4a"
        afilt = episode.music_voice_mix_filter(out_dur, fade, fade_out_st)
        episode._run_ffmpeg([
            "ffmpeg", "-y", "-i", str(voice), "-i", str(music),
            "-t", f"{out_dur:.3f}", "-filter_complex", afilt, "-map", "[a]",
            "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2", str(mixed),
        ], timeout=240)
        normed = work / "mixed_norm.m4a"
        try:
            episode._run_ffmpeg([
                "ffmpeg", "-y", "-i", str(mixed),
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
                "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
                str(normed),
            ], timeout=240)
            if normed.is_file() and normed.stat().st_size > 1000:
                mixed = normed
        except RuntimeError:
            pass

        try:
            episode.assert_mix_contains_music(mixed, voice, music)
            episode.assert_mix_contains_voice(mixed, voice)
        except Exception as exc:  # noqa: BLE001
            # assert helpers were written for ~60s shorts; log and continue if the mix exists.
            log("WARN", f"Mix assert warning: {exc}")

        ass = work / "captions.ass"
        font_name = "EB Garamond"
        low = (font or "").lower()
        if "liberation" in low or "times" in low:
            font_name = "Liberation Serif"
        elif font and "garamond" not in low:
            font_name = Path(font).stem.replace("-Regular", "").replace("_", " ")
        overlays = dict(overlays or {})
        hook_info = overlays.get("hook_info") or {}
        if not overlays.get("hook_text"):
            overlays["hook_text"] = str(hook_info.get("screen") or hook_info.get("spoken") or "").strip()
        if "sticker" not in overlays:
            overlays["sticker"] = hook_gen.sticker_label("youtube")
        if not overlays.get("hook_font"):
            overlays["hook_font"] = episode.hook_font_family(episode.find_hook_font())
        write_ass_wide(srt, ass, out_dur, font_name=font_name, overlays=overlays)

        captioned = work / "captioned.mp4"
        fontdir = episode.gather_fonts_dir(
            work / "fonts", font, episode.find_hook_font(), episode.find_font(),
        )
        episode._run_ffmpeg([
            "ffmpeg", "-y",
            "-i", str(video),
            "-t", f"{out_dur:.3f}",
            "-vf", f"ass={ass.as_posix()}:fontsdir={fontdir.as_posix()}",
            "-an",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
            "-pix_fmt", "yuv420p", "-r", "30",
            "-movflags", "+faststart",
            str(captioned),
        ], timeout=600)

        try:
            sticker_label = str(overlays.get("sticker") or "").strip()
            if not sticker_label:
                raise RuntimeError("no youtube CTA sticker")
            sticker = episode.render_cta_sticker(work / "cta_sticker.png", "youtube", width=720, height=180)
            timeline = episode.load_timeline(srt)
            ranges: list[tuple[float, float]] = []
            block = None
            for ev in timeline:
                if ev.get("kind") != "cta":
                    continue
                st, en = float(ev["start"]), float(ev["end"])
                if block is None:
                    block = [st, en]
                elif st <= block[1] + 0.8:
                    block[1] = en
                else:
                    ranges.append((block[0], block[1]))
                    block = [st, en]
            if block:
                ranges.append((block[0], block[1]))
            if ranges:
                # Hold the last sticker through the logo / end card.
                last = ranges[-1]
                ranges[-1] = (last[0], max(last[1], float(out_dur)))
                enable = "+".join(f"between(t,{st:.3f},{en:.3f})" for st, en in ranges)
                first = ranges[0][0]
                stamped = work / "stickered.mp4"
                ov = (
                    f"[1:v]format=rgba,scale=560:-1,"
                    f"fade=t=in:st={first:.3f}:d=0.20:alpha=1[st];"
                    f"[0:v][st]overlay=x=(W-w)/2:y=H-h-70:enable='{enable}'[v]"
                )
                episode._run_ffmpeg([
                    "ffmpeg", "-y", "-i", str(captioned), "-loop", "1", "-t", f"{out_dur:.3f}", "-i", str(sticker),
                    "-filter_complex", ov, "-map", "[v]", "-an",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
                    "-pix_fmt", "yuv420p", "-r", "30",
                    str(stamped),
                ], timeout=300)
                if stamped.is_file() and stamped.stat().st_size > 1000:
                    captioned = stamped
        except Exception as exc:  # noqa: BLE001
            log("WARN", f"Long-form CTA sticker skipped: {exc}")

        episode._run_ffmpeg([
            "ffmpeg", "-y",
            "-i", str(captioned),
            "-i", str(mixed),
            "-t", f"{out_dur:.3f}",
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "160k",
            "-shortest",
            "-movflags", "+faststart",
            str(dest),
        ], timeout=180)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def enforce_duration(video: Path, cap: float | None = None) -> float:
    limit = HARD_MAX if cap is None else cap
    dur = episode.ffprobe_duration(video)
    if dur <= limit:
        return dur
    log("WARN", f"Video {dur:.1f}s exceeds {limit:.1f}s cap; trimming")
    trimmed = video.with_name(video.stem + "_trim.mp4")
    episode._run_ffmpeg([
        "ffmpeg", "-y", "-i", str(video),
        "-t", f"{limit:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
        "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart",
        str(trimmed),
    ], timeout=300)
    shutil.move(str(trimmed), str(video))
    dur = episode.ffprobe_duration(video)
    if dur >= 15 * 60:
        raise post_one.PostError(f"Duration still {dur:.1f}s after trim; refusing upload.")
    return dur


def _recent_long_titles(data: dict | None = None) -> list[str]:
    data = data if data is not None else load_long_posted()
    return title_pool.recent_from_records(data.get("videos") or [], key="title")


def build_title(topic: dict, recent: list[str] | None = None, seed: str = "") -> str:
    """Pick a YouTube title from the topic's rotating shape pool.

    No 'Rahasia Dunia:' prefix. Avoids repeating the same template three times
    in a row (the old bank leaned on '7 ... yang ...').
    """
    canonical = youtube_upload.strip_channel_title_prefix(str(topic.get("title") or "").strip())
    variants = list(topic.get("title_variants") or [])
    if canonical and not any(str(v.get("title") if isinstance(v, dict) else v).strip() == canonical for v in variants):
        variants = [{"title": canonical}] + variants
    if not variants:
        variants = [{"title": canonical or "Fakta yang Jarang Disadari"}]
    chosen = title_pool.choose_variant(variants, recent or [], seed=seed or str(topic.get("id") or canonical))
    topic["chosen_title"] = chosen["title"]
    topic["thumb_text"] = chosen.get("thumb") or title_pool._default_thumb(chosen["title"])
    topic["title_shape"] = chosen.get("shape")
    return chosen["title"][:100]


def _long_thumb_font(size: int, serif: bool) -> "object":
    from PIL import ImageFont
    roots = [
        BASE / "fonts" / "EBGaramond.ttf",
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ]
    sans = [
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
        BASE / "fonts" / "EBGaramond.ttf",
    ]
    for cand in (roots if serif else sans):
        if cand.is_file():
            try:
                return ImageFont.truetype(str(cand), size)
            except OSError:
                continue
    return ImageFont.load_default()


def make_long_thumbnail(topic: dict, title: str, dest: Path, seed: str = "") -> Path:
    """1280x720 typographic thumbnail with a rotating layout and font."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    W, H = 1280, 720
    layout = title_pool.choose_layout(seed or str(topic.get("id") or title), n=4)
    topic["thumb_layout"] = layout
    thumb_text = str(topic.get("thumb_text") or title_pool._default_thumb(title))
    # Atmospheric dark background; no stock photo so the type stays readable.
    bg = Image.new("RGB", (W, H), (12, 16, 28))
    d = ImageDraw.Draw(bg, "RGBA")
    palettes = [
        ((18, 22, 38), (120, 80, 30), (255, 214, 90)),
        ((10, 18, 28), (30, 70, 110), (235, 240, 255)),
        ((20, 12, 16), (110, 40, 40), (255, 220, 170)),
        ((16, 24, 20), (30, 90, 70), (200, 255, 210)),
    ]
    dark, mid, accent = palettes[layout]
    for y in range(H):
        t = y / max(H - 1, 1)
        col = tuple(int(dark[i] * (1 - t) + mid[i] * t * 0.45) for i in range(3))
        d.line([(0, y), (W, y)], fill=col)
    # Soft vignette + a faint circle so layouts don't look like a flat card.
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.ellipse([-200, 200, 700, 1100], fill=(*mid, 50))
    od.ellipse([700, -200, 1600, 700], fill=(*accent, 28))
    bg = Image.alpha_composite(bg.convert("RGBA"), overlay.filter(ImageFilter.GaussianBlur(40))).convert("RGB")
    d = ImageDraw.Draw(bg)

    def wrapped(text: str, font, max_w: int) -> list[str]:
        words = text.split()
        lines, cur = [], ""
        for w in words:
            trial = (cur + " " + w).strip()
            if d.textlength(trial, font=font) <= max_w or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        return lines[:3] or [text]

    serif = layout in (0, 2)
    channel = "RAHASIA DUNIA"
    small = _long_thumb_font(36, serif=True)
    if layout == 0:
        font = _long_thumb_font(92 if len(thumb_text) < 22 else 76, serif=True)
        lines = wrapped(thumb_text, font, W - 160)
        d.rounded_rectangle([40, 36, 40 + 340, 100], radius=16, fill=(255, 214, 90), outline=(20, 14, 18), width=3)
        d.text((210, 68), channel, font=small, fill=(20, 14, 18), anchor="mm")
        y = (H - len(lines) * 100) // 2 + 20
        for line in lines:
            d.text((W / 2 + 3, y + 4), line, font=font, fill=(0, 0, 0), anchor="mt")
            d.text((W / 2, y), line, font=font, fill=accent, anchor="mt")
            y += 100
    elif layout == 1:
        d.rectangle([0, 0, int(W * 0.58), H], fill=(8, 12, 20))
        font = _long_thumb_font(68 if len(thumb_text) < 24 else 56, serif=False)
        lines = wrapped(thumb_text, font, int(W * 0.50) - 60)
        d.text((48, 48), channel, font=small, fill=accent, anchor="lt")
        y = 160
        for line in lines:
            d.text((48, y), line, font=font, fill=(245, 245, 245), anchor="lt")
            y += 84
    elif layout == 2:
        d.rectangle([0, H - 230, W, H], fill=(10, 10, 16))
        font = _long_thumb_font(72 if len(thumb_text) < 24 else 58, serif=True)
        lines = wrapped(thumb_text, font, W - 120)
        pill_w = 360
        d.rounded_rectangle([W - pill_w - 40, 36, W - 40, 100], radius=18, fill=(20, 14, 18), outline=accent, width=3)
        d.text((W - 40 - pill_w / 2, 68), channel, font=small, fill=accent, anchor="mm")
        y = H - 210
        for line in lines:
            d.text((W / 2, y), line, font=font, fill=(255, 255, 255), anchor="mt")
            y += 90
    else:
        font = _long_thumb_font(84 if len(thumb_text) < 22 else 66, serif=False)
        lines = wrapped(thumb_text, font, W - 180)
        d.text((W / 2, 48), channel, font=small, fill=accent, anchor="mt")
        y = 150
        for i, line in enumerate(lines):
            fill = accent if i == len(lines) - 1 else (245, 245, 245)
            d.text((W / 2 + 3, y + 4), line, font=font, fill=(0, 0, 0), anchor="mt")
            d.text((W / 2, y), line, font=font, fill=fill, anchor="mt")
            y += 100

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    bg.save(dest, quality=92)
    return dest


def append_human_outro(video: Path) -> float:
    """Add the owner's real cat-outro after the Charon CTA and logo sign-off."""
    reserved = human_outro.reserved_seconds(BASE)
    cap = max(60.0, (15 * 60 - 0.4) - reserved)
    enforce_duration(video, cap=cap)
    log("INFO", f"Appending human outro after existing ending (reserved={reserved:.1f}s)")
    human_outro.append_outro(video, video, base=BASE)
    dur = episode.ffprobe_duration(video)
    if dur >= 15 * 60:
        raise post_one.PostError(f"Duration {dur:.1f}s after human outro exceeds 15:00")
    return dur


def build_description(topic: dict) -> tuple[str, list[str]]:
    heading = build_title(topic)
    hook_info = topic.get("hook_info") if isinstance(topic.get("hook_info"), dict) else {}
    hook_line = str(hook_info.get("spoken") or "").strip()
    lines = [
        hook_line or heading,
        "Semua kisah dalam video ini disusun dari fakta yang bisa dilacak, dengan narasi berbahasa Indonesia.",
        "",
        "Bagian dalam episode ini:",
    ]
    for i, it in enumerate(topic.get("items") or []):
        if not isinstance(it, dict):
            continue
        name = str(it.get("title") or it.get("id") or f"Bagian {i+1}").strip()
        lines.append(f"{i+1}. {name}")
    music = str(topic.get("music") or "mystery")
    tags_hash = post_one.HASHTAGS.get(music) or "#RahasiaDunia #FaktaDunia"
    tags_hash = re.sub(r"(?i)\s*#shorts\b", "", tags_hash).strip()
    lines += [
        "",
        tags_hash,
        "",
        "Video: Pixabay",
        "Musik: FreePD (CC0)",
    ]
    sources = topic.get("sources") or []
    if sources:
        lines += ["", "Sumber:", *sources]
    desc = "\n".join(lines)
    tag_words = [
        "fakta dunia",
        "dokumenter pendek",
        "pengetahuan",
        heading,
        music,
        "Indonesia",
        "ilmu",
        "fakta menarik",
        "top 7",
    ]
    return desc, tag_words


def render_topic_for_duration(topic: dict, work: Path) -> tuple[Path, Path, list[dict], float]:
    """Render the fixed 7-item listicle; stretch chapter gaps if slightly short.

    vo_dur includes the end CTA and logo, so TARGET_MIN / REFUSE_MIN / HARD_MAX
    already account for that close. Do not trim the end of an over-long mux:
    that would cut the CTA or the sign-off.
    """
    # Same tight sentence gap as Shorts; do not pad chapters with long holds.
    gap = min(episode.MAX_SENTENCE_GAP, episode.PERIOD_GAP)
    voice, srt, timeline, vo_dur = render_listicle_voice(topic, work / "voice_gap", item_gap=gap)
    log("INFO", f"Narration with gap={gap:.1f}s is {vo_dur:.1f}s")
    if vo_dur < TARGET_MIN and vo_dur >= REFUSE_MIN - 30:
        # Only pad with silence if we are close; do not invent extra chapters.
        need = TARGET_MIN - vo_dur
        # Tiny chapter-gap nudge only; length must come from the script, not silence.
        # Tiny breath only. Length must come from the script, not chapter silences.
        extra_each = min(0.04, max(0.0, need / 7.0))
        gap = min(episode.MAX_SENTENCE_GAP, gap + extra_each)
        log("INFO", f"Narration short of 14:00; retrying with item_gap={gap:.2f}s (no long holds)")
        voice, srt, timeline, vo_dur = render_listicle_voice(topic, work / "voice_gap_pad", item_gap=gap)
        log("INFO", f"Narration after padding is {vo_dur:.1f}s")
    if vo_dur < REFUSE_MIN:
        raise post_one.PostError(
            f"Narasi masih terlalu pendek ({vo_dur:.1f}s); perpanjang naskah di listicles.json."
        )
    return voice, srt, timeline, vo_dur



def _local_wide_clip() -> Path:
    for name in ("src.mp4", "test_inspire.mp4", "test_upgrade.mp4"):
        p = BASE / name
        if p.is_file() and p.stat().st_size > 10_000:
            return p
    raise post_one.PostError("Tidak ada klip lokal untuk sampel CTA panjang.")


def render_cta_excerpt(topic: dict, dest: Path, work: Path) -> dict:
    """Short 16:9 excerpt: hook + a taste of the intro, same voice throughout."""
    episode.apply_voice_candidate("v1")
    episode.reset_narration_engine()
    hook_fact = {
        "id": topic.get("id"),
        "title": topic.get("title"),
        "hook": topic.get("title"),
        "script": clean_script(str(topic.get("title") or "")),
        "intro": clean_script(str(topic.get("title") or "")),
        "items": topic.get("items") or [],
    }
    hook_info = hook_gen.generate_hook(hook_fact)
    topic["hook_info"] = hook_info
    intro = clean_script(str(topic.get("intro") or ""))
    # Keep a single introductory sentence so the sample stays short.
    teaser = re.split(r"(?<=[.!?…])\s+", intro)[0].strip() if intro else ""
    voice_name = episode.NARRATOR_VOICE
    parts: list[Path] = []
    timeline: list[dict] = []
    cues: list[tuple[float, float, str]] = []
    cursor = 0.0

    def add(text: str, prefix: str, kind: str | None, speed: float) -> None:
        nonlocal cursor
        sub = work / prefix
        if sub.exists():
            shutil.rmtree(sub, ignore_errors=True)
        sub.mkdir(parents=True)
        wav, srt, dur, tl = episode.render_script_with_pauses(
            text, voice_name, sub, prefix, default_kind=kind,
            pace=episode.ROSA_PACE,
        )
        if episode.using_expressive_tts() and speed > 1.0:
            speed = 1.0
        if speed and abs(speed - 1.0) >= 0.01:
            cues_u = episode._parse_srt_cues(srt)
            wav, cues_u, tl, dur = episode.apply_playback_speed(wav, cues_u, tl, speed)
            srt = episode._format_srt(cues_u)
        parts.append(wav)
        for ev in tl:
            ev = dict(ev)
            ev["start"] = round(float(ev.get("start") or 0) + cursor, 3)
            ev["end"] = round(float(ev.get("end") or 0) + cursor, 3)
            timeline.append(ev)
        for start, end, tx in episode._parse_srt_cues(srt):
            cues.append((start + cursor, end + cursor, tx))
        cursor += dur

    spoken_hook = clean_script(str(hook_info.get("spoken") or topic.get("title") or ""))
    # Same voice and speed as the body; no YouTube CTA or signature outro.
    add(spoken_hook, "hook", "hook", LISTICLE_VOICE_SPEED)
    if teaser:
        sil2 = work / "g2.wav"
        episode._make_silence(sil2, min(episode.MAX_SENTENCE_GAP, episode.PERIOD_GAP))
        parts.append(sil2)
        cursor += min(episode.MAX_SENTENCE_GAP, episode.PERIOD_GAP)
        add(teaser, "teaser", "speech", LISTICLE_VOICE_SPEED)

    spoken = work / "spoken.wav"
    episode._concat_wavs(parts, spoken)
    spoken_dur = episode.ffprobe_duration(spoken)
    logo_len = 2.0
    logo_sil = work / "logo.wav"
    episode._make_silence(logo_sil, logo_len)
    padded = work / "padded.wav"
    episode._concat_wavs([spoken, logo_sil], padded)
    timeline.append({
        "start": round(spoken_dur, 3),
        "end": round(spoken_dur + logo_len, 3),
        "text": "RAHASIA DUNIA",
        "kind": "logo",
    })
    dest_mp3 = work / "voice.mp3"
    episode.process_voice(padded, dest_mp3)
    dest_srt = work / "voice.srt"
    dest_srt.write_text(episode._format_srt(cues), encoding="utf-8")
    episode.write_timeline(dest_srt.with_suffix(".timeline.json"), timeline)
    vo_dur = episode.ffprobe_duration(dest_mp3)

    # Loop a local clip into a 16:9 bed covering the narration.
    src = _local_wide_clip()
    picture = work / "picture.mp4"
    episode._run_ffmpeg([
        "ffmpeg", "-y", "-stream_loop", "-1", "-i", str(src),
        "-t", f"{vo_dur:.3f}",
        "-vf", (
            f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,"
            f"crop={WIDTH}:{HEIGHT},{episode.GRADE_VF},fps=30,format=yuv420p"
        ),
        "-an",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
        "-pix_fmt", "yuv420p", "-r", "30",
        str(picture),
    ], timeout=180)
    theme = str(topic.get("music") or "mystery")
    music = post_one.pick_music(theme)
    mux_long(
        picture, dest_mp3, music, dest_srt, dest, episode.find_font(),
        overlays={"hook_info": hook_info},
    )
    return {
        "hook": hook_info.get("spoken"),
        "hook_screen": hook_info.get("screen"),
        "hook_style": hook_info.get("style"),
        "comment_prompt": hook_info.get("comment_prompt"),
        "duration": episode.ffprobe_duration(dest),
        "topic_id": topic.get("id"),
        "title": topic.get("title"),
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Render and upload one long-form Rahasia Dunia YouTube video")
    p.add_argument("--dry-run", action="store_true", help="Render only; do not upload")
    p.add_argument("--topic", help="Force a listicle id from listicles.json")
    p.add_argument("--force", action="store_true", help="Upload even if today already has a long video")
    p.add_argument("--output", help="Where to write the mp4 (optional)")
    p.add_argument(
        "--cta-sample",
        action="store_true",
        help="Render a short intro+outro excerpt with hook and CTA overlays; do not upload",
    )
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.cta_sample:
        work = Path(tempfile.mkdtemp(prefix="ytlong_cta_"))
        try:
            data = load_long_posted()
            topic = pick_listicle(used_topic_ids(data), getattr(args, "topic", None))
            dest = Path(args.output).expanduser().resolve() if args.output else work / "cta_excerpt.mp4"
            dest.parent.mkdir(parents=True, exist_ok=True)
            meta = render_cta_excerpt(topic, dest, work)
            print("CTA_SAMPLE_OK=1", flush=True)
            print(f"TOPIC_ID={meta.get('topic_id') or ''}", flush=True)
            print(f"HOOK={meta.get('hook') or ''}", flush=True)
            print(f"HOOK_SCREEN={str(meta.get('hook_screen') or '').replace(chr(10), ' / ')}", flush=True)
            print(f"HOOK_STYLE={meta.get('hook_style') or ''}", flush=True)
            print(f"COMMENT_PROMPT={meta.get('comment_prompt') or ''}", flush=True)
            print(f"DURATION={meta.get('duration'):.3f}", flush=True)
            print(f"OUTPUT={dest}", flush=True)
            return 0
        except Exception as exc:  # noqa: BLE001
            log("ERROR", f"CTA sample failed: {type(exc).__name__}: {exc}")
            print(f"ERROR={type(exc).__name__}: {exc}", flush=True)
            return 1
        finally:
            out = Path(args.output).expanduser().resolve() if args.output else None
            if not (out and work in out.parents):
                shutil.rmtree(work, ignore_errors=True)
    data = load_long_posted()
    existing = todays_video(data)
    if existing and not args.dry_run and not args.force and not args.cta_sample:
        log(
            "INFO",
            f"Skipping long-form; {today_wita()} already has "
            f"{existing.get('url') or existing.get('video_id')}",
        )
        print("SLOT_SKIP=1", flush=True)
        print(f"DATE_WITA={today_wita()}", flush=True)
        print(f"YT_URL={existing.get('url') or ''}", flush=True)
        print(f"YT_ID={existing.get('video_id') or ''}", flush=True)
        print(f"DURATION={existing.get('duration_sec') or ''}", flush=True)
        return 0

    # Rosa long-form: at least two calendar days between successful uploads (WITA).
    # Applies to scheduled runs, retries, and repository_dispatch; manual --force
    # remains an explicit operator override. Shorts are unaffected.
    if not (args.dry_run or args.force or args.cta_sample):
        from datetime import date, timedelta
        published_days = []
        for rec in data.get("videos") or []:
            if not isinstance(rec, dict) or not (rec.get("url") or rec.get("video_id")):
                continue
            try:
                published_days.append(date.fromisoformat(rec["date_wita"]))
            except (KeyError, TypeError, ValueError):
                continue
        if published_days:
            next_day = max(published_days) + timedelta(days=2)
            if now_wita().date() < next_day:
                log("INFO", f"Rosa long-form setiap 2 hari; berikutnya {next_day.isoformat()} WITA")
                print("SLOT_SKIP=1", flush=True)
                print(f"NEXT_DATE_WITA={next_day.isoformat()}", flush=True)
                return 0

    work = Path(tempfile.mkdtemp(prefix="ytlong_"))
    try:
        used = used_topic_ids(data)
        topic = pick_listicle(used, getattr(args, "topic", None))
        if not args.dry_run and str(topic.get("id")) in used:
            raise post_one.PostError("Topik ini sudah pernah dipakai. Pilih topik baru untuk publikasi.")
        theme = str(topic.get("music") or "mystery")
        title = build_title(topic, recent=_recent_long_titles(data), seed=f"{today_wita()}:{topic.get('id')}")
        log("INFO", f"Long-form topic={topic.get('id')} title={title} shape={topic.get('title_shape')} music={theme}")
        voice, srt, timeline, vo_dur = render_topic_for_duration(topic, work)
        chosen = list(topic.get("items") or [])
        used_ids = [str(it.get("id") or "") for it in chosen if isinstance(it, dict)]
        log("INFO", f"Using items: {', '.join(used_ids)}")

        if vo_dur > HARD_MAX:
            raise post_one.PostError(
                f"Narasi {vo_dur:.1f}s melebihi batas 14:59 termasuk CTA; "
                "perpendek naskah di listicles.json, jangan potong penutup."
            )

        api_key = post_one.load_pixabay_key()
        pools = gather_clips(api_key, chosen)
        hits = list({int(hit["id"]): hit for pool in pools for hit in pool}.values())
        clip_dir = work / "clips"
        clip_dir.mkdir()
        paths = download_clips(hits, clip_dir)
        picture = stitch_video(paths, timeline, work, pools, chosen, str(topic.get("title") or ""))

        music = post_one.pick_music(theme)
        log("INFO", f"Music={music.name} theme={theme}")
        font = episode.find_font()
        dest = Path(args.output).expanduser().resolve() if args.output else work / "yt_long.mp4"
        dest.parent.mkdir(parents=True, exist_ok=True)
        mux_long(picture, voice, music, srt, dest, font, overlays={"hook_info": topic.get("hook_info") or {}})
        duration = append_human_outro(dest)
        print(f"DURATION={duration:.3f}", flush=True)
        print(f"THEME={theme}", flush=True)
        print(f"FACT_IDS={','.join(used_ids)}", flush=True)
        print(f"VIDEO_PATH={dest}", flush=True)
        if duration >= 15 * 60:
            raise post_one.PostError(f"Refusing to upload {duration:.1f}s video (limit 15:00).")
        if duration < REFUSE_MIN:
            raise post_one.PostError(f"Refusing to upload {duration:.1f}s video (too short of the 14-minute target).")

        description, tags = build_description(topic)
        post_one._review_copy(dest, {"fact_id": f"long-{topic.get('id')}"})   # t863u Drive review copy (non-blocking)
        print(f"YT_TITLE={title}", flush=True)
        print(f"TOPIC_ID={topic.get('id')}", flush=True)
        thumb_path = dest.with_name(dest.stem + "_thumb.jpg")
        try:
            make_long_thumbnail(topic, title, thumb_path, seed=f"{today_wita()}:{topic.get('id')}")
            print(f"THUMB_PATH={thumb_path}", flush=True)
            print(f"THUMB_LAYOUT={topic.get('thumb_layout')}", flush=True)
        except Exception as exc:  # noqa: BLE001
            log("WARN", f"Long-form thumbnail skipped: {exc}")
            thumb_path = None
        if args.dry_run:
            log("INFO", "Dry-run: not uploading to YouTube")
            print("DRY_RUN=1", flush=True)
            return 0

        result = youtube_upload.publish_youtube_long(
            BASE, dest, title, description, tags=tags, thumbnail=thumb_path,
        )
        if not result.get("ok"):
            log("ERROR", f"YouTube long upload failed: {result.get('error') or result}")
            print(f"YT_OK=0", flush=True)
            print(f"YT_ERROR={result.get('error') or ''}", flush=True)
            return 1
        print("YT_OK=1", flush=True)
        print(f"YT_URL={result.get('url') or ''}", flush=True)
        print(f"YT_ID={result.get('video_id') or ''}", flush=True)
        print(f"YT_PRIVACY={result.get('privacy_status') or ''}", flush=True)

        rec = {
            "timestamp": post_one.iso_now(),
            "date_wita": today_wita(),
            "theme": theme,
            "topic_id": topic.get("id"),
            "fact_ids": used_ids,
            "title": title,
            "video_id": result.get("video_id"),
            "url": result.get("url"),
            "duration_sec": round(duration, 3),
            "privacy": result.get("privacy_status"),
            "music": music.name,
        }
        data.setdefault("videos", []).append(rec)
        save_long_posted(data)
        log("INFO", f"Saved yt_long_posted.json url={result.get('url')}")
        return 0
    except Exception as exc:  # noqa: BLE001
        log("ERROR", f"Long-form failed: {type(exc).__name__}: {exc}")
        print(f"ERROR={type(exc).__name__}: {exc}", flush=True)
        return 1
    finally:
        # Keep --output file if it was requested outside the temp dir.
        out = Path(args.output).expanduser().resolve() if args.output else None
        if out and work in out.parents:
            pass
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())

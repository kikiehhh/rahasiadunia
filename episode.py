"""Build one original 9:16 episode: cinematic stock, Indonesian VO, centered serif captions."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import random
import re
import shutil
import tempfile
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

# Style: fascinating world-fact narration. Never clones a real person.
# Always Gemini TTS prebuilt voice Charon (Indonesian), same narrator in every
# video and every take. One fixed delivery style so timbre/volume/pitch/pace
# stay consistent. If Gemini quota is exhausted, delay and retry — do not
# switch to another actor mid-video or mid-channel (Edge only if ROSA_ALLOW_EDGE_TTS=1).
BASE = Path(__file__).resolve().parent
NARRATOR_VOICE = "id-ID-ArdiNeural"
FALLBACK_VOICE = "id-ID-GadisNeural"  # fallback only if Ardi fails
VOICES = (NARRATOR_VOICE, FALLBACK_VOICE)

# Signature two-beat follow-CTA. Exact wording requested 25 Nov 2026.
# Spoken phrase-by-phrase (commas and periods) with the same tight gaps as the body.
OUTRO_LINES = (
    "Jika kalian belum mengikuti kami, mungkin ini akan jadi terakhir kita bertemu.",
    "Tapi jika kalian sudah mengikuti kami, selamat, anda sedang berkembang setiap saat.",
)
OUTRO_TEXT = " ".join(OUTRO_LINES)
OUTRO_CAPTIONS = (
    (
        "Jika kalian belum\n"
        "mengikuti kami,\n"
        "mungkin ini akan jadi\n"
        "terakhir kita bertemu."
    ),
    (
        "Tapi jika kalian sudah\n"
        "mengikuti kami,\n"
        "selamat, anda sedang\n"
        "berkembang setiap saat."
    ),
)
# Previous outros, stripped from any leftover script text and still
# recognized as outro captions if they appear.
LEGACY_OUTRO_LINES = (
    (
        "Jika kamu belum mengikuti Rahasia Dunia, "
        "siapa tahu ini kali terakhir kita bertemu."
    ),
    (
        "Jika kamu sudah bersama Rahasia Dunia, "
        "selamat... kamu sedang tumbuh, setiap hari."
    ),
    "Jika kamu belum mengikuti Rahasia Dunia, siapa tahu ini kali terakhir kita bertemu.",
    "Jika kamu sudah bersama Rahasia Dunia, selamat... kamu sedang tumbuh, setiap hari.",
)
OUTRO_LINE_1 = OUTRO_LINES[0]
OUTRO_CAPTION = OUTRO_CAPTIONS[0]
OUTRO_GAP = 0.26
OUTRO_LINE_GAP = 0.26

# YouTube long-form end CTA only (inserted by yt_long.py after the script
# is assembled, never via a Gemini prompt). Never spoken on Shorts, Facebook,
# or TikTok. Exact wording requested 28 Nov 2026.
YT_LONG_CTA_TEXT = (
    "Kalau kamu belum mengikuti Rahasia Dunia, mungkin ini akan jadi yang terakhir kali kita bertemu. "
    "Tapi jika kamu sudah mengikuti Rahasia Dunia, selamat, kita berkembang setiap hari. "
    "Ingat, ilmu itu mahal dan akan berguna sepanjang hidup."
)
YT_LONG_CTA_SUBSCRIBE = "Ikuti Rahasia Dunia"

# Shared 9:16 cap. YouTube Shorts and many Reels now allow up to 3 minutes,
# but Facebook Reels and some Instagram accounts still cap at 90s, and one
# file is posted to every platform. Never time-stretch narration to fit;
# shrink the logo or trim the fact script instead.
LOGO_DUR = 3.6
MAX_TOTAL = 90.0
MIN_TOTAL = 50.0
VOICE_BUDGET = 88.5  # MAX_TOTAL minus a short logo hold
MIN_PIECE = 2.0
MAX_PIECE = 7.0
TARGET_CLIPS = (4, 8)
MIN_CLIPS = 4
MAX_CLIPS = 8
FADE_SEC = 1.2  # music fade-in only; picture cuts are hard
MUSIC_DUCK_DB = -11.0  # bed under the voice; sidechain ducks further, with a dry floor
MUSIC_SWELL_GAIN = 1.55  # ~+4 dB swell under the logo
VOICE_VOL = 1.0
# High-pass muddy rumble and carve 1-4 kHz so the voice stays crisp.
MUSIC_EQ = (
    "highpass=f=140,"
    "equalizer=f=250:t=q:w=1.0:g=-2.0,"
    "equalizer=f=1800:t=q:w=0.8:g=-7.0,"
    "equalizer=f=3000:t=q:w=0.8:g=-6.0,"
    "treble=g=1.0:f=8000:width_type=h:width=3000"
)

# Gentler than the old ratio=8 / release=220 chain, which could bury the bed
# in pauses. mix<1 keeps a floor of unducked music so a quiet loop point
# cannot drop the bed to silence (the ~0:56 dip on a 57s track).
SIDECHAIN_COMPRESS = (
    "sidechaincompress=threshold=0.08:ratio=4.5:attack=25:release=150:"
    "level_sc=1:makeup=1.2:mix=0.82"
)

# Conversational pauses stay tight so the voice does not stall between
# sentences. Same gaps for hook, body, punchline, CTA, and outro.
# Never time-stretch speech to close a gap.
COMMA_GAP = 0.18
PERIOD_GAP = 0.26
PUNCH_PRE_GAP = 0.28
OUTRO_COMMA_GAP = COMMA_GAP
OUTRO_PERIOD_GAP = PERIOD_GAP
SENTENCE_GAP = PERIOD_GAP  # backward-compatible alias
MAX_SENTENCE_GAP = 0.30

# Exact voice chain from the posted gurita / later YT Shorts
# (Ardi -13% / -10Hz), including the short room echo.
FACT_FX = (
    "highpass=f=80,"
    "lowpass=f=10000,"
    "bass=g=2.5:f=130:width_type=h:width=180,"
    "treble=g=-1:f=6500,"
    "acompressor=threshold=-18dB:ratio=2.5:attack=20:release=180:makeup=1.5,"
    "aecho=0.9:0.85:40:0.08,"
    "alimiter=limit=0.95,"
    "loudnorm=I=-14:TP=-1.5:LRA=11"
)

# Kept for the unused Remy candidate only.
STYLE_FX = (
    "highpass=f=80,"
    "equalizer=f=110:t=q:w=0.8:g=1.8,"
    "equalizer=f=320:t=q:w=1.0:g=-3.0,"
    "equalizer=f=4500:t=q:w=0.9:g=2.8,"
    "treble=g=1.2:f=5000:width_type=h:width=2500,"
    "acompressor=threshold=-18dB:ratio=2.0:attack=12:release=160:makeup=1.5,"
    "alimiter=limit=0.95,"
    "loudnorm=I=-16:TP=-1.5:LRA=8"
)

# Dark, slightly crushed, desaturated grade (style only).
GRADE_VF = (
    "eq=contrast=1.14:brightness=-0.07:saturation=0.52,"
    "colorlevels=rimin=0.07:gimin=0.07:bimin=0.07:romax=0.90:gomax=0.90:bomax=0.90"
)

def _fx_warm(reverb: str) -> str:
    # Kept so older A/B presets still load; new style uses STYLE_FX.
    return (
        "highpass=f=70,"
        "lowpass=f=9200,"
        "bass=g=4:f=110:width_type=h:width=160,"
        "equalizer=f=240:t=q:w=1:g=2,"
        "equalizer=f=3200:t=q:w=1.2:g=-1.5,"
        "treble=g=-2:f=7000,"
        "acompressor=threshold=-20dB:ratio=3:attack=15:release=220:makeup=2,"
        + reverb
        + "alimiter=limit=0.95,"
        "loudnorm=I=-14:TP=-1.5:LRA=9"
    )


VOICE_PRESETS = {
    "a": {"rate": "-18%", "pitch": "-15Hz", "pitch_ratio": 1.0, "fx": _fx_warm("aecho=0.88:0.82:55:0.12,aecho=0.92:0.86:120:0.05,")},
    "b": {"rate": "-16%", "pitch": "-8Hz", "pitch_ratio": 0.9439, "fx": _fx_warm("aecho=0.88:0.82:60:0.14,aecho=0.92:0.86:140:0.06,")},
    "c": {"rate": "-20%", "pitch": "-18Hz", "pitch_ratio": 1.0, "fx": _fx_warm("aecho=0.86:0.80:80:0.16,aecho=0.92:0.84:180:0.08,")},
}

VOICE_CANDIDATES = {
    "v1": {"voice": "id-ID-ArdiNeural", "rate": "-13%", "pitch": "-10Hz", "fx": FACT_FX},
    "v3": {"voice": "fr-FR-RemyMultilingualNeural", "rate": "-8%", "pitch": "+0Hz", "fx": STYLE_FX},
}

# Default is the gurita voice (v1 Ardi). v3 Remy is kept only as an explicit CLI option.
NARRATOR_CANDIDATE = "v1"
NARRATOR_VOICE = VOICE_CANDIDATES[NARRATOR_CANDIDATE]["voice"]
NARRATOR_PRESET = "gurita"
TTS_RATE = VOICE_CANDIDATES[NARRATOR_CANDIDATE]["rate"]
TTS_PITCH = VOICE_CANDIDATES[NARRATOR_CANDIDATE]["pitch"]
PITCH_RATIO = 1.0
VOICE_FX = FACT_FX

# Natural gurita delivery (Ardi -13% / -10Hz with phrase gaps). 1.0 keeps
# Shorts, FB/IG Reels, and TikTok at the opening-hook speaking speed —
# never a post-TTS atempo squeeze. Long-form listicle speeds stay in yt_long.py.
# apply_playback_speed is a no-op at 1.0.
VOICE_SPEED = 1.0
OUTRO_SPEED = 1.0

# Cleaner cinematic piano/strings (CC0). Avoid muddy low drones under the voice.
PREFERRED_MUSIC = (
    "nostalgic-piano", "lovely-piano-song", "emotional-piano",
    "piano-magic-motive", "piano-etude", "calm-sketch-for-piano",
    "dreamy-piano-fantasy", "peace-in-sunlight", "romantic-inspiration",
    "wisdom-in-the-sun", "novus-initium", "landras-dream",
    "travelers-notebook", "dreams-of-vain", "go-on-without-me",
    "horizon-flare", "shining-stars", "champ-de-tournesol", "la-citadelle",
    "slice-of-life", "hope-in-the-sight-of-fear", "journey-of-hope",
    "parhelion", "ice-and-snow", "lonely-mountain", "final-step",
    "one-step-closer", "honor-bound", "inspiration", "the-drama",
)
# Kept for older callers; do not prefer these muddy beds anymore.
PREFERRED_ATMOS = PREFERRED_MUSIC

FONT_CANDIDATES = (
    str(BASE / "fonts" / "EBGaramond.ttf"),
    "/usr/share/fonts/truetype/sand-box/google/EB Garamond/EBGaramond-VariableFont_wght.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)

# Bold sans for the opening hook and CTA sticker (not used for body captions).
HOOK_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/sand-box/google/Bebas Neue/BebasNeue-Regular.ttf",
    "/usr/share/fonts/truetype/sand-box/google/Be Vietnam Pro/BeVietnamPro-ExtraBold.ttf",
    "/usr/share/fonts/truetype/sand-box/google/Barlow/Barlow-Black.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)
LOGO_DUR_WITH_HOOK = 1.2
HOOK_ONSCREEN = 2.8


def apply_voice_preset(name: str) -> str:
    """Legacy A/B presets. Prefer apply_voice_candidate()."""
    global TTS_RATE, TTS_PITCH, PITCH_RATIO, VOICE_FX, NARRATOR_PRESET
    if name in VOICE_CANDIDATES:
        return apply_voice_candidate(name)
    if name not in VOICE_PRESETS:
        raise ValueError(f"Unknown voice preset: {name}")
    preset = VOICE_PRESETS[name]
    NARRATOR_PRESET = name
    TTS_RATE = preset["rate"]
    TTS_PITCH = preset["pitch"]
    PITCH_RATIO = float(preset["pitch_ratio"])
    VOICE_FX = preset["fx"]
    return name


def apply_voice_candidate(name: str) -> str:
    """Select a narrator: v1 Ardi (default) or v3 Remy (optional). Returns the name."""
    global TTS_RATE, TTS_PITCH, PITCH_RATIO, VOICE_FX, NARRATOR_PRESET
    global NARRATOR_CANDIDATE, NARRATOR_VOICE
    if name not in VOICE_CANDIDATES:
        raise ValueError(f"Unknown voice candidate: {name}")
    cfg = VOICE_CANDIDATES[name]
    NARRATOR_CANDIDATE = name
    NARRATOR_VOICE = cfg["voice"]
    NARRATOR_PRESET = name
    TTS_RATE = cfg["rate"]
    TTS_PITCH = cfg["pitch"]
    PITCH_RATIO = 1.0
    VOICE_FX = cfg.get("fx") or STYLE_FX
    return name


def load_facts(base: Path) -> dict:
    path = base / "facts.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("facts.json must be an object of theme -> list")
    return data


EXCLUDED_FACT_IDS = frozenset({"ocean-gurita", "mystery-tentara-terakota", "mystery-petra", "mindset-janji-kecil"})


def fact_is_excluded(fact: dict | None) -> bool:
    if not fact:
        return False
    if fact.get("excluded") is True:
        return True
    return str(fact.get("id") or "") in EXCLUDED_FACT_IDS


def used_fact_ids(records: list[dict]) -> set[str]:
    out: set[str] = set()
    for rec in records:
        fid = rec.get("fact_id")
        if fid:
            out.add(str(fid))
    return out


def pick_fact(facts: dict, theme: str, used: set[str]) -> dict:
    pool = [f for f in (facts.get(theme) or []) if not fact_is_excluded(f)]
    if not pool:
        # Fall back to any non-excluded fact from other themes.
        pool = [
            f for items in facts.values() if isinstance(items, list)
            for f in items if not fact_is_excluded(f)
        ]
    if not pool:
        raise ValueError(f"No facts for theme={theme}")
    fresh = [f for f in pool if f.get("id") not in used]
    if not fresh:
        fresh = pool  # all used; allow a rare repeat rather than failing
    return random.choice(fresh)


def find_hook_font() -> str | None:
    for p in HOOK_FONT_CANDIDATES:
        if Path(p).is_file():
            return p
    return find_font()


def hook_font_family(path: str | None) -> str:
    low = (path or "").lower()
    if "bebas" in low:
        return "Bebas Neue"
    if "vietnam" in low:
        return "Be Vietnam Pro"
    if "barlow" in low:
        return "Barlow"
    if "dejavu" in low:
        return "DejaVu Sans"
    if path:
        return Path(path).stem.replace("-Regular", "").replace("-ExtraBold", "").replace("_", " ")
    return "Bebas Neue"


def find_font() -> str | None:
    for p in FONT_CANDIDATES:
        if Path(p).is_file():
            return p
    # last resort: fontconfig
    try:
        r = subprocess.run(
            ["fc-list", ":lang=id", "file"],
            capture_output=True, text=True, timeout=10,
        )
        for line in (r.stdout or "").splitlines():
            path = line.split(":", 1)[0].strip()
            if path.lower().endswith((".ttf", ".otf")) and Path(path).is_file():
                return path
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def ffprobe_duration(path: Path) -> float:
    r = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True, text=True, timeout=30,
    )
    try:
        return float((r.stdout or "").strip())
    except ValueError:
        return 0.0


def _ffmpeg_volume(
    path: Path,
    extra_af: str | None = None,
    ss: float | None = None,
    dur: float | None = None,
) -> tuple[float | None, float | None]:
    af = "volumedetect" if not extra_af else f"{extra_af},volumedetect"
    cmd = ["ffmpeg"]
    if ss is not None:
        cmd += ["-ss", f"{ss:.3f}"]
    if dur is not None:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += ["-i", str(path), "-af", af, "-f", "null", "-"]
    r = subprocess.run(
        cmd,
        capture_output=True, text=True, timeout=60,
    )
    text = (r.stderr or "") + (r.stdout or "")
    def grab(name: str) -> float | None:
        m = re.search(rf"{name}:\s*([-\d.]+)", text)
        return float(m.group(1)) if m else None
    return grab("mean_volume"), grab("max_volume")


def _mono_pcm16(path: Path, sr: int = 8000) -> list[int]:
    tmp = Path(tempfile.mkdtemp(prefix="wav_")) / "m.wav"
    try:
        _run_ffmpeg([
            "ffmpeg", "-y", "-i", str(path),
            "-ac", "1", "-ar", str(sr), "-c:a", "pcm_s16le", str(tmp),
        ])
        import wave, array
        with wave.open(str(tmp), "rb") as w:
            data = array.array("h")
            data.frombytes(w.readframes(w.getnframes()))
            return list(data)
    finally:
        shutil.rmtree(tmp.parent, ignore_errors=True)


def _corr(a: list[int], b: list[int]) -> float:
    """Max absolute Pearson correlation, allowing a short codec delay (~100ms)."""
    n = min(len(a), len(b))
    if n < 8000:
        return 0.0
    lo = int(0.3 * 8000)
    hi = n - lo
    if hi - lo < 8000:
        lo, hi = 0, n
    a = a[lo:hi]
    b = b[lo:hi]
    n = min(len(a), len(b))
    a = a[:n]
    b = b[:n]
    ma = sum(a) / n
    mb = sum(b) / n
    a0 = [x - ma for x in a]
    b0 = [x - mb for x in b]
    na = sum(x * x for x in a0) ** 0.5
    nb = sum(x * x for x in b0) ** 0.5
    if na <= 1 or nb <= 1:
        return 0.0
    # 8 kHz * 100 ms = 800 samples; step 2 for speed
    best = 0.0
    max_lag = min(800, n // 8)
    for lag in range(-max_lag, max_lag + 1, 2):
        if lag >= 0:
            s = sum(a0[i] * b0[i + lag] for i in range(n - lag))
        else:
            s = sum(a0[i - lag] * b0[i] for i in range(n + lag))
        c = s / (na * nb)
        if abs(c) > abs(best):
            best = c
    return abs(best)


def assert_narration_audible(path: Path, *, label: str, min_dur: float = 12.0) -> dict:
    """Fail loudly if a voice file is missing, too short, or effectively silent."""
    if not path.is_file() or path.stat().st_size < 2000:
        raise RuntimeError(f"{label}: narration file missing or empty ({path})")
    dur = ffprobe_duration(path)
    mean, peak = _ffmpeg_volume(path)
    band, _ = _ffmpeg_volume(path, extra_af="highpass=f=300,lowpass=f=3500")
    if dur < min_dur:
        raise RuntimeError(f"{label}: narration too short ({dur:.1f}s < {min_dur:.1f}s)")
    if mean is None or mean < -32:
        raise RuntimeError(f"{label}: narration too quiet or silent (mean={mean} dB)")
    if peak is None or peak < -12:
        raise RuntimeError(f"{label}: no speech peaks (max={peak} dB)")
    if band is not None and band < -36:
        raise RuntimeError(f"{label}: little speech-band energy ({band} dB)")
    return {"duration": dur, "mean": mean, "max": peak, "speech_band": band}


def assert_mix_contains_voice(mixed: Path, voice: Path) -> float:
    """The final mix must actually contain the voice track, not just ducked music."""
    corr = _corr(_mono_pcm16(voice), _mono_pcm16(mixed))
    if corr < 0.25:
        raise RuntimeError(
            f"Voice was not mixed into the final audio (correlation={corr:.3f}). "
            "Aborting so a music-only video is never posted."
        )
    return corr


def resolve_music(music: Path | None) -> Path:
    """Always return a usable local music file; never render without a bed."""
    if music is not None and music.is_file() and music.stat().st_size > 10_000:
        return music
    candidates = [
        BASE / "music" / "ocean" / "bavarian-seascape.mp3",
        BASE / "music" / "ocean" / "the-lagoon.mp3",
        BASE / "music" / "nature" / "walk-in-the-woods.mp3",
        BASE / "music" / "space" / "space-crystals.mp3",
        BASE / "music" / "mystery" / "hidden-truth.mp3",
    ]
    for cand in candidates:
        if cand.is_file() and cand.stat().st_size > 10_000:
            print(f"MUSIC_FALLBACK={cand.name}", flush=True)
            return cand
    root = BASE / "music"
    if root.is_dir():
        for cand in sorted(root.rglob("*")):
            if cand.is_file() and cand.suffix.lower() in {".mp3", ".m4a", ".ogg", ".wav", ".flac"} and cand.stat().st_size > 10_000:
                print(f"MUSIC_FALLBACK={cand.name}", flush=True)
                return cand
    raise RuntimeError("No background music file available; refusing to render without music.")


def _trim_music_edges(src: Path, dest: Path) -> Path:
    """Drop leading/trailing near-silence so a loop does not dip at the join."""
    try:
        _run_ffmpeg([
            "ffmpeg", "-y", "-i", str(src),
            "-af",
            "silenceremove=start_periods=1:start_duration=0.15:start_threshold=-34dB:"
            "stop_periods=1:stop_duration=0.25:stop_threshold=-34dB,"
            "afade=t=in:st=0:d=0.04,alimiter=limit=0.98",
            "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
            str(dest),
        ], timeout=120)
        if dest.is_file() and dest.stat().st_size > 8000 and ffprobe_duration(dest) >= 3.0:
            return dest
    except Exception:
        pass
    return src


def loop_music_to_duration(src: Path, dest: Path, duration: float, overlap: float = 1.2) -> Path:
    """Build a bed long enough for the voice, crossfading loops so joins stay audible.

    Hard -stream_loop on a ~57s track (e.g. ambient-anxiety) went quiet around 0:56
    at the file end/loop point. Overlapped acrossfade avoids that dip.
    """
    duration = max(2.0, float(duration))
    src = Path(src)
    trimmed = dest.with_name(dest.stem + "_trim.m4a")
    prepared = _trim_music_edges(src, trimmed)
    src_dur = ffprobe_duration(prepared)
    if src_dur < 2.0:
        raise RuntimeError(f"Music too short to loop ({prepared})")
    overlap = min(max(0.4, overlap), src_dur * 0.2)
    # If the source already covers the take (plus a little headroom), just trim.
    if src_dur >= duration + 0.4:
        _run_ffmpeg([
            "ffmpeg", "-y", "-i", str(prepared),
            "-t", f"{duration:.3f}",
            "-af", "loudnorm=I=-15:TP=-1.5:LRA=11",
            "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
            str(dest),
        ], timeout=180)
        return dest
    step = max(1.0, src_dur - overlap)
    n = int((duration + overlap) / step) + 2
    n = max(2, min(n, 40))
    cmd = ["ffmpeg", "-y"]
    for _ in range(n):
        cmd += ["-i", str(prepared)]
    filt: list[str] = []
    prev = "0"
    for i in range(1, n):
        out = "out" if i == n - 1 else f"xf{i}"
        filt.append(f"[{prev}][{i}]acrossfade=d={overlap:.3f}:c1=tri:c2=tri[{out}]")
        prev = out
    raw = dest.with_name(dest.stem + "_xfade.m4a")
    cmd += [
        "-filter_complex", ";".join(filt),
        "-map", "[out]",
        "-t", f"{duration + 0.5:.3f}",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        str(raw),
    ]
    _run_ffmpeg(cmd, timeout=240)
    if not raw.is_file() or raw.stat().st_size < 8000:
        raise RuntimeError("Failed to build looped music bed")
    _run_ffmpeg([
        "ffmpeg", "-y", "-i", str(raw),
        "-t", f"{duration:.3f}",
        "-af", "loudnorm=I=-15:TP=-1.5:LRA=11",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        str(dest),
    ], timeout=180)
    if not dest.is_file() or dest.stat().st_size < 8000:
        raise RuntimeError("Failed to normalize looped music bed")
    return dest


def music_voice_mix_filter(out_dur: float, fade: float, fade_out_st: float) -> str:
    """Voice + ducked music, with a dry-music floor so the bed never vanishes."""
    return (
        f"[0:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
        f"volume={VOICE_VOL},apad,atrim=0:{out_dur:.3f},asetpts=PTS-STARTPTS[vo];"
        f"[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
        f"volume={MUSIC_DUCK_DB}dB,"
        f"afade=t=in:st=0:d={fade:.3f},afade=t=out:st={fade_out_st:.3f}:d={fade:.3f},"
        f"atrim=0:{out_dur:.3f},asetpts=PTS-STARTPTS[mus];"
        f"[mus][vo]{SIDECHAIN_COMPRESS}[ducked];"
        f"[vo][ducked]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,"
        f"alimiter=limit=0.95[a]"
    )


def assert_mix_contains_music(mixed: Path, voice: Path, music: Path) -> dict:
    """Fail if the mix has no clearly audible music bed (gurita-like presence)."""
    if not music.is_file() or music.stat().st_size < 10_000:
        raise RuntimeError(f"Background music file missing or empty ({music})")
    # Low band (80-250 Hz) is where theme beds like bavarian-seascape sit,
    # after the voice high-pass, so a real bed raises this vs voice-only.
    mix_low, _ = _ffmpeg_volume(mixed, extra_af="highpass=f=80,lowpass=f=250")
    vo_low, _ = _ffmpeg_volume(voice, extra_af="highpass=f=80,lowpass=f=250")
    mix_mean, _ = _ffmpeg_volume(mixed)
    if mix_low is None:
        raise RuntimeError("Could not measure music low-band in the mix")
    if mix_low < -42:
        raise RuntimeError(
            f"Background music too quiet or missing in the mix (low-band mean={mix_low} dB)"
        )
    delta = mix_low - (vo_low if vo_low is not None else -60)
    if vo_low is not None and delta < 1.0 and mix_low < -36:
        raise RuntimeError(
            f"Mix does not have an audible music bed (low-band mix={mix_low} dB, "
            f"voice={vo_low} dB, delta={delta:.1f} dB)"
        )
    # Music must stay audible in phrase gaps. Ignore the final fade-out.
    # A single 1s dip (a phrase pause in a sparse bed) is not a dropout;
    # fail only if two consecutive windows are too quiet.
    body = max(8.0, ffprobe_duration(mixed) - 6.0)
    quietest = None
    ss = 0.0
    quiet_streak = 0
    quiet_at = 0.0
    quiet_band = None
    quiet_window = None
    while ss < body:
        window, _ = _ffmpeg_volume(mixed, ss=ss, dur=1.0)
        if window is not None:
            if quietest is None or window < quietest:
                quietest = window
            # Check the low band (music bed), not just the full-mix mean, so a
            # narration pause is not mistaken for a missing bed.
            band, _ = _ffmpeg_volume(mixed, ss=ss, dur=1.0, extra_af="highpass=f=80,lowpass=f=250")
            level = band if band is not None else window
            if level < -42:
                quiet_streak += 1
                if quiet_streak == 1:
                    quiet_at = ss
                    quiet_band = band
                    quiet_window = window
                if quiet_streak >= 2:
                    raise RuntimeError(
                        f"Background music drops out around {quiet_at:.0f}s "
                        f"(low-band={quiet_band} dB, mix={quiet_window} dB); "
                        "refusing to render a video whose bed is not clearly audible."
                    )
            else:
                quiet_streak = 0
        ss += 2.0
    return {
        "mix_low": mix_low,
        "voice_low": vo_low if vo_low is not None else 0.0,
        "delta": delta,
        "mix_mean": mix_mean,
        "quietest": quietest if quietest is not None else mix_low,
    }



def _parse_srt_cues(srt: str) -> list[tuple[float, float, str]]:
    cues: list[tuple[float, float, str]] = []
    for m in _SRT_BLOCK.finditer(srt or ""):
        text = m.group(4).strip()
        if not text:
            continue
        cues.append((_ts_to_sec(m.group(2)), _ts_to_sec(m.group(3)), text))
    return cues


def _format_srt(cues: list[tuple[float, float, str]]) -> str:
    lines = []
    for i, (start, end, text) in enumerate(cues, start=1):
        end = max(end, start + 0.2)
        lines.append(f"{i}\n{_sec_to_ts(start)} --> {_sec_to_ts(end)}\n{text}\n")
    return "\n".join(lines) + ("\n" if lines else "")


def _scale_srt(srt: str, factor: float) -> str:
    if abs(factor - 1.0) < 0.001:
        return srt
    cues = [(s * factor, e * factor, t) for s, e, t in _parse_srt_cues(srt)]
    return _format_srt(cues)


def _offset_srt(srt: str, offset: float) -> str:
    cues = [(s + offset, e + offset, t) for s, e, t in _parse_srt_cues(srt)]
    return _format_srt(cues)


def _atempo_chain(tempo: float) -> str:
    """Build an atempo filter chain. Each stage must stay within 0.5–2.0."""
    tempo = float(tempo)
    if tempo <= 0:
        raise ValueError(f"tempo must be positive, got {tempo}")
    filters: list[str] = []
    left = tempo
    while left > 2.0 + 1e-6:
        filters.append("atempo=2.0")
        left /= 2.0
    while left < 0.5 - 1e-6:
        filters.append("atempo=0.5")
        left /= 0.5
    filters.append(f"atempo={left:.4f}")
    return ",".join(filters)


def _scale_timeline(timeline: list[dict], factor: float) -> list[dict]:
    out: list[dict] = []
    for ev in timeline:
        ev = dict(ev)
        ev["start"] = round(float(ev.get("start") or 0) * factor, 3)
        ev["end"] = round(float(ev.get("end") or 0) * factor, 3)
        out.append(ev)
    return out


def apply_playback_speed(
    wav: Path,
    cues: list[tuple[float, float, str]],
    timeline: list[dict],
    tempo: float,
) -> tuple[Path, list[tuple[float, float, str]], list[dict], float]:
    """Speed a voice take with atempo (pitch preserved) and scale timings."""
    tempo = float(tempo)
    if abs(tempo - 1.0) < 0.01:
        return wav, cues, timeline, ffprobe_duration(wav)
    dest = wav.with_name(f"{wav.stem}_x{tempo:.2f}.wav")
    _pcm(wav, dest, extra_af=_atempo_chain(tempo))
    old_dur = ffprobe_duration(wav)
    new_dur = ffprobe_duration(dest)
    factor = (new_dur / old_dur) if old_dur else (1.0 / tempo)
    new_cues = [(s * factor, e * factor, tx) for s, e, tx in cues]
    return dest, new_cues, _scale_timeline(timeline, factor), new_dur



def _slice_wav(src: Path, dest: Path, start: float, duration: float) -> None:
    duration = max(0.05, float(duration))
    _run_ffmpeg([
        "ffmpeg", "-y", "-ss", f"{max(0.0, start):.3f}", "-t", f"{duration:.3f}",
        "-i", str(src),
        "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2",
        str(dest),
    ])


def trim_part_to_budget(
    wav_path: Path,
    dest: Path,
    start: float,
    dur: float,
    kinds: tuple[str, ...],
    max_dur: float,
    timeline: list[dict],
    cues: list[tuple[float, float, str]],
    min_keep: float = 8.0,
) -> tuple[Path, float, list[dict], list[tuple[float, float, str]], float]:
    """Shorten a rendered part to max_dur without time-stretching.

    Drops expository sentences from the end of the middle, while keeping the
    opening sentence, punchlines, and the closing line when possible.
    Returns dest, new_dur, timeline, cues, cursor_delta.
    """
    if wav_path is None or dur <= max_dur + 0.05:
        return wav_path, dur, timeline, cues, 0.0
    end = start + dur
    part_events: list[dict] = []
    for ev in timeline:
        st = float(ev.get("start") or 0)
        en = float(ev.get("end") or st)
        if ev.get("kind") in kinds and start - 0.02 <= st and en <= end + 0.02:
            part_events.append(ev)
    part_events.sort(key=lambda ev: float(ev.get("start") or 0))
    if len(part_events) < 2:
        # Single block: hard cut at max_dur.
        cut = min(dur, max(min_keep, max_dur))
        _slice_wav(wav_path, dest, 0.0, cut)
        new_dur = ffprobe_duration(dest)
        delta = new_dur - dur
        new_timeline: list[dict] = []
        for ev in timeline:
            ev = dict(ev)
            st = float(ev.get("start") or 0)
            en = float(ev.get("end") or st)
            if start - 0.02 <= st and en <= end + 0.02 and ev.get("kind") in kinds:
                ev["end"] = round(min(en, start + new_dur), 3)
                if ev["end"] - st < 0.08:
                    continue
                new_timeline.append(ev)
            elif st >= end - 0.02:
                ev["start"] = round(st + delta, 3)
                ev["end"] = round(en + delta, 3)
                new_timeline.append(ev)
            else:
                new_timeline.append(ev)
        new_cues = []
        for s, e, tx in cues:
            if start - 0.02 <= s and e <= end + 0.02:
                if s >= start + new_dur - 0.02:
                    continue
                new_cues.append((s, min(e, start + new_dur), tx))
            elif s >= end - 0.02:
                new_cues.append((s + delta, e + delta, tx))
            else:
                new_cues.append((s, e, tx))
        return dest, new_dur, new_timeline, new_cues, delta

    n = len(part_events)
    protected = {0, n - 1}
    for i, ev in enumerate(part_events):
        if ev.get("kind") == "punchline":
            protected.add(i)
    drop: set[int] = set()

    def region_for(j: int) -> tuple[float, float]:
        st = start if j == 0 else float(part_events[j]["start"])
        if j + 1 < n:
            en = float(part_events[j + 1]["start"])
        else:
            en = end
        return st, en

    def kept_dur() -> float:
        total = 0.0
        for j in range(n):
            if j in drop:
                continue
            st, en = region_for(j)
            total += max(0.0, en - st)
        return total

    for i in range(n - 1, -1, -1):
        if i in protected:
            continue
        if kept_dur() <= max_dur + 0.05:
            break
        drop.add(i)

    if kept_dur() > max_dur + 0.05:
        for i in range(n - 1):
            if i in drop:
                continue
            if part_events[i].get("kind") == "punchline":
                continue
            if kept_dur() <= max_dur + 0.05:
                break
            drop.add(i)
            protected.discard(i)

    if not drop or kept_dur() >= dur - 0.05:
        return wav_path, dur, timeline, cues, 0.0

    work = dest.parent
    slices: list[Path] = []
    kept_shift: list[tuple[int, float]] = []  # event index, abs shift
    cursor = start
    for j in range(n):
        if j in drop:
            continue
        st, en = region_for(j)
        sl = work / f"{dest.stem}_sl{j}.wav"
        _slice_wav(wav_path, sl, st - start, en - st)
        slices.append(sl)
        kept_shift.append((j, cursor - st))
        cursor += en - st
    if not slices:
        return wav_path, dur, timeline, cues, 0.0
    if len(slices) == 1:
        shutil.copyfile(slices[0], dest)
    else:
        _concat_wavs(slices, dest)
    new_dur = ffprobe_duration(dest)
    delta = new_dur - dur
    shift_by_idx = {j: sh for j, sh in kept_shift}

    new_timeline = []
    for ev in timeline:
        ev = dict(ev)
        st = float(ev.get("start") or 0)
        en = float(ev.get("end") or st)
        in_part = start - 0.02 <= st and en <= end + 0.02 and ev.get("kind") in kinds
        if in_part:
            match = None
            for j, evj in enumerate(part_events):
                if evj is ev or (
                    ev.get("kind") == evj.get("kind")
                    and abs(float(evj.get("start") or 0) - st) < 0.04
                    and str(evj.get("text") or "") == str(ev.get("text") or "")
                ):
                    match = j
                    break
            if match is None or match in drop or match not in shift_by_idx:
                continue
            sh = shift_by_idx[match]
            ev["start"] = round(st + sh, 3)
            ev["end"] = round(en + sh, 3)
            new_timeline.append(ev)
        elif st >= end - 0.02:
            ev["start"] = round(st + delta, 3)
            ev["end"] = round(en + delta, 3)
            new_timeline.append(ev)
        else:
            new_timeline.append(ev)

    new_cues = []
    for s, e, tx in cues:
        if start - 0.02 <= s and e <= end + 0.02:
            kept_cue = False
            for j, evj in enumerate(part_events):
                if j in drop or j not in shift_by_idx:
                    continue
                evs, eve = float(evj.get("start") or 0), float(evj.get("end") or 0)
                if s < eve + 0.02 and e > evs - 0.02:
                    sh = shift_by_idx[j]
                    new_cues.append((s + sh, e + sh, tx))
                    kept_cue = True
                    break
            if not kept_cue:
                continue
        elif s >= end - 0.02:
            new_cues.append((s + delta, e + delta, tx))
        else:
            new_cues.append((s, e, tx))
    return dest, new_dur, new_timeline, new_cues, delta


def _pcm(src: Path, dest: Path, extra_af: str | None = None) -> None:
    af = "aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo"
    if extra_af:
        af = extra_af + "," + af
    _run_ffmpeg([
        "ffmpeg", "-y", "-i", str(src),
        "-af", af, "-c:a", "pcm_s16le", str(dest),
    ])


def _make_silence(dest: Path, seconds: float) -> None:
    _run_ffmpeg([
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"anullsrc=r=44100:cl=stereo",
        "-t", f"{seconds:.3f}",
        "-c:a", "pcm_s16le", str(dest),
    ])




def trim_leading_silence(src: Path, dest: Path, max_trim: float = 0.4) -> float:
    """Cut dead air at the start of the first spoken take. Returns seconds removed."""
    r = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-i", str(src),
            "-af", "silencedetect=noise=-34dB:d=0.08",
            "-f", "null", "-",
        ],
        capture_output=True, text=True, timeout=30,
    )
    log = (r.stderr or "") + (r.stdout or "")
    # If the file starts with silence, silencedetect emits silence_end after the first period.
    start_trim = 0.0
    if "silence_start: 0" in log or "silence_start: -0" in log or "silence_start: 0.0" in log:
        m = re.search(r"silence_end:\s*([0-9.]+)", log)
        if m:
            start_trim = float(m.group(1))
    if start_trim < 0.10:
        if src != dest:
            shutil.copyfile(src, dest)
        return 0.0
    keep_pre = 0.02
    cut = min(max_trim, max(0.0, start_trim - keep_pre))
    if cut < 0.10:
        if src != dest:
            shutil.copyfile(src, dest)
        return 0.0
    _run_ffmpeg([
        "ffmpeg", "-y", "-ss", f"{cut:.3f}", "-i", str(src),
        "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2",
        str(dest),
    ])
    return cut


def process_voice(src: Path, dest: Path) -> None:
    """Proximity EQ and a tight, short room; no pitch-down, no hall reverb."""
    af = GEMINI_FX if NARRATION_ENGINE == "gemini" else (VOICE_FX or STYLE_FX)
    ratio = float(PITCH_RATIO or 1.0)
    if abs(ratio - 1.0) >= 0.005:
        tempo = 1.0 / ratio
        af = f"asetrate=44100*{ratio:.4f},aresample=44100,atempo={tempo:.4f}," + af
    _run_ffmpeg([
        "ffmpeg", "-y", "-i", str(src),
        "-af", af,
        "-c:a", "libmp3lame", "-q:a", "3", "-ar", "44100", "-ac", "2",
        str(dest),
    ])


PUNCH_RE = re.compile(r"\[\[(.+?)\]\]")


_CLAUSE_CONJ_RE = re.compile(
    r",\s+(?=tapi|jadi|tetapi|namun|karena|sehingga|lalu|"
    r"kemudian|hampir|yaitu|yakni|termasuk|padahal)\b",
    re.IGNORECASE,
)


def _word_count(text: str) -> int:
    return len([w for w in re.split(r"\s+", (text or "").strip()) if w])


def split_clause_boundaries(text: str) -> list[str]:
    """Split only at real clause commas, not short lists like 'aku, anak, kecil'."""
    raw = re.sub(r"\s+", " ", (text or "").strip())
    if not raw:
        return []
    # First cut before coordinating/following conjunctions.
    pieces = [p.strip() for p in _CLAUSE_CONJ_RE.split(raw) if p and p.strip()]
    # Re-attach the conjunction to the following piece (split consumed it via lookahead,
    # but the comma is removed; the conj stays on the right already because of lookahead).
    out: list[str] = []
    for piece in pieces:
        # Then split remaining commas only when BOTH sides are full clauses.
        parts = re.split(r",\s+", piece)
        buf = parts[0].strip() if parts else ""
        for nxt in parts[1:]:
            nxt = nxt.strip()
            if not nxt:
                continue
            if _word_count(buf) >= 5 and _word_count(nxt) >= 5:
                if buf:
                    out.append(buf)
                buf = nxt
            else:
                buf = f"{buf}, {nxt}" if buf else nxt
        if buf:
            out.append(buf)
    cleaned: list[str] = []
    for p in out:
        p = p.strip()
        if not p:
            continue
        p = p[0].upper() + p[1:] if p[0].islower() else p
        if p[-1] not in ".!?…":
            p = p + "."
        cleaned.append(p)
    return cleaned


def parse_script_units(text: str) -> list[dict]:
    """Split a script into spoken units, marking [[punchlines]]."""
    raw = re.sub(r"\s+", " ", (text or "").strip())
    if not raw:
        return []
    units: list[dict] = []
    parts = re.split(r"(\[\[.+?\]\])", raw)
    for part in parts:
        if not part or not part.strip():
            continue
        m = re.fullmatch(r"\[\[(.+?)\]\]", part.strip())
        if m:
            inner = m.group(1).strip()
            if inner:
                units.append({"text": inner, "kind": "punchline"})
            continue
        # Sentence-level units so TTS can shape a full thought (a question can
        # rise, an explanation can stay even). Long comma-clauses are split
        # only at real clause boundaries, never word-lists like "aku, anak".
        sentence_split = re.compile(r"(?<=[.!?…])\s+|(?<=\.\.\.)\s+")
        for phrase in sentence_split.split(part):
            phrase = phrase.strip()
            if phrase:
                for piece in split_clause_boundaries(phrase):
                    units.append({"text": piece, "kind": "speech"})
    return units


def split_sentences(text: str) -> list[str]:
    """Break a script into spoken sentence units (not commas)."""
    return [u["text"] for u in parse_script_units(text)] or (
        [text.strip()] if (text or "").strip() else []
    )


def _as_rate_pct(rate: str) -> int:
    try:
        return int(str(rate).replace("%", "").strip())
    except ValueError:
        return -6


def _as_pitch_hz(pitch: str) -> int:
    try:
        return int(str(pitch).replace("Hz", "").replace("hz", "").strip())
    except ValueError:
        return 2


_NUMBER_RE = re.compile(
    r"(?i)\b(?:\d+[.,]?\d*|tujuh|enam|lima|empat|tiga|dua|satu|"
    r"pertama|kedua|ketiga|keempat|kelima|keenam|ketujuh|puluh|ratus|ribu)\b"
)
_REVEAL_RE = re.compile(
    r"(?i)\b(?:ternyata|bahkan|justru|malah|yang lebih|tunggu|rahasi|"
    r"tidak ada yang|hampir tidak)\b"
)


_SURPRISE_RE = re.compile(
    r"(?i)\b(?:ternyata|bahkan|justru|malah|hampir|nyaris|tidak ada yang|"
    r"yang lebih|tunggu|rahasia|merinding|gila|luar biasa)\b"
)


def phrase_role(unit: dict) -> str:
    """Content role that drives intonation. Same rules for hook and body."""
    text = str(unit.get("text") or "").strip()
    kind = unit.get("kind") or "speech"
    if kind == "punchline":
        return "punchline"
    if text.endswith("?"):
        return "question"
    if _SURPRISE_RE.search(text) or (
        _NUMBER_RE.search(text) and re.search(r"(?i)\b(?:hampir|kali|hanya|baru|ternyata)\b", text)
    ):
        return "emphasis"
    return "explain"


def delivery_style(units: list[dict], *, pace: str = "normal") -> str:
    """Fixed Gemini persona from Short ZxeGzTVE4Bo.

    pace='shorts' (the Rosa default) adds the slight slowdown style note.
    pace='normal' keeps the base persona only, for tests or explicit opt-out.
    """
    if (pace or "normal") in {"shorts", "slightly_slow", "slow"}:
        return f"{NARRATION_STYLE}. {SHORTS_PACE_NOTE}"
    return NARRATION_STYLE


def phrase_prosody(unit: dict, index: int, units: list[dict]) -> tuple[str, str]:
    """Edge-TTS fallback: mild content-aware rate/pitch, same voice throughout.

    Questions rise a little, surprises get a touch of energy, punchlines land
    lower and slower, explanations stay near the gurita base. Hook and body
    use the same rules for the same sentence.
    """
    base_rate = _as_rate_pct(TTS_RATE)
    base_pitch = _as_pitch_hz(TTS_PITCH)
    role = phrase_role(unit)
    if role == "question":
        rate = base_rate + 3
        pitch = base_pitch + 6
    elif role == "emphasis":
        rate = base_rate + 1
        pitch = base_pitch + 3
    elif role == "punchline":
        rate = base_rate - 4
        pitch = base_pitch - 5
    else:
        rate = base_rate
        pitch = base_pitch
    rate = max(-20, min(-8, rate))
    pitch = max(-18, min(-2, pitch))
    return (f"{rate:+d}%", f"{pitch:+d}Hz")

def _gap_after(unit: dict, nxt: dict | None) -> float:
    if nxt is None:
        return 0.0
    text = str(unit.get("text") or "")
    # One cadence for the whole video: hook, body, CTA, and outro share
    # the same tight gaps. Never exceed MAX_SENTENCE_GAP.
    if nxt.get("kind") == "punchline":
        return min(MAX_SENTENCE_GAP, PUNCH_PRE_GAP)
    if re.search(r"[.!?…]$|\.{3}$", text) or text.endswith("..."):
        return min(MAX_SENTENCE_GAP, PERIOD_GAP)
    if text.endswith(",") or text.endswith(";") or text.endswith(":"):
        return min(MAX_SENTENCE_GAP, COMMA_GAP)
    return min(MAX_SENTENCE_GAP, PERIOD_GAP)


def phrase_captions(text: str, start: float, end: float) -> list[tuple[float, float, str]]:
    """Static 2-5 word ALL-CAPS blocks, timed across a phrase (not karaoke)."""
    clean = re.sub(r"\s+", " ", (text or "").strip())
    words = [w for w in clean.split(" ") if w]
    if not words:
        return []
    groups: list[list[str]] = []
    i = 0
    n = len(words)
    while i < n:
        left = n - i
        if left <= 5:
            take = left
        elif left == 6:
            take = 3
        elif left == 7:
            take = 3
        else:
            take = 4
        groups.append(words[i:i + take])
        i += take
    dur = max(0.2, end - start)
    slot = dur / len(groups)
    out = []
    for gi, grp in enumerate(groups):
        s = start + gi * slot
        e = start + (gi + 1) * slot if gi + 1 < len(groups) else end
        cap = " ".join(grp).upper()
        cap = cap.replace("...", "…")
        out.append((s, e, cap))
    return out


def _concat_wavs(parts: list[Path], dest: Path) -> None:
    if len(parts) == 1:
        shutil.copyfile(parts[0], dest)
        return
    lst = dest.with_suffix(".txt")
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
    _run_ffmpeg([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0",
        "-i", str(lst), "-c", "copy", str(dest),
    ])


def render_script_with_pauses(
    text: str,
    voice: str,
    work: Path,
    prefix: str,
    default_kind: str | None = None,
    pace: str = "shorts",
) -> tuple[Path, str, float, list[dict]]:
    """TTS sentence groups with content-aware delivery. Returns wav, srt, duration, timeline.

    Default pace='shorts' is the ZxeGzTVE4Bo / Rahasia Dunia voice: Charon
    speaks a little slower via the style note, then SHORTS_SPEAKING_TEMPO
    (0.92) is applied per take. Used by Shorts, long-form, and the long-form CTA.
    Pass pace='normal' only to opt out of that slowdown.
    """
    global NARRATION_ENGINE, NARRATION_MODEL
    units = parse_script_units(text) or [{"text": (text or "").strip(), "kind": "speech"}]
    if default_kind:
        for unit in units:
            if unit.get("kind") == "speech":
                unit["kind"] = default_kind
    groups = _group_units(units)
    wavs: list[Path] = []
    cues: list[tuple[float, float, str]] = []
    timeline: list[dict] = []
    cursor = 0.0
    flat_index = 0
    for gi, group in enumerate(groups):
        sent = " ".join(u["text"] for u in group).strip()
        if not sent:
            continue
        mp3 = work / f"{prefix}_{gi}.mp3"
        srt = work / f"{prefix}_{gi}.srt"
        rate, pitch = phrase_prosody(group[0], flat_index, units)
        style = delivery_style(group, pace=pace)
        kinds = ",".join(sorted({(u.get("kind") or "speech") for u in group}))
        print(
            f"TTS_PHRASE i={gi} kind={kinds} role={phrase_role(group[0])} "
            f"pace={pace or 'normal'} rate={rate} pitch={pitch} text={sent[:80]}",
            flush=True,
        )
        spoken = prepare_tts_text(sent)
        print(f"TTS_INPUT={spoken[:120]}", flush=True)
        wav = work / f"{prefix}_{gi}.wav"
        cache_model = NARRATION_MODEL or (os.environ.get("ROSA_GEMINI_TTS_MODEL") or "") or GEMINI_TTS_MODELS[0]
        cache_path = _tts_cache_path(spoken, style, cache_model, GEMINI_TTS_VOICE)
        used_cache = False
        if cache_path.is_file() and cache_path.stat().st_size > 1000:
            shutil.copyfile(cache_path, wav)
            used_cache = True
            # Cache is Gemini/Charon audio; don't let a no-API retry report Edge.
            if NARRATION_ENGINE is None:
                NARRATION_ENGINE = "gemini"
            if not NARRATION_MODEL:
                NARRATION_MODEL = cache_model
            print(f"TTS_CACHE_HIT i={gi} model={cache_model}", flush=True)
        else:
            _tts_to(spoken, voice, mp3, srt, rate=rate, pitch=pitch, style=style)
            _pcm(mp3, wav)
            tight = work / f"{prefix}_{gi}_tight.wav"
            try:
                tighten_internal_gaps(
                    wav, tight, max_gap=MAX_SENTENCE_GAP, min_keep=0.03,
                    sentence_breaks=max(0, len(group) - 1),
                )
                if tight.is_file() and tight.stat().st_size > 1000:
                    wav = tight
            except Exception as exc:  # noqa: BLE001
                print(f"GAP_TIGHTEN_SKIP={exc}", flush=True)
            edged = work / f"{prefix}_{gi}_edge.wav"
            try:
                head, tail = trim_take_edges(wav, edged)
                if edged.is_file() and edged.stat().st_size > 1000:
                    wav = edged
                    if head > 0.04 or tail > 0.04:
                        print(f"TTS_EDGE_TRIM i={gi} head={head:.2f}s tail={tail:.2f}s", flush=True)
            except Exception as exc:  # noqa: BLE001
                print(f"TTS_EDGE_TRIM_SKIP={exc}", flush=True)
            leveled = work / f"{prefix}_{gi}_loud.wav"
            try:
                normalize_take_loudness(wav, leveled)
                if leveled.is_file() and leveled.stat().st_size > 1000:
                    wav = leveled
            except Exception as exc:  # noqa: BLE001
                print(f"TTS_LOUDNORM_SKIP={exc}", flush=True)
            try:
                locked_model = NARRATION_MODEL or cache_model
                dest_cache = _tts_cache_path(spoken, style, locked_model, GEMINI_TTS_VOICE)
                if wav.is_file() and wav.stat().st_size > 1000:
                    shutil.copyfile(wav, dest_cache)
            except Exception as exc:  # noqa: BLE001
                print(f"TTS_CACHE_STORE_SKIP={exc}", flush=True)
        if (pace or "normal") in {"shorts", "slightly_slow", "slow"} and abs(SHORTS_SPEAKING_TEMPO - 1.0) >= 0.01:
            paced = work / f"{prefix}_{gi}_pace.wav"
            try:
                apply_take_tempo(wav, paced, SHORTS_SPEAKING_TEMPO)
                if paced.is_file() and paced.stat().st_size > 1000:
                    wav = paced
                    print(f"TTS_TAKE_TEMPO i={gi} tempo={SHORTS_SPEAKING_TEMPO:.3f}", flush=True)
            except Exception as exc:  # noqa: BLE001
                print(f"TTS_TAKE_TEMPO_SKIP={exc}", flush=True)
        dur = ffprobe_duration(wav)
        # Map the take across its sentences, proportional to character length,
        # so captions and punchline cuts stay aligned.
        total_chars = sum(max(1, len(u["text"])) for u in group) or 1
        t0 = cursor
        for uj, unit in enumerate(group):
            share = max(1, len(unit["text"])) / total_chars
            piece = dur * share
            if uj == len(group) - 1:
                end = cursor + (t0 + dur - cursor)
            else:
                end = cursor + piece
            timeline.append({
                "start": round(cursor, 3),
                "end": round(end, 3),
                "text": unit["text"],
                "kind": unit.get("kind") or "speech",
            })
            cues.extend(phrase_captions(unit["text"], cursor, end))
            cursor = end
        wavs.append(wav)
        flat_index += len(group)
        nxt = groups[gi + 1][0] if gi + 1 < len(groups) else None
        gap = _gap_after(group[-1], nxt)
        if gap > 0.05:
            sil = work / f"{prefix}_gap_{gi}.wav"
            _make_silence(sil, gap)
            wavs.append(sil)
            cursor += gap
    dest = work / f"{prefix}_joined.wav"
    _concat_wavs(wavs, dest)
    # Outro lines are sped later, after their inter-line gaps are joined.
    if default_kind != "outro" and VOICE_SPEED and abs(VOICE_SPEED - 1.0) >= 0.01:
        dest, cues, timeline, _ = apply_playback_speed(dest, cues, timeline, VOICE_SPEED)
    return dest, _format_srt(cues), ffprobe_duration(dest), timeline


# ---------------------------------------------------------------------------
# Expressive TTS: Gemini first (one locked voice per video), Edge fallback.
# ---------------------------------------------------------------------------
GEMINI_TTS_MODELS = (
    "gemini-3.8-flash-lite-tts",
    "gemini-3.8-flash-tts",
)
GEMINI_TTS_VOICE = "Charon"
NARRATION_ENGINE: str | None = None  # "gemini" | "edge", locked mid-video
NARRATION_MODEL: str | None = None  # lock the first successful Gemini TTS model
_GEMINI_KEY_INDEX = 0
_GEMINI_EXHAUSTED: set = set()  # (model, key index) pairs out of daily quota
_QUOTA_BACKOFF_SEC = (8, 16, 28, 45)

# Canonical Rosa voice: YouTube Short ZxeGzTVE4Bo (sains-atom-kosong),
# backfilled 28 Nov 2026 17:35 WITA, Actions run 46130172171, commit fe4988c.
# Engine Gemini TTS, model gemini-3.8-flash-lite-tts, prebuilt voice Charon.
# Style + ~12% slower note, then per-take atempo 0.92. GEMINI_FX after that.
# This is the default for Shorts, long-form, and the subscribe CTA.
# One fixed style for every take — same "actor". Measured speaking rate
# on the 75f7bd9 Olympus Short was 2.815 words/s inside takes.
NARRATION_STYLE = (
    "same warm Indonesian male narrator in every line, identical timbre, "
    "volume, pitch, and speaking pace, same distance from the mic, "
    "not a different character, not theatrical, not robotic. "
    "Natural conversational speech. Speak each sentence in one continuous flow: "
    "do not pause between words or at commas, only a brief pause after a period "
    "or question mark"
)
SHORTS_PACE_NOTE = (
    "Speak a little slower than a brisk read, about twelve percent slower, "
    "unhurried and natural, not drawn out, not sleepy. "
    "Do not add pauses and do not lengthen silences; only the words themselves "
    "are slightly more relaxed. Still one continuous flow inside a sentence"
)
# Style alone landed ~5% slower (75f7bd9 baseline 2.815 wps → 2.673).
# A gentle per-take atempo on Shorts only, applied to speech not inserted
# gaps, brings the combined rate into the 10-15% slower band.
SHORTS_SPEAKING_TEMPO = 0.92
# Default delivery for every Rosa Gemini take (Shorts, long-form, CTA).
ROSA_PACE = "shorts"

# Lighter chain so Gemini's own intonation is not flattened by heavy EQ/echo.
GEMINI_FX = (
    "highpass=f=70,"
    "lowpass=f=12000,"
    "acompressor=threshold=-22dB:ratio=2.2:attack=15:release=180:makeup=1.5,"
    "aecho=0.92:0.88:35:0.07,"
    "alimiter=limit=0.95,"
    "loudnorm=I=-14:TP=-1.5:LRA=11"
)


def using_expressive_tts() -> bool:
    return NARRATION_ENGINE == "gemini"


def reset_narration_engine() -> None:
    global NARRATION_ENGINE, NARRATION_MODEL, _GEMINI_KEY_INDEX
    NARRATION_ENGINE = None
    NARRATION_MODEL = None
    _GEMINI_KEY_INDEX = 0
    _GEMINI_EXHAUSTED.clear()


def _edge_fallback_allowed() -> bool:
    return (os.environ.get("ROSA_ALLOW_EDGE_TTS") or "").strip().lower() in {
        "1", "true", "yes", "on",
    }


def _tts_quota_wait_budget() -> float:
    try:
        return max(30.0, float(os.environ.get("ROSA_TTS_QUOTA_WAIT") or 180))
    except ValueError:
        return 180.0


def _is_daily_quota_error(message: str) -> bool:
    """True when a model is out for the day, not just a short per-minute 429."""
    low = (message or "").lower()
    if "per day" in low or "requests per day" in low:
        return True
    if "retry in" in low and ("h" in low or "hour" in low):
        return True
    return False


def _tts_cache_dir() -> Path:
    raw = (os.environ.get("ROSA_TTS_CACHE") or "").strip()
    dest = Path(raw) if raw else (BASE / ".tts_cache")
    dest.mkdir(parents=True, exist_ok=True)
    return dest


def _tts_cache_path(text: str, style: str, model: str, voice: str) -> Path:
    blob = f"{model}|{voice}|{style}|{text}".encode("utf-8")
    key = hashlib.sha256(blob).hexdigest()[:24]
    return _tts_cache_dir() / f"{key}.wav"


def _gemini_api_keys() -> list[str]:
    keys: list[str] = []
    import re as _re
    names = sorted((n for n in os.environ if _re.fullmatch(r"GEMINI_API_KEY(_\d+)?", n)),
                   key=lambda n: int(n.rsplit("_", 1)[1]) if n[-1].isdigit() else 0)
    # Repo primary pool first (env KEY_POOL, e.g. "GEMINI_API_KEY,GEMINI_API_KEY_9"), the rest = overflow.
    pool = [k.strip() for k in os.environ.get("KEY_POOL", "").split(",") if k.strip()]
    names = [n for n in pool if n in names] + [n for n in names if n not in pool]
    for name in names:
        val = (os.environ.get(name) or "").strip()
        if val and val not in keys:
            keys.append(val)
    return keys


def _redact(text: str) -> str:
    out = str(text or "")
    for key in _gemini_api_keys():
        if key:
            out = out.replace(key, "REDACTED")
    return out


def _group_units(units: list[dict]) -> list[list[dict]]:
    """One spoken sentence per take so mid-clause pauses can be stripped.

    Shorts stay one sentence per Gemini request. Long-form sets
    ROSA_TTS_GROUP_CHARS (e.g. 1000): consecutive plain-speech sentences are
    batched into one request up to that many characters, because one request
    per sentence needs ~50 requests per video and the free tier allows 10 per
    model per day. Commas are already stripped from the spoken text, so batching
    does not bring back mid-phrase pauses; sentence-final gaps are still tightened.
    """
    items = [u for u in units if str(u.get("text") or "").strip()]
    try:
        cap = int(os.environ.get("ROSA_TTS_GROUP_CHARS") or 0)
    except ValueError:
        cap = 0
    if cap <= 0:
        return [[u] for u in items]
    groups: list[list[dict]] = []
    cur: list[dict] = []
    size = 0
    for u in items:
        n = len(str(u.get("text") or ""))
        plain = (u.get("kind") or "speech") == "speech"
        if cur and plain and (cur[-1].get("kind") or "speech") == "speech" and size + n + 1 <= cap:
            cur.append(u)
            size += n + 1
            continue
        if cur:
            groups.append(cur)
        cur, size = [u], n
    if cur:
        groups.append(cur)
    return groups


_SPOKEN_SWAPS = (
    (re.compile(r"\bJika\b"), "Kalau"),
    (re.compile(r"\bjika\b"), "kalau"),
    (re.compile(r"\bTetapi\b"), "Tapi"),
    (re.compile(r"\btetapi\b"), "tapi"),
    (re.compile(r"\bNamun,\s*"), "Tapi "),
    (re.compile(r"\bnamun,\s*"), "tapi "),
    (re.compile(r"(?i)^(Tahukah kamu),(\s*)([a-z])"), lambda m: f"Tahukah kamu?{m.group(2)}{m.group(3).upper()}"),
    (re.compile(r"(?i)^(Pernahkah kamu)([^?]{8,80}?),\s+"), r"\1\2? "),
)


def _rule_spoken_indonesian(text: str) -> str:
    raw = re.sub(r"\s+", " ", (text or "").strip())
    if not raw:
        return raw
    out = raw
    for pat, repl in _SPOKEN_SWAPS:
        out = pat.sub(repl, out)
    return re.sub(r"\s+", " ", out).strip()


def _numbers_in(text: str) -> list[str]:
    return [m.group(0).lower() for m in _NUMBER_RE.finditer(text or "")]


def _spoken_is_faithful(original: str, spoken: str) -> bool:
    if not (spoken or "").strip():
        return False
    orig_nums = _numbers_in(original)
    got = _numbers_in(spoken)
    # Every original number/word-number must still appear, in any order.
    remaining = list(got)
    for n in orig_nums:
        if n in remaining:
            remaining.remove(n)
        else:
            return False
    # Do not invent a subscribe CTA, and keep punchline markers if present.
    low = spoken.lower()
    if "subscribe" in low or "ikuti kami" in low:
        return False
    if "[[" in original and "[[" not in spoken:
        return False
    return True


def to_spoken_indonesian(text: str, *, use_llm: bool = True) -> str:
    """Light conversational polish. Never changes facts or numbers."""
    original = (text or "").strip()
    if not original:
        return original
    ruled = _rule_spoken_indonesian(original)
    if not use_llm:
        return ruled
    keys = _gemini_api_keys()
    if not keys:
        return ruled
    prompt = (
        "Tulis ulang naskah narasi ini menjadi bahasa Indonesia lisan yang natural, "
        "seperti sedang bercerita ke teman, bukan gaya tulisan kaku. "
        "Jangan menambah, menghapus, atau mengubah fakta, angka, nama, atau klaim. "
        "Boleh ganti kata formal (jika→kalau, tetapi→tapi) dan memecah kalimat panjang. "
        "Pakai tanda baca yang menuntun intonasi: tanda tanya untuk rasa ingin tahu, "
        "koma untuk napas alami, elipsis pendek hanya jika jeda itu terasa alami, "
        "tanda seru hanya jika fakta memang mengejutkan. "
        "Pertahankan penanda [[punchline]] apa adanya. "
        "Jangan menambah ajakan subscribe, like, komen, atau follow. "
        "Balas dengan naskah saja, tanpa penjelasan.\n\n"
        f"{original}"
    )
    # 2.5/2.0 Flash return 404 on new AI Studio projects (access limited to
    # prior users). Cheap current models: 3.5 Flash-Lite, then 3.8 Flash.
    models = [
        os.environ.get("HOOK_GEMINI_MODEL") or "",
        "gemini-3.5-flash-lite",
        "gemini-3.8-flash",
    ]
    models = [m.strip() for m in models if m.strip()]
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.4, "maxOutputTokens": 512},
    }
    for model in models:
        for key in keys:
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model}:generateContent?key={key}"
            )
            try:
                req = urllib.request.Request(
                    url, data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=20) as resp:
                    data = json.loads(resp.read().decode("utf-8", "replace"))
            except Exception as exc:  # noqa: BLE001
                print(f"SPOKEN_POLISH_SKIP={model} {_redact(str(exc))[:120]}", flush=True)
                continue
            parts: list[str] = []
            for cand in data.get("candidates") or []:
                content = (cand or {}).get("content") or {}
                for part in content.get("parts") or []:
                    if isinstance(part, dict) and part.get("text"):
                        parts.append(str(part["text"]))
            spoken = re.sub(r"\s+", " ", "\n".join(parts)).strip().strip('"')
            if spoken and _spoken_is_faithful(original, spoken):
                print(f"SPOKEN_POLISH=llm model={model}", flush=True)
                return spoken
    print("SPOKEN_POLISH=rules", flush=True)
    return ruled


# Mid-phrase commas make Gemini/Edge TTS take a breath between words
# ("aku, anak, kecil"). Strip those from the spoken input only; captions
# keep the punctuated script. Decimal commas like 1,5 are preserved.
_DECIMAL_COMMA_RE = re.compile(r"(?<=\d),(?=\d)")
_PAUSE_PUNCT_RE = re.compile(r"(?<!\d)[,;:](?!\d)")


def prepare_tts_text(text: str) -> str:
    """TTS input: one flowing phrase per sentence, no mid-clause pause marks."""
    raw = (text or "").replace("\r", " ").replace("\n", " ").replace("\u2028", " ")
    raw = raw.replace("…", ".")
    raw = re.sub(r"\.{3,}", ".", raw)
    # Protect decimal commas, then drop pause punctuation.
    decimals: list[str] = []

    def _hold(m: re.Match) -> str:
        decimals.append(m.group(0))
        return f"__DEC{len(decimals)-1}__"

    raw = _DECIMAL_COMMA_RE.sub(_hold, raw)
    raw = _PAUSE_PUNCT_RE.sub(" ", raw)
    for i, token in enumerate(decimals):
        raw = raw.replace(f"__DEC{i}__", token)
    raw = re.sub(r"\s+", " ", raw).strip()
    raw = re.sub(r"\s+([.!?])", r"\1", raw)
    return raw



def trim_take_edges(src: Path, dest: Path, keep: float = 0.04) -> tuple[float, float]:
    """Strip leading/trailing dead air from one TTS take. Returns (cut_head, cut_tail)."""
    import array
    import math
    import statistics

    src = Path(src)
    dest = Path(dest)
    raw = src.parent / f"{src.stem}_edge.s16"
    _run_ffmpeg([
        "ffmpeg", "-y", "-i", str(src),
        "-ac", "1", "-ar", "16000", "-f", "s16le", str(raw),
    ], timeout=30)
    try:
        samples = array.array("h")
        samples.frombytes(raw.read_bytes())
    finally:
        raw.unlink(missing_ok=True)
    dur = len(samples) / 16000.0
    if len(samples) < 1600 or dur < 0.30:
        if src != dest:
            shutil.copyfile(src, dest)
        return 0.0, 0.0
    hop = 160  # 10 ms
    dbs: list[tuple[float, float]] = []
    for i in range(0, len(samples) - hop + 1, hop):
        acc = 0.0
        for j in range(i, i + hop):
            v = samples[j] / 32768.0
            acc += v * v
        rms = math.sqrt(acc / hop) + 1e-12
        dbs.append((i / 16000.0, 20.0 * math.log10(rms)))
    voiced = [db for _, db in dbs if db > -45]
    med = statistics.median(voiced) if voiced else -20.0
    thresh = max(-36.0, min(-24.0, med - 14.0))
    first = next((t for t, db in dbs if db >= thresh), None)
    last = None
    for t, db in dbs:
        if db >= thresh:
            last = t
    if first is None or last is None or last - first < 0.20:
        if src != dest:
            shutil.copyfile(src, dest)
        return 0.0, 0.0
    start = max(0.0, first - keep)
    end = min(dur, last + hop / 16000.0 + keep)
    # Never leave the take shorter than 0.25s of audio.
    if end - start < 0.25:
        if src != dest:
            shutil.copyfile(src, dest)
        return 0.0, 0.0
    cut_head = start
    cut_tail = max(0.0, dur - end)
    if cut_head < 0.04 and cut_tail < 0.04:
        if src != dest:
            shutil.copyfile(src, dest)
        return 0.0, 0.0
    _run_ffmpeg([
        "ffmpeg", "-y", "-i", str(src),
        "-af", f"atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS",
        "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2",
        str(dest),
    ])
    return cut_head, cut_tail



def normalize_take_loudness(src: Path, dest: Path) -> None:
    """Match every take to the same loudness so volume does not drift mid-video."""
    _run_ffmpeg([
        "ffmpeg", "-y", "-i", str(src),
        "-af", "loudnorm=I=-16:TP=-1.5:LRA=8:linear=true",
        "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2",
        str(dest),
    ], timeout=60)



def apply_take_tempo(src: Path, dest: Path, tempo: float) -> None:
    """Time-scale one spoken take. Does not touch inter-sentence gap files."""
    tempo = float(tempo)
    src = Path(src)
    dest = Path(dest)
    if abs(tempo - 1.0) < 0.01:
        if src != dest:
            shutil.copyfile(src, dest)
        return
    if tempo < 0.5 or tempo > 2.0:
        raise ValueError(f"atempo out of range: {tempo}")
    _run_ffmpeg([
        "ffmpeg", "-y", "-i", str(src),
        "-af", f"atempo={tempo:.3f}",
        "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2",
        str(dest),
    ], timeout=60)


def detect_low_energy_silences(src: Path, min_dur: float = 0.14) -> list[tuple[float, float]]:
    """Find mid-clip low-energy valleys (comma-like TTS hesitations)."""
    import array
    import math
    import statistics

    src = Path(src)
    raw = src.parent / f"{src.stem}_rms.s16"
    _run_ffmpeg([
        "ffmpeg", "-y", "-i", str(src),
        "-ac", "1", "-ar", "16000", "-f", "s16le", str(raw),
    ], timeout=30)
    try:
        samples = array.array("h")
        samples.frombytes(raw.read_bytes())
    finally:
        raw.unlink(missing_ok=True)
    if len(samples) < 1600:
        return []
    sr = 16000
    hop = int(0.01 * sr)
    dbs: list[tuple[float, float]] = []
    for i in range(0, len(samples) - hop + 1, hop):
        acc = 0.0
        for j in range(i, i + hop):
            v = samples[j] / 32768.0
            acc += v * v
        rms = math.sqrt(acc / hop) + 1e-12
        dbs.append((i / sr, 20.0 * math.log10(rms)))
    voiced = [db for _, db in dbs if db > -45]
    med = statistics.median(voiced) if voiced else -20.0
    thresh = max(-35.0, min(-22.0, med - 12.0))
    runs: list[tuple[float, float]] = []
    start = None
    end = 0.0
    for t, db in dbs:
        if db < thresh:
            if start is None:
                start = t
            end = t + 0.01
        else:
            if start is not None and end - start >= min_dur:
                runs.append((start, end))
            start = None
    if start is not None and end - start >= min_dur:
        runs.append((start, end))
    return runs


def plan_internal_gap_edits(
    silences: list[tuple[float, float]],
    duration: float,
    sentence_breaks: int = 0,
    intra_max: float = 0.08,
    sentence_gap: float = 0.26,
    min_detect: float = 0.12,
) -> list[tuple[float, float, float]]:
    """Choose how long each mid-clip silence should become.

    Returns (start, end, new_dur) for silences that must change.
    Only the longest `sentence_breaks` pauses may stay (capped); all other
    intra-phrase gaps shrink to intra_max so words in a clause run together.
    """
    duration = float(duration)
    mid: list[tuple[float, float, float]] = []
    for st, en in silences:
        if st <= 0.08 or en >= duration - 0.08:
            continue
        dur = en - st
        if dur >= min_detect:
            mid.append((st, en, dur))
    if not mid:
        return []
    keep = set()
    n_keep = max(0, int(sentence_breaks))
    if n_keep:
        ranked = sorted(mid, key=lambda x: x[2], reverse=True)
        keep = {(st, en) for st, en, _ in ranked[:n_keep]}
    edits: list[tuple[float, float, float]] = []
    for st, en, dur in mid:
        target = sentence_gap if (st, en) in keep else intra_max
        if dur > target + 0.02:
            edits.append((st, en, target))
    return edits


def tighten_internal_gaps(
    src: Path,
    dest: Path,
    max_gap: float = 0.28,
    min_keep: float = 0.04,
    sentence_breaks: int = 0,
) -> Path:
    """Remove mid-phrase pauses; keep only short gaps at real sentence ends."""
    src = Path(src)
    dest = Path(dest)
    dur = ffprobe_duration(src)
    try:
        pairs = detect_low_energy_silences(src, min_dur=0.14)
    except Exception:
        pairs = []
        r = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-i", str(src),
                "-af", "silencedetect=noise=-28dB:d=0.08",
                "-f", "null", "-",
            ],
            capture_output=True, text=True, timeout=60,
        )
        log = (r.stderr or "") + (r.stdout or "")
        starts = [float(x) for x in re.findall(r"silence_start:\s*([0-9.]+)", log)]
        ends = [float(x) for x in re.findall(r"silence_end:\s*([0-9.]+)", log)]
        ei = 0
        for st in starts:
            while ei < len(ends) and ends[ei] <= st + 0.01:
                ei += 1
            if ei < len(ends):
                en = ends[ei]
                ei += 1
                pairs.append((st, en))
    sentence_gap = min(MAX_SENTENCE_GAP, max(0.18, float(max_gap)))
    edits = plan_internal_gap_edits(
        pairs, dur, sentence_breaks=sentence_breaks,
        intra_max=min_keep, sentence_gap=sentence_gap, min_detect=0.16,
    )
    if not edits:
        if src.resolve() != dest.resolve():
            shutil.copyfile(src, dest)
        return dest
    work = dest.parent
    tag = dest.stem
    parts: list[Path] = []
    cursor = 0.0
    for i, (st, en, new_dur) in enumerate(edits):
        speech = work / f"{tag}_{i}_s.wav"
        gap = work / f"{tag}_{i}_g.wav"
        if st - cursor >= 0.04:
            _run_ffmpeg([
                "ffmpeg", "-y", "-i", str(src),
                "-ss", f"{cursor:.3f}", "-t", f"{st - cursor:.3f}",
                "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2", str(speech),
            ], timeout=30)
            parts.append(speech)
        keep = max(0.02, min(new_dur, sentence_gap))
        _make_silence(gap, keep)
        parts.append(gap)
        cursor = en
    if dur - cursor >= 0.04:
        tail = work / f"{tag}_tail.wav"
        _run_ffmpeg([
            "ffmpeg", "-y", "-i", str(src),
            "-ss", f"{cursor:.3f}",
            "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2", str(tail),
        ], timeout=30)
        parts.append(tail)
    if not parts:
        if src.resolve() != dest.resolve():
            shutil.copyfile(src, dest)
        return dest
    tmp = work / f"{tag}_joined.wav"
    _concat_wavs(parts, tmp)
    if tmp.resolve() != dest.resolve():
        shutil.copyfile(tmp, dest)
    return dest


def _gemini_tts_to(text: str, dest: Path, style: str, voice_name: str = GEMINI_TTS_VOICE) -> None:
    """Render one verbatim transcript with a short style note. Raises on failure."""
    global _GEMINI_KEY_INDEX, NARRATION_MODEL
    keys = _gemini_api_keys()
    if not keys:
        raise RuntimeError("no gemini key")
    preferred = [
        os.environ.get("ROSA_GEMINI_TTS_MODEL") or "",
        *GEMINI_TTS_MODELS,
    ]
    preferred = [m.strip() for m in preferred if m and m.strip()]
    seen: set[str] = set()
    preferred = [m for m in preferred if not (m in seen or seen.add(m))]
    if NARRATION_MODEL:
        # Prefer the locked model, but keep other Charon models as same-voice fallback
        # if this one is out of daily quota.
        models = [NARRATION_MODEL] + [m for m in preferred if m != NARRATION_MODEL]
    else:
        models = preferred
    payload_style = (style or "").strip() or NARRATION_STYLE
    last = "gemini tts failed"
    attempts = 0
    quota_waits = 0
    deadline = time.monotonic() + _tts_quota_wait_budget()
    # Same Charon voice everywhere: walk (model, key) pairs. A key that is out
    # of daily quota for a model is remembered and skipped, and we try the other
    # keys on the SAME model before switching model.
    for model in models:
        for off in range(len(keys)):
            ki = (_GEMINI_KEY_INDEX + off) % len(keys)
            if (model, ki) in _GEMINI_EXHAUSTED:
                continue
            key = keys[ki]
            for _ in range(6):
                url = f"https://generativelanguage.googleapis.com/v1beta/interactions?key={key}"
                payload = {
                    "model": model,
                    "input": [{
                        "type": "user_input",
                        "content": [{
                            "type": "text",
                            "text": text,
                            "annotations": [{
                                "type": "speech_metadata",
                                "style": payload_style,
                            }],
                        }],
                    }],
                    "response_format": {"type": "audio"},
                    "generation_config": {"speech_config": [{"voice": voice_name}]},
                }
                attempts += 1
                try:
                    req = urllib.request.Request(
                        url, data=json.dumps(payload).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                    )
                    with urllib.request.urlopen(req, timeout=120) as resp:
                        data = json.loads(resp.read().decode("utf-8", "replace"))
                except urllib.error.HTTPError as exc:
                    body = ""
                    try:
                        body = exc.read().decode("utf-8", "replace")[:240]
                    except Exception:
                        body = ""
                    last = _redact(f"HTTP {exc.code} {body}")
                    if exc.code in (429, 503):
                        if _is_daily_quota_error(last):
                            _GEMINI_EXHAUSTED.add((model, ki))
                            print(f"TTS_KEY_DAILY_QUOTA model={model} key#{ki}; trying next key/model", flush=True)
                            break
                        if time.monotonic() >= deadline and quota_waits >= 2:
                            raise RuntimeError(
                                f"gemini quota exhausted after waits; delaying episode: {last}"
                            ) from exc
                        wait = _QUOTA_BACKOFF_SEC[min(quota_waits, len(_QUOTA_BACKOFF_SEC) - 1)]
                        quota_waits += 1
                        print(f"TTS_QUOTA_WAIT={wait}s model={model} key#{ki} try={attempts}", flush=True)
                        time.sleep(wait)
                        continue
                    break
                except Exception as exc:  # noqa: BLE001
                    last = _redact(str(exc))
                    continue
                if (data or {}).get("status") != "completed":
                    last = f"status={(data or {}).get('status')}"
                    continue
                blob = None
                for step in data.get("steps") or []:
                    for part in (step or {}).get("content") or []:
                        if isinstance(part, dict) and part.get("type") == "audio" and part.get("data"):
                            blob = part
                            break
                    if blob:
                        break
                if not blob:
                    last = "no audio blob"
                    continue
                try:
                    raw = base64.b64decode(blob["data"])
                except Exception as exc:  # noqa: BLE001
                    last = f"b64 {exc}"
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(raw)
                if dest.is_file() and dest.stat().st_size > 2000:
                    NARRATION_MODEL = model
                    _GEMINI_KEY_INDEX = ki
                    print(
                        f"TTS_ENGINE=gemini model={model} voice={voice_name} key#{ki} bytes={dest.stat().st_size}",
                        flush=True,
                    )
                    return
                last = "empty audio file"
        if NARRATION_MODEL == model:
            NARRATION_MODEL = None
    raise RuntimeError(last)


async def _tts_async(text: str, voice: str, mp3: Path, srt: Path,
                     rate: str = TTS_RATE, pitch: str = TTS_PITCH) -> None:
    import edge_tts

    comm = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
    sub = edge_tts.SubMaker()
    with mp3.open("wb") as fh:
        async for chunk in comm.stream():
            kind = chunk.get("type")
            if kind == "audio":
                fh.write(chunk["data"])
            elif kind in ("WordBoundary", "SentenceBoundary"):
                sub.feed(chunk)
    srt.write_text(merge_srt(sub.get_srt()), encoding="utf-8")


def _edge_tts_to(text: str, voice: str, mp3: Path, srt: Path,
                 rate: str = TTS_RATE, pitch: str = TTS_PITCH) -> None:
    asyncio.run(_tts_async(text, voice, mp3, srt, rate=rate, pitch=pitch))


def _tts_to(text: str, voice: str, mp3: Path, srt: Path,
            rate: str = TTS_RATE, pitch: str = TTS_PITCH,
            style: str | None = None) -> None:
    """Speak text with the episode's locked engine (Gemini, else Edge)."""
    global NARRATION_ENGINE
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        raise RuntimeError("empty TTS text")
    mp3 = Path(mp3)
    srt = Path(srt)
    srt.parent.mkdir(parents=True, exist_ok=True)
    if not srt.exists():
        srt.write_text("", encoding="utf-8")
    want_gemini = NARRATION_ENGINE in (None, "gemini")
    if want_gemini:
        try:
            _gemini_tts_to(text, mp3, style or NARRATION_STYLE, GEMINI_TTS_VOICE)
            NARRATION_ENGINE = "gemini"
            return
        except Exception as exc:  # noqa: BLE001
            # Never switch actors mid-video. By default also refuse Edge at the
            # start so every Rosa video stays on Charon; the scheduler retries later.
            if NARRATION_ENGINE == "gemini" or not _edge_fallback_allowed():
                raise RuntimeError(
                    f"gemini tts unavailable (Charon only; delaying episode): {exc}"
                ) from exc
            print(f"TTS_ENGINE_FALLBACK=edge reason={_redact(str(exc))[:180]}", flush=True)
            NARRATION_ENGINE = "edge"
    if NARRATION_ENGINE == "gemini":
        raise RuntimeError("gemini already locked; refusing a different narrator")
    NARRATION_ENGINE = "edge"
    print("TTS_ENGINE=edge", flush=True)
    _edge_tts_to(text, voice, mp3, srt, rate=rate, pitch=pitch)


def write_timeline(path: Path, events: list[dict]) -> None:
    path.write_text(json.dumps(events, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_timeline(srt_or_voice: Path) -> list[dict]:
    for cand in (
        srt_or_voice.with_suffix(".timeline.json"),
        srt_or_voice.parent / "voice.timeline.json",
        Path(str(srt_or_voice) + ".timeline.json"),
    ):
        if cand.is_file():
            try:
                data = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    return data
            except (OSError, json.JSONDecodeError):
                pass
    return []



def render_outro_audio(
    voice: str,
    work: Path,
    prefix: str = "outro",
    pace: str = "normal",
) -> tuple[Path, list[tuple[float, float, str]], list[dict], float]:
    """Speak the signature outro with comma and period pauses, not rushed."""
    parts: list[Path] = []
    cues: list[tuple[float, float, str]] = []
    timeline: list[dict] = []
    cursor = 0.0
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    for i, line in enumerate(OUTRO_LINES):
        sub = work / f"{prefix}_line{i}"
        if sub.exists():
            shutil.rmtree(sub, ignore_errors=True)
        sub.mkdir(parents=True)
        wav, srt, dur, tl = render_script_with_pauses(
            line, voice, sub, f"{prefix}{i}", default_kind="outro", pace=pace,
        )
        if dur < 1.2 or not wav.is_file() or wav.stat().st_size < 1000:
            raise RuntimeError(f"outro line {i+1} TTS too short")
        parts.append(wav)
        for ev in tl:
            ev = dict(ev)
            ev["kind"] = "outro"
            ev["start"] = round(float(ev.get("start") or 0) + cursor, 3)
            ev["end"] = round(float(ev.get("end") or 0) + cursor, 3)
            timeline.append(ev)
        for start, end, tx in _parse_srt_cues(srt):
            cues.append((start + cursor, end + cursor, tx))
        cursor += dur
        if i < len(OUTRO_LINES) - 1 and OUTRO_LINE_GAP > 0:
            gap = work / f"{prefix}_gap{i}.wav"
            _make_silence(gap, OUTRO_LINE_GAP)
            parts.append(gap)
            cursor += OUTRO_LINE_GAP
    dest = work / f"{prefix}_all.wav"
    _concat_wavs(parts, dest)
    if OUTRO_SPEED and abs(OUTRO_SPEED - 1.0) >= 0.01:
        dest, cues, timeline, _ = apply_playback_speed(dest, cues, timeline, OUTRO_SPEED)
    return dest, cues, timeline, ffprobe_duration(dest)


def _shift_events(events: list[dict], offset: float) -> list[dict]:
    out = []
    for ev in events:
        ev = dict(ev)
        ev["start"] = round(float(ev.get("start") or 0) + offset, 3)
        ev["end"] = round(float(ev.get("end") or 0) + offset, 3)
        out.append(ev)
    return out


def _shift_cues(cues: list[tuple[float, float, str]], offset: float) -> list[tuple[float, float, str]]:
    return [(s + offset, e + offset, tx) for s, e, tx in cues]


def _copy_part(src: Path, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if src.resolve() != dest.resolve():
        shutil.copyfile(src, dest)
    return dest


def _render_cached_part(
    cache: dict | None,
    key: str,
    work: Path,
    render,
) -> tuple[Path, str, float, list[dict]]:
    """Reuse a previously rendered hook/fact/outro take when building a second CTA mix."""
    shared = Path(cache["dir"]) if cache and cache.get("dir") else work
    rec = (cache or {}).get(key) if cache else None
    if rec and Path(rec["wav"]).is_file():
        return Path(rec["wav"]), rec["srt"], float(rec["dur"]), list(rec["timeline"])
    wav, srt, dur, timeline = render()
    stored_wav = _copy_part(wav, shared / f"{key}.wav")
    if cache is not None:
        cache[key] = {
            "wav": str(stored_wav),
            "srt": srt,
            "dur": dur,
            "timeline": timeline,
        }
    return stored_wav, srt, dur, timeline


def synthesize_voice(
    text: str,
    dest_mp3: Path,
    dest_srt: Path,
    voice: str | None = None,
    include_outro: bool = True,
    include_logo: bool = True,
    hook: str | None = None,
    cta: str | None = None,
    logo_dur: float | None = None,
    cache: dict | None = None,
    reset_engine: bool = True,
    pace: str = "shorts",
) -> str:
    """Generate Indonesian VO for a Short / Reel / TikTok, plus optional CTA and logo.

    Optional `hook` is spoken first (no dead air). Optional `cta` is a short
    brighter line before the signature outro. Pass a `cache` dict with a `dir`
    to reuse hook/fact/outro audio when rendering a second platform CTA.
    Set reset_engine=False when rendering a second mix of the same episode so
    the locked Charon voice/model is not dropped.
    Default pace='shorts' asks Charon to speak ~12% slower via the style note.
    Long-form does not use this function.
    """
    if reset_engine:
        reset_narration_engine()
    fact = _strip_known_outros(text or "")
    fact = PUNCH_RE.sub(lambda m: f" [[{m.group(1).strip()}]] ", fact)
    fact = re.sub(r"\s+", " ", fact).strip()
    hook_text = re.sub(r"\s+", " ", (hook or "").strip())
    cta_text = re.sub(r"\s+", " ", (cta or "").strip())
    if hook_text:
        hook_text = to_spoken_indonesian(hook_text)
    if fact:
        fact = to_spoken_indonesian(fact)
    if hook_text and fact.lower().startswith(hook_text.lower().rstrip(" .")):
        # Avoid speaking the same opening twice if the script already starts that way.
        hook_text = ""
    if not fact and not hook_text:
        raise RuntimeError("Narration text is empty")
    print(
        f"TTS_SPEED body={VOICE_SPEED} outro={OUTRO_SPEED} include_outro={include_outro} "
        f"pace={pace} hook={int(bool(hook_text))} cta={int(bool(cta_text))} "
        f"engine={NARRATION_ENGINE or 'auto'}",
        flush=True,
    )

    start_name = NARRATOR_CANDIDATE
    if voice:
        mapped = next(
            (k for k, cfg in VOICE_CANDIDATES.items() if cfg["voice"] == voice),
            None,
        )
        if mapped:
            start_name = mapped

    # Default v1 (Ardi, gurita voice): three attempts. Do not silently switch to Remy.
    if start_name == "v1":
        attempt_names = ["v1", "v1", "v1"]
    elif start_name in VOICE_CANDIDATES:
        attempt_names = [start_name, start_name, start_name]
    else:
        attempt_names = ["v1", "v1", "v1"]

    last_exc: Exception | None = None
    work = Path(tempfile.mkdtemp(prefix="tts_"))
    logged_fallback = False
    try:
        for name in attempt_names:
            apply_voice_candidate(name)
            candidate = NARRATOR_VOICE
            if name == "v1" and start_name == "v3" and not logged_fallback:
                print(
                    "TTS_FALLBACK using v1 id-ID-ArdiNeural after Remy empty/failed retries",
                    flush=True,
                )
                logged_fallback = True
            try:
                parts_wav: list[Path] = []
                timeline: list[dict] = []
                cues: list[tuple[float, float, str]] = []
                cursor = 0.0
                hook_dur = 0.0
                fact_dur = 0.0

                if hook_text:
                    def _render_hook():
                        hook_dir = work / "hook"
                        hook_dir.mkdir(parents=True, exist_ok=True)
                        return render_script_with_pauses(
                            hook_text, candidate, hook_dir, "hook", default_kind="hook",
                            pace=pace,
                        )
                    hook_wav, hook_srt, hook_dur, hook_tl = _render_cached_part(
                        cache, f"hook_{candidate}_{pace}", work, _render_hook,
                    )
                    # Leading/trailing silence is already stripped per-take in
                    # render_script_with_pauses. A second hook trim was cutting
                    # the first spoken word ("Jangan") when silencedetect misfired.
                    parts_wav.append(hook_wav)
                    timeline.extend(_shift_events(hook_tl, cursor))
                    cues.extend(_shift_cues(_parse_srt_cues(hook_srt), cursor))
                    cursor += hook_dur
                    # Tiny breath only — no dead air after the hook.
                    gap_h = 0.22
                    sil_h = work / "hook_gap.wav"
                    _make_silence(sil_h, gap_h)
                    parts_wav.append(sil_h)
                    cursor += gap_h

                if fact:
                    def _render_fact():
                        fact_dir = work / "fact"
                        fact_dir.mkdir(parents=True, exist_ok=True)
                        return render_script_with_pauses(
                            fact, candidate, fact_dir, "fact", pace=pace,
                        )
                    fact_wav, srt_fact, fact_dur, fact_tl = _render_cached_part(
                        cache, f"fact_{candidate}_{pace}", work, _render_fact,
                    )
                    if not hook_text:
                        trimmed = work / "fact_trim.wav"
                        cut = trim_leading_silence(fact_wav, trimmed)
                        if cut > 0:
                            fact_wav = trimmed
                            fact_dur = ffprobe_duration(fact_wav)
                            srt_fact = _offset_srt(srt_fact, -cut)
                            fact_tl = _shift_events(fact_tl, -cut)
                            for ev in fact_tl:
                                ev["start"] = max(0.0, float(ev["start"]))
                                ev["end"] = max(ev["start"] + 0.05, float(ev["end"]))
                            print(f"TTS_FACT_TRIM cut={cut:.2f}s", flush=True)
                    if not fact_wav.is_file() or fact_wav.stat().st_size < 1000:
                        print(f"TTS_EMPTY voice={candidate} candidate={name}", flush=True)
                        last_exc = RuntimeError(f"empty audio from {candidate}")
                        continue
                    plain_len = len(PUNCH_RE.sub(r"\1", fact))
                    if fact_dur < 4 and plain_len >= 180:
                        print(
                            f"TTS_EMPTY_SHORT voice={candidate} candidate={name} dur={fact_dur:.2f}s",
                            flush=True,
                        )
                        last_exc = RuntimeError(f"audio too short from {candidate}: {fact_dur:.2f}s")
                        continue
                    parts_wav.append(fact_wav)
                    timeline.extend(_shift_events(fact_tl, cursor))
                    cues.extend(_shift_cues(_parse_srt_cues(srt_fact), cursor))
                    fact_start = cursor
                    cursor += fact_dur
                else:
                    fact_start = cursor
                    srt_fact = ""

                srt_outro = ""
                gap = 0.0
                outro_dur = 0.0
                cta_dur = 0.0

                if cta_text:
                    gap_c = 0.30
                    sil_c = work / "cta_pre_gap.wav"
                    _make_silence(sil_c, gap_c)
                    parts_wav.append(sil_c)
                    cursor += gap_c
                    cta_dir = work / "cta"
                    cta_dir.mkdir(parents=True, exist_ok=True)
                    cta_wav, cta_srt, cta_dur, cta_tl = render_script_with_pauses(
                        cta_text, candidate, cta_dir, "cta", default_kind="cta",
                        pace=pace,
                    )
                    if not cta_wav.is_file() or cta_dur < 0.6:
                        raise RuntimeError("CTA TTS too short")
                    parts_wav.append(cta_wav)
                    timeline.extend(_shift_events(cta_tl, cursor))
                    cues.extend(_shift_cues(_parse_srt_cues(cta_srt), cursor))
                    cursor += cta_dur

                if include_outro:
                    gap = OUTRO_GAP / max(OUTRO_SPEED, 0.5)
                    if cta_text:
                        gap = min(gap, 0.55)
                    silence = work / "gap.wav"
                    _make_silence(silence, gap)
                    parts_wav.append(silence)
                    cursor += gap

                    def _render_outro():
                        owav, outro_cues, outro_tl, odur = render_outro_audio(
                            candidate, work / "outro_parts", "outro", pace=pace,
                        )
                        return owav, _format_srt(outro_cues), odur, outro_tl

                    owav, srt_outro, odur, outro_tl = _render_cached_part(
                        cache, f"outro_{candidate}_{pace}", work, _render_outro,
                    )
                    parts_wav.append(owav)
                    outro_start = cursor
                    timeline.extend(_shift_events(outro_tl, cursor))
                    cues.extend(_shift_cues(_parse_srt_cues(srt_outro), cursor))
                    cursor += odur
                    outro_dur = odur + gap

                    spoken = cursor
                    logo_len_guess = (
                        float(logo_dur) if logo_dur is not None
                        else (LOGO_DUR_WITH_HOOK if (hook_text or cta_text) else LOGO_DUR)
                    )
                    min_logo = 0.8 if include_logo else 0.0

                    def _swap_part(old_path, new_path):
                        if old_path is None or new_path is None:
                            return
                        for i, part in enumerate(parts_wav):
                            if part == old_path or Path(part).name == Path(old_path).name:
                                parts_wav[i] = new_path
                                return
                        for i, part in enumerate(parts_wav):
                            if Path(part).name.startswith("fact"):
                                parts_wav[i] = new_path
                                return

                    # Never time-stretch narration to fit the cap. Shrink the logo
                    # first, then trim the fact body at a sentence boundary.
                    reserved_after = cursor - (fact_start + fact_dur)
                    logo_room = (logo_len_guess if include_logo else 0.0)
                    max_fact = MAX_TOTAL - fact_start - reserved_after - logo_room - 0.15
                    if fact_dur > max_fact + 0.05 and fact_dur > 8 and fact_wav is not None:
                        prev_path, prev_dur = fact_wav, fact_dur
                        fact_wav, fact_dur, timeline, cues, delta = trim_part_to_budget(
                            fact_wav, work / "fact_budget_trim.wav",
                            fact_start, prev_dur, ("speech", "punchline"),
                            max(8.0, max_fact), timeline, cues,
                        )
                        if delta:
                            _swap_part(prev_path, fact_wav)
                            cursor = cursor + delta
                            outro_start = outro_start + delta
                            print(
                                f"TTS_SCRIPT_TRIM part=fact from={prev_dur:.2f}s "
                                f"to={fact_dur:.2f}s budget={max_fact:.2f}s",
                                flush=True,
                            )

                    # Still over? Use the tight logo (0.8s) and trim fact again.
                    tight_budget = max(8.0, MAX_TOTAL - min_logo - 0.15)
                    if cursor > tight_budget and fact_dur > 8 and fact_wav is not None:
                        overflow = cursor - tight_budget
                        max_fact2 = max(8.0, fact_dur - overflow)
                        prev_path, prev_dur = fact_wav, fact_dur
                        fact_wav, fact_dur, timeline, cues, delta = trim_part_to_budget(
                            fact_wav, work / "fact_budget_trim2.wav",
                            fact_start, prev_dur, ("speech", "punchline"),
                            max_fact2, timeline, cues,
                        )
                        if delta:
                            _swap_part(prev_path, fact_wav)
                            cursor = cursor + delta
                            outro_start = outro_start + delta
                            print(
                                f"TTS_SCRIPT_TRIM part=fact2 from={prev_dur:.2f}s "
                                f"to={fact_dur:.2f}s budget={max_fact2:.2f}s",
                                flush=True,
                            )

                    # Shrink the planned logo rather than speeding hook, CTA, or fact.
                    if include_logo and cursor + logo_len_guess > MAX_TOTAL:
                        logo_len_guess = max(min_logo, MAX_TOTAL - cursor)

                if not parts_wav:
                    raise RuntimeError("no narration parts to join")
                concat_wav = work / "concat.wav"
                _concat_wavs(parts_wav, concat_wav)
                spoken_dur = ffprobe_duration(concat_wav)

                logo_len = (
                    float(logo_dur) if logo_dur is not None
                    else (LOGO_DUR_WITH_HOOK if (hook_text or cta_text) else LOGO_DUR)
                )
                # After an outro budget pass, use the possibly shortened logo.
                if include_outro:
                    logo_len = logo_len_guess
                if include_logo:
                    room = MAX_TOTAL - spoken_dur
                    if room < 0.25:
                        logo_len = 0.0
                    else:
                        logo_len = min(logo_len, room)
                if include_logo and logo_len > 0.2:
                    sil = work / "logo_silence.wav"
                    _make_silence(sil, logo_len)
                    padded = work / "padded.wav"
                    _concat_wavs([concat_wav, sil], padded)
                    concat_wav = padded
                    timeline.append({
                        "start": round(spoken_dur, 3),
                        "end": round(spoken_dur + logo_len, 3),
                        "text": "RAHASIA DUNIA",
                        "kind": "logo",
                    })

                processed = work / "processed.mp3"
                try:
                    process_voice(concat_wav, processed)
                except RuntimeError:
                    _run_ffmpeg([
                        "ffmpeg", "-y", "-i", str(concat_wav),
                        "-c:a", "libmp3lame", "-q:a", "3", "-ar", "44100", "-ac", "2",
                        str(processed),
                    ])

                srt_joined = _format_srt(cues)
                processed_dur = ffprobe_duration(processed)
                logo_ev = next((e for e in reversed(timeline) if e.get("kind") == "logo"), None)
                last_speech = max(
                    (float(e["end"]) for e in timeline if e.get("kind") != "logo"),
                    default=0.0,
                )
                if processed_dur > MAX_TOTAL + 0.05 and logo_ev:
                    logo_hold = float(logo_ev["end"]) - float(logo_ev["start"])
                    overflow = processed_dur - MAX_TOTAL
                    # Cut logo silence, never hook / CTA / fact speech. Keep >= 0.8s of logo when possible.
                    new_hold = max(0.8, logo_hold - overflow)
                    trim_to = min(MAX_TOTAL, float(logo_ev["start"]) + new_hold)
                    if trim_to + 0.05 >= last_speech and new_hold < logo_hold - 0.02:
                        trimmed = work / "logo_trimmed.mp3"
                        _run_ffmpeg([
                            "ffmpeg", "-y", "-i", str(processed),
                            "-t", f"{trim_to:.3f}",
                            "-c:a", "libmp3lame", "-q:a", "3", "-ar", "44100", "-ac", "2",
                            str(trimmed),
                        ])
                        processed = trimmed
                        logo_ev["end"] = round(min(MAX_TOTAL, float(logo_ev["start"]) + new_hold), 3)
                        print(
                            f"TTS_LOGO_TRIM overflow={overflow:.2f}s new_logo={logo_ev['end']-logo_ev['start']:.2f}s",
                            flush=True,
                        )
                        processed_dur = ffprobe_duration(processed)
                # Trailing silence only. Never globally speed the whole voice track
                # (that made the hook and CTA noticeably faster).
                if processed_dur > MAX_TOTAL + 0.05 and last_speech <= MAX_TOTAL + 0.15:
                    trimmed = work / "tail_trimmed.mp3"
                    _run_ffmpeg([
                        "ffmpeg", "-y", "-i", str(processed),
                        "-t", f"{MAX_TOTAL:.3f}",
                        "-c:a", "libmp3lame", "-q:a", "3", "-ar", "44100", "-ac", "2",
                        str(trimmed),
                    ])
                    processed = trimmed
                    processed_dur = ffprobe_duration(processed)
                    print(f"TTS_TAIL_TRIM dur={processed_dur:.2f}s", flush=True)
                elif processed_dur > MAX_TOTAL + 0.05:
                    print(
                        f"TTS_OVER_BUDGET skipped global squeeze dur={processed_dur:.2f}s "
                        f"speech_end={last_speech:.2f}s",
                        flush=True,
                    )
                shutil.copyfile(processed, dest_mp3)
                dest_srt.write_text(srt_joined, encoding="utf-8")
                write_timeline(dest_srt.with_suffix(".timeline.json"), timeline)
                min_vo = 12.0 if include_outro else 6.0
                assert_narration_audible(dest_mp3, label="TTS voice", min_dur=min_vo)
                if cache is not None:
                    cache["voice"] = candidate
                if NARRATION_ENGINE == "gemini":
                    print(f"TTS_LOCKED engine=gemini voice={GEMINI_TTS_VOICE}", flush=True)
                    return f"gemini:{GEMINI_TTS_VOICE}"
                return candidate
            except Exception as exc:  # noqa: BLE001
                print(f"TTS_CANDIDATE_FAIL voice={candidate}: {exc}", flush=True)
                last_exc = exc
                continue
        raise RuntimeError(f"edge-tts failed: {last_exc}")
    finally:
        # Keep cached hook/fact/outro wavs if the caller provided a durable dir.
        shutil.rmtree(work, ignore_errors=True)




_SRT_BLOCK = re.compile(
    r"(\d+)\s+(\d{2}:\d{2}:\d{2},\d{3})\s+-->\s+(\d{2}:\d{2}:\d{2},\d{3})\s+(.*?)(?=\n\n|\Z)",
    re.S,
)


def _ts_to_sec(ts: str) -> float:
    hh, mm, rest = ts.split(":")
    ss, ms = rest.split(",")
    return int(hh) * 3600 + int(mm) * 60 + int(ss) + int(ms) / 1000.0


def _sec_to_ts(sec: float) -> str:
    if sec < 0:
        sec = 0.0
    ms = int(round(sec * 1000))
    hh, ms = divmod(ms, 3600_000)
    mm, ms = divmod(ms, 60_000)
    ss, ms = divmod(ms, 1000)
    return f"{hh:02d}:{mm:02d}:{ss:02d},{ms:03d}"


def merge_srt(srt: str, max_chars: int = 42, max_dur: float = 2.6) -> str:
    """Merge word-level cues into readable caption lines."""
    cues = []
    for m in _SRT_BLOCK.finditer(srt or ""):
        text = re.sub(r"\s+", " ", m.group(4).replace("\n", " ")).strip()
        if not text:
            continue
        cues.append((_ts_to_sec(m.group(2)), _ts_to_sec(m.group(3)), text))
    if not cues:
        return srt
    merged: list[tuple[float, float, str]] = []
    start, end, words = cues[0]
    for s, e, t in cues[1:]:
        trial = (words + " " + t).strip()
        if (e - start) <= max_dur and len(trial) <= max_chars and (s - end) < 0.35:
            words = trial
            end = e
        else:
            merged.append((start, end, words))
            start, end, words = s, e, t
    merged.append((start, end, words))
    lines = []
    for i, (s, e, t) in enumerate(merged, start=1):
        # wrap to two lines if needed
        if len(t) > 28 and " " in t:
            mid = len(t) // 2
            sp = t.rfind(" ", 0, mid + 8)
            if sp < 8:
                sp = t.find(" ", mid)
            if sp > 0:
                t = t[:sp] + "\n" + t[sp + 1:]
        lines.append(f"{i}\n{_sec_to_ts(s)} --> {_sec_to_ts(e)}\n{t}\n")
    return "\n".join(lines) + "\n"


def allocate_pieces(vo_dur: float, clip_durs: list[float]) -> list[float]:
    """How many seconds to take from each clip so the film tracks the VO, capped at MAX_TOTAL."""
    target = min(MAX_TOTAL, max(MIN_TOTAL, vo_dur + 0.5))
    usable = [min(MAX_PIECE, max(0.0, d)) for d in clip_durs]
    # drop clips that are too short if we still have at least MIN_CLIPS
    kept = [(i, u) for i, u in enumerate(usable) if u >= MIN_PIECE]
    min_keep = min(MIN_CLIPS, len(usable))
    if len(kept) < min_keep:
        # Re-add the longest remaining clips so we can still fill ~1 minute.
        extra = sorted(
            ((i, max(u, 1.0)) for i, u in enumerate(usable) if i not in {k[0] for k in kept}),
            key=lambda x: x[1],
            reverse=True,
        )
        for item in extra:
            kept.append(item)
            if len(kept) >= min_keep:
                break
        kept.sort(key=lambda x: x[0])
    if not kept:
        kept = [(i, max(u, 1.0)) for i, u in enumerate(usable)]
    total_avail = sum(u for _, u in kept)
    if total_avail <= 0:
        return [MIN_PIECE] * len(clip_durs)
    # Use all kept clips (4-8); equal slices toward the VO length
    pieces = [0.0] * len(clip_durs)
    # first pass equal share, capped by availability
    share = target / len(kept)
    leftover = 0.0
    for i, u in kept:
        take = min(u, max(MIN_PIECE, share))
        pieces[i] = take
    s = sum(pieces)
    # adjust up to target if possible
    if s < target - 0.3:
        need = target - s
        for i, u in kept:
            room = u - pieces[i]
            if room <= 0:
                continue
            add = min(room, need)
            pieces[i] += add
            need -= add
            if need <= 0.05:
                break
    elif s > MAX_TOTAL:
        scale = MAX_TOTAL / s
        pieces = [p * scale for p in pieces]
    return pieces


def opening_zoom_filter(width: int, height: int, seconds: float = 2.2, amount: float = 0.12) -> str:
    """Quick zoom-in over the first seconds, then hold. Append after fps=30.

    Expression avoids commas so it is safe inside filter_complex.
    """
    seconds = max(0.4, float(seconds))
    amount = max(0.0, float(amount))
    # 0..1 ease: t/seconds while t < seconds, else 1.
    ramp = f"(lt(t,{seconds:.3f})*t/{seconds:.3f}+gte(t,{seconds:.3f}))"
    return (
        f",scale="
        f"w='trunc(iw*(1+{amount}*{ramp})/2)*2':"
        f"h='trunc(ih*(1+{amount}*{ramp})/2)*2':eval=frame,"
        f"crop={width}:{height}:(in_w-{width})/2:(in_h-{height})/2"
    )


def render_hook_hit(dest: Path, duration: float = 0.85) -> Path:
    """Original whoosh + soft impact for the opening. Not a third-party sample."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    duration = max(0.5, min(1.4, float(duration)))
    # Pink-noise whoosh that falls away, plus a short low hit just after t=0.
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", "anoisesrc=d=0.55:c=pink:r=44100:a=1",
        "-f", "lavfi", "-i", "sine=frequency=85:sample_rate=44100:duration=0.28",
        "-f", "lavfi", "-i", "anoisesrc=d=0.12:c=white:r=44100:a=0.5",
        "-filter_complex",
        (
            "[0]highpass=f=500,lowpass=f=6500,afade=t=in:d=0.03,afade=t=out:st=0.16:d=0.32,volume=0.55[whoosh];"
            "[1]afade=t=out:st=0.05:d=0.22,volume=0.7,adelay=70|70[thump];"
            "[2]lowpass=f=900,afade=t=out:st=0.03:d=0.08,volume=0.35,adelay=70|70[click];"
            "[thump][click]amix=inputs=2:duration=longest:normalize=0[hit];"
            "[whoosh][hit]amix=inputs=2:duration=longest:normalize=0,"
            f"atrim=0:{duration:.3f},alimiter=limit=0.89,"
            "aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[a]"
        ),
        "-map", "[a]",
        "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
        str(dest),
    ]
    _run_ffmpeg(cmd, timeout=30)
    if not dest.is_file() or dest.stat().st_size < 1000:
        raise RuntimeError("Failed to render opening hook hit")
    return dest


def mix_opening_hit(voice_mix: Path, dest: Path, work: Path | None = None) -> Path:
    """Layer a short whoosh/hit under the first second of an already-mixed bed."""
    work = Path(work) if work is not None else dest.parent
    hit = render_hook_hit(work / "hook_hit.m4a")
    _run_ffmpeg([
        "ffmpeg", "-y", "-i", str(voice_mix), "-i", str(hit),
        "-filter_complex",
        (
            "[0:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[base];"
            "[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume=0.42[hit];"
            "[base][hit]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,"
            "alimiter=limit=0.95[a]"
        ),
        "-map", "[a]",
        "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
        str(dest),
    ], timeout=60)
    if dest.is_file() and dest.stat().st_size > 1000:
        return dest
    return voice_mix


def vertical_segment(src: Path, dest: Path, duration: float, logo: bool = False, zoom: bool = False) -> None:
    """9:16 1080x1920 muted segment, start at a slight offset when the source is longer."""
    src_dur = ffprobe_duration(src)
    duration = max(0.8, duration)
    start = 0.0
    if src_dur > duration + 1.5:
        start = min(src_dur - duration, max(0.0, (src_dur - duration) * 0.2))
    grade = GRADE_VF
    if logo:
        # Darken the silent logo hold so cream "RAHASIA DUNIA" stays readable.
        grade = GRADE_VF + ",eq=brightness=-0.16:contrast=0.92:saturation=0.7,vignette=PI/5"
    zoom_vf = opening_zoom_filter(1080, 1920) if zoom and not logo else ""
    vf = (
        "split=2[orig][blur];"
        "[blur]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,gblur=sigma=25[bg];"
        "[orig]scale=1080:1920:force_original_aspect_ratio=decrease[fg];"
        f"[bg][fg]overlay=(W-w)/2:(H-h)/2,{grade},format=yuv420p,fps=30{zoom_vf}"
    )
    cmd = [
        "ffmpeg", "-y",
        "-ss", f"{start:.3f}",
        "-t", f"{duration:.3f}",
        "-i", str(src),
        "-filter_complex", vf,
        "-an",
        "-c:v", "libx264", "-preset", "fast", "-crf", "20",
        "-profile:v", "high", "-level", "4.1", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(dest),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if r.returncode != 0 or not dest.is_file() or dest.stat().st_size < 1000:
        raise RuntimeError((r.stderr or "")[-400:])


def concat_segments(segments: list[Path], dest: Path) -> None:
    lst = dest.with_suffix(".txt")
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in segments), encoding="utf-8")
    cmd = [
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
        "-c", "copy", str(dest),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if r.returncode != 0 or not dest.is_file():
        # re-encode fallback
        cmd = [
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
            "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-an",
            str(dest),
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if r.returncode != 0 or not dest.is_file():
            raise RuntimeError((r.stderr or "")[-400:])



def _sec_to_ass(sec: float) -> str:
    if sec < 0:
        sec = 0.0
    cs = int(round(sec * 100))
    hh, cs = divmod(cs, 360000)
    mm, cs = divmod(cs, 6000)
    ss, cs = divmod(cs, 100)
    return f"{hh}:{mm:02d}:{ss:02d}.{cs:02d}"


def _ass_escape(text: str) -> str:
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


def _normalize_cue_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\\N", " ").replace("\n", " ")).lower()


def _is_outro_cue(text: str) -> bool:
    n = _normalize_cue_text(text)
    return (
        "belum mengikuti kami" in n
        or "sudah mengikuti kami" in n
        or "terakhir kita bertemu" in n
        or "sedang berkembang setiap saat" in n
        or "anda sedang berkembang" in n
        or "belum mengikuti rahasia dunia" in n
        or "sudah bersama rahasia dunia" in n
        or "tidak mengikuti rahasia dunia" in n
        or "sudah mengikuti rahasia dunia" in n
        or "kali terakhir kita bertemu" in n
        or "kamu sedang tumbuh" in n
        or "ilmu itu mahal" in n
        or "yang terakhir kali kita bertemu" in n
    )


def _strip_known_outros(text: str) -> str:
    """Remove outro lines if a fact script already included them."""
    t = (text or "").strip()
    if not t:
        return ""
    for line in (*OUTRO_LINES, OUTRO_TEXT, *LEGACY_OUTRO_LINES, YT_LONG_CTA_TEXT):
        t = re.sub(re.escape(line), " ", t, flags=re.I)
    t = re.sub(r"\s+", " ", t).strip(" .")
    return t



def make_black_segment(dest: Path, duration: float) -> None:
    """Pure black 9:16 hold for a punchline."""
    duration = max(0.6, duration)
    _run_ffmpeg([
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"color=c=black:s=1080x1920:r=30:d={duration:.3f}",
        "-an",
        "-c:v", "libx264", "-preset", "fast", "-crf", "20",
        "-pix_fmt", "yuv420p", "-r", "30",
        "-movflags", "+faststart",
        str(dest),
    ], timeout=60)


def plan_visual_shots(timeline: list[dict]) -> list[dict]:
    """Hard cuts on phrase starts, 2-7s clips, black for punchlines, logo at the end.

    Pause gaps between spoken units belong to the previous shot so the stitched
    picture covers the full voice timeline (including the 1.5s pre-punch silence).
    """
    if not timeline:
        return []
    events = sorted(timeline, key=lambda e: float(e.get("start") or 0))
    end_t = max(float(e.get("end") or 0) for e in events)
    intervals: list[dict] = []
    for i, ev in enumerate(events):
        start = float(ev.get("start") or 0)
        ev_end = float(ev.get("end") or start)
        nxt = float(events[i + 1]["start"]) if i + 1 < len(events) else end_t
        until = max(ev_end, nxt)
        kind = ev.get("kind") or "speech"
        if kind == "punchline":
            visual = "black"
        elif kind == "logo":
            visual = "logo"
        else:
            visual = "clip"
        intervals.append({
            "kind": visual,
            "start": start,
            "duration": max(0.05, until - start),
            "text": ev.get("text") or "",
        })

    shots: list[dict] = []

    def split_clip(start: float, dur: float) -> None:
        left = dur
        pos = start
        while left > 0.05:
            if left <= MAX_PIECE:
                take = left
            elif left - MAX_PIECE < MIN_PIECE:
                take = left / 2.0
            else:
                take = MAX_PIECE
            shots.append({"kind": "clip", "start": pos, "duration": take})
            pos += take
            left -= take

    buf: dict | None = None
    for iv in intervals:
        if iv["kind"] != "clip":
            if buf:
                split_clip(buf["start"], buf["duration"])
                buf = None
            shots.append(iv)
            continue
        if buf is None:
            buf = dict(iv)
            continue
        if buf["duration"] + iv["duration"] <= MAX_PIECE:
            buf["duration"] += iv["duration"]
        else:
            split_clip(buf["start"], buf["duration"])
            buf = dict(iv)
    if buf:
        split_clip(buf["start"], buf["duration"])
    return shots


def hook_font_size(text: str, play_h: int) -> int:
    """Shrink the hook font so 2–3 complete lines fit without ellipsis."""
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    longest = max((len(ln) for ln in lines), default=0)
    tall = play_h >= 1600
    if len(lines) >= 3:
        base = 70 if tall else 48
    elif len(lines) == 2 and longest > 22:
        base = 82 if tall else 56
    else:
        base = 92 if tall else 62
    if longest > 26:
        base -= 8
    if longest > 32:
        base -= 8
    return max(50 if tall else 36, base)


def hook_ass_tags(play_w: int, play_h: int, duration: float = 2.0, font_size: int | None = None, lines: int = 2) -> str:
    """Bigger pop/zoom-in plus a short shake, parked in the upper third."""
    x = play_w // 2
    y = int(play_h * (0.18 if lines >= 3 else 0.22))
    fade_out = 220 if duration >= 0.8 else 80
    fs = f"\\fs{int(font_size)}" if font_size else ""
    return (
        rf"{{\an8\pos({x},{y})\fad(40,{fade_out}){fs}"
        rf"\fscx48\fscy48\bord10"
        rf"\t(0,220,\fscx120\fscy120)"
        rf"\t(220,360,\fscx100\fscy100)"
        rf"\t(360,460,\frz3\fscx104\fscy100)"
        rf"\t(460,560,\frz-3\fscx100\fscy104)"
        rf"\t(560,680,\frz0\fscx100\fscy100)}}"
    )


def gather_fonts_dir(dest: Path, *font_paths: str | None) -> Path:
    """Copy caption and hook fonts into one folder so libass can see them."""
    dest.mkdir(parents=True, exist_ok=True)
    for src in font_paths:
        if not src:
            continue
        p = Path(src)
        if not p.is_file():
            continue
        target = dest / p.name
        if not target.is_file():
            shutil.copyfile(p, target)
    return dest


def render_cta_sticker(dest: Path, platform: str, width: int = 920, height: int = 220) -> Path:
    """Original subscribe/follow + like pills (not a platform trademark)."""
    from PIL import Image, ImageDraw, ImageFont

    dest = Path(dest)
    width = max(480, int(width))
    height = max(140, int(height))
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    font_path = find_hook_font() or find_font()
    font_sz = max(28, int(height * 0.36))
    try:
        font = ImageFont.truetype(font_path, font_sz) if font_path else ImageFont.load_default()
    except (OSError, ValueError):
        font = ImageFont.load_default()

    pad = int(height * 0.12)
    gap = int(width * 0.04)
    # Subscribe/follow takes ~58% of the row, like takes the rest.
    mid = int(width * 0.60)
    left_box = (pad, pad, mid - gap // 2, height - pad)
    right_box = (mid + gap // 2, pad, width - pad, height - pad)

    def pill(xy, fill, outline, text, text_fill, text_x=None):
        draw.rounded_rectangle(xy, radius=max(18, height // 5), fill=fill, outline=outline, width=max(3, height // 40))
        bbox = draw.textbbox((0, 0), text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        x0, y0, x1, y1 = xy
        tx = (text_x if text_x is not None else x0 + (x1 - x0 - tw) / 2) - bbox[0]
        ty = y0 + (y1 - y0 - th) / 2 - bbox[1]
        draw.text((tx, ty), text, font=font, fill=text_fill)

    left = "SUBSCRIBE" if platform == "youtube" else "FOLLOW"
    pill(left_box, (176, 18, 34, 255), (255, 245, 230, 255), left, (255, 245, 230, 255))

    # Geometric original thumbs-up on the left of the LIKE pill.
    x0, y0, x1, y1 = right_box
    pill(right_box, (255, 245, 230, 255), (20, 16, 12, 255), "LIKE", (20, 16, 12, 255),
         text_x=x0 + (x1 - x0) * 0.42)
    bw = max(16, int((y1 - y0) * 0.28))
    cx = x0 + int((x1 - x0) * 0.18)
    cy = (y0 + y1) / 2 + int(height * 0.04)
    # Fist
    draw.rounded_rectangle((cx - bw, cy - bw * 0.6, cx + bw * 0.7, cy + bw * 0.85), radius=bw * 0.25, fill=(20, 16, 12, 255))
    # Thumb
    draw.rounded_rectangle((cx - bw * 0.15, cy - bw * 1.55, cx + bw * 0.7, cy - bw * 0.2), radius=bw * 0.3, fill=(20, 16, 12, 255))

    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest, "PNG")
    return dest



def write_ass(
    srt: Path,
    dest: Path,
    duration: float,
    font_name: str = "EB Garamond",
    overlays: dict | None = None,
    play_res: tuple[int, int] = (1080, 1920),
) -> None:
    """Centered small cream serif captions, ALL CAPS, static phrases; logo at the end.

    Optional overlays: hook_text (0-2s pop-in), sticker (end CTA), hook_font,
    hook_end, cta_start, cta_end.
    """
    overlays = overlays or {}
    play_w, play_h = play_res
    raw = srt.read_text(encoding="utf-8") if srt.is_file() else ""
    timeline = load_timeline(srt)
    events: list[str] = []
    hook_end = float(overlays.get("hook_end") or 0.0)
    hook_text = str(overlays.get("hook_text") or "").strip()
    if hook_text:
        hook_end = hook_end or HOOK_ONSCREEN
    logo_start = None
    hook_kinds_end = 0.0
    cta_start = overlays.get("cta_start")
    cta_end = overlays.get("cta_end")
    if cta_start is None or cta_end is None:
        cta_evs = [e for e in timeline if e.get("kind") == "cta"]
        if cta_evs:
            cta_start = float(cta_evs[0]["start"])
            cta_end = float(cta_evs[-1]["end"])
    for ev in timeline:
        kind = ev.get("kind")
        if kind == "logo":
            logo_start = float(ev.get("start") or 0)
        if kind == "hook":
            hook_kinds_end = max(hook_kinds_end, float(ev.get("end") or 0))
    caption_hold_until = max(hook_end, hook_kinds_end) if hook_text else 0.0
    for m in _SRT_BLOCK.finditer(raw):
        text = m.group(4).strip()
        if not text:
            continue
        start = _ts_to_sec(m.group(2))
        end = max(_ts_to_sec(m.group(3)), start + 0.2)
        if logo_start is not None and start >= logo_start - 0.05:
            continue
        if caption_hold_until and start < caption_hold_until - 0.05:
            continue
        if (
            cta_start is not None and cta_end is not None
            and start >= float(cta_start) - 0.05 and start <= float(cta_end) + 0.05
        ):
            continue
        cap = re.sub(r"\s+", " ", text.replace("\\N", " ").replace("\n", " ")).upper()
        style = "Punch" if _is_punch_at(timeline, start) or _is_outro_cue(text) else "Caption"
        if _is_outro_cue(text):
            style = "Caption"
        events.append(
            f"Dialogue: 0,{_sec_to_ass(start)},{_sec_to_ass(end)},"
            f"{style},,0,0,0,,{{\\an5}}{_ass_escape(cap)}"
        )
    hook_size = hook_font_size(hook_text, play_h) if hook_text else (86 if play_h >= 1600 else 58)
    hook_lines = len([ln for ln in (hook_text or "").splitlines() if ln.strip()])
    if hook_text:
        hold = min(max(float(hook_end or HOOK_ONSCREEN), hook_kinds_end, 1.6), 3.0)
        tags = hook_ass_tags(play_w, play_h, hold, font_size=hook_size, lines=hook_lines)
        events.insert(
            0,
            f"Dialogue: 5,0:00:00.00,{_sec_to_ass(hold)},"
            f"Hook,,0,0,0,,{tags}{_ass_escape(hook_text)}",
        )
    sticker = str(overlays.get("sticker") or "").strip()
    if sticker and cta_start is not None and not overlays.get("skip_ass_sticker", True):
        st = max(0.0, float(cta_start))
        en = float(cta_end) if cta_end is not None else st + 4.0
        if logo_start is not None:
            en = max(en, float(duration))
        else:
            en = min(float(duration), max(en, st + 3.0))
        sx = play_w // 2
        sy = int(play_h * 0.82)
        stag = (
            f"{{\\an2\\pos({sx},{sy})\\fad(120,160)"
            f"\\fscx80\\fscy80\\t(0,200,\\fscx108\\fscy108)"
            f"\\t(200,320,\\fscx100\\fscy100)}}"
        )
        events.append(
            f"Dialogue: 4,{_sec_to_ass(st)},{_sec_to_ass(en)},"
            f"Sticker,,0,0,0,,{stag}{_ass_escape(sticker)}"
        )
    if logo_start is not None:
        lend = max(duration, logo_start + LOGO_DUR_WITH_HOOK)
        events.append(
            f"Dialogue: 0,{_sec_to_ass(logo_start)},{_sec_to_ass(lend)},"
            f"Logo,,0,0,0,,{{\\an5\\fsp10\\fad(900,400)}}{_ass_escape('RAHASIA DUNIA')}"
        )
    hook_font = str(overlays.get("hook_font") or "Bebas Neue")
    sticker_size = 42 if play_h >= 1600 else 32
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {play_w}
PlayResY: {play_h}
WrapStyle: 1
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font_name},40,&H00D2E4EC,&H000000FF,&H64000000,&H80000000,0,0,0,0,100,100,1.2,0,1,0,2,5,80,80,0,1
Style: Punch,{font_name},48,&H00D2E4EC,&H000000FF,&H40000000,&H80000000,0,0,0,0,100,100,1.8,0,1,1,3,5,80,80,0,1
Style: Logo,{font_name},68,&H00D2E4EC,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,4.0,0,1,3,4,5,80,80,0,1
Style: Hook,{hook_font},{hook_size},&H0000F5FF,&H000000FF,&H00000000,&H96000000,-1,0,0,0,100,100,1.0,0,1,10,4,8,50,50,0,1
Style: Sticker,{hook_font},{sticker_size},&H00FFFFFF,&H000000FF,&H00220FB0,&H80000000,1,0,0,0,100,100,1.6,0,1,5,2,2,60,60,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    dest.write_text(header + "\n".join(events) + "\n", encoding="utf-8")



def _is_punch_at(timeline: list[dict], t0: float) -> bool:
    for ev in timeline:
        if ev.get("kind") != "punchline":
            continue
        if float(ev.get("start") or 0) - 0.05 <= t0 <= float(ev.get("end") or 0) + 0.05:
            return True
    return False


def _run_ffmpeg(cmd: list[str], timeout: int = 240) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or "")[-500:])



def fit_voice_budget(src: Path, dest: Path, srt_text: str, budget: float = VOICE_BUDGET) -> tuple[Path, str]:
    """Kept for compatibility. Never time-stretches narration; just copies the take."""
    if src != dest:
        shutil.copyfile(src, dest)
    return dest, srt_text


def mux_voice_music_captions(
    video: Path,
    voice: Path,
    music: Path | None,
    srt: Path,
    dest: Path,
    font: str | None,
    overlays: dict | None = None,
) -> None:
    """Mix ducked music + VO, burn ASS captions, mux into dest. Multi-step for reliability."""
    vo_dur = ffprobe_duration(voice)
    vid_dur = ffprobe_duration(video)
    out_dur = min(MAX_TOTAL, max(vid_dur, vo_dur, min(MIN_TOTAL, vo_dur)))
    fade = min(FADE_SEC, max(0.3, out_dur / 8))
    fade_out_st = max(0.0, out_dur - fade)
    timeline = load_timeline(srt)
    logo_ev = next((e for e in timeline if e.get("kind") == "logo"), None)
    logo_at = float(logo_ev["start"]) if logo_ev else max(0.0, out_dur - LOGO_DUR)
    music = resolve_music(music)
    work = Path(tempfile.mkdtemp(prefix="mux_"))
    prepared = work / "music_bed.m4a"
    try:
        music = loop_music_to_duration(music, prepared, out_dur + 1.0)
        print(f"MUSIC_BED=1 dur={ffprobe_duration(music):.1f}s", flush=True)
    except Exception as exc:
        print(f"MUSIC_BED_FALLBACK={exc}", flush=True)
    mixed = work / "mixed.m4a"
    captioned = work / "captioned.mp4"
    ass = work / "captions.ass"
    font_name = "EB Garamond"
    low = (font or "").lower()
    if "garamond" in low:
        font_name = "EB Garamond"
    elif "liberation" in low or "times" in low:
        font_name = "Liberation Serif"
    elif font:
        font_name = Path(font).stem.replace("-Regular", "").replace("_", " ")
    overlays = dict(overlays or {})
    timeline_cta = [e for e in timeline if e.get("kind") == "cta"]
    if timeline_cta and overlays.get("cta_start") is None:
        overlays["cta_start"] = float(timeline_cta[0]["start"])
        overlays["cta_end"] = float(timeline_cta[-1]["end"])
    hook_font_path = find_hook_font()
    if hook_font_path and not overlays.get("hook_font"):
        overlays["hook_font"] = hook_font_family(hook_font_path)
    write_ass(srt, ass, out_dur, font_name=font_name, overlays=overlays)
    fontdir = gather_fonts_dir(work / "fonts", font, hook_font_path, find_font())

    # 1) Audio mix
    acmd = ["ffmpeg", "-y", "-i", str(voice)]
    if music:
        acmd += ["-stream_loop", "-1", "-i", str(music)]
        # IMPORTANT: sidechaincompress outputs ducked *music only*.
        # The voice must be amixed back in, or the final file is music-only.
        afilt = music_voice_mix_filter(out_dur, fade, fade_out_st)
        acmd += ["-t", f"{out_dur:.3f}", "-filter_complex", afilt, "-map", "[a]",
                 "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2", str(mixed)]
        try:
            _run_ffmpeg(acmd)
        except RuntimeError:
            afilt = (
                f"[0:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume={VOICE_VOL},apad,atrim=0:{out_dur:.3f}[vo];"
                f"[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume={MUSIC_DUCK_DB}dB,"
                f"afade=t=in:st=0:d={fade:.3f},afade=t=out:st={fade_out_st:.3f}:d={fade:.3f},atrim=0:{out_dur:.3f}[mus];"
                f"[vo][mus]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,alimiter=limit=0.95[a]"
            )
            acmd[acmd.index("-filter_complex") + 1] = afilt
            _run_ffmpeg(acmd)
    else:
        raise RuntimeError("Background music is required; refusing to render a voice-only video.")

    # 1b) Normalize loudness (~-14 LUFS, voice-dominant)
    normed = work / "mixed_norm.m4a"
    try:
        _run_ffmpeg([
            "ffmpeg", "-y", "-i", str(mixed),
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
            "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
            str(normed),
        ])
        if normed.is_file() and normed.stat().st_size > 1000:
            mixed = normed
    except RuntimeError:
        pass

    # Confirm the mix still contains the voice (sidechaincompress alone would not).
    assert_narration_audible(mixed, label="mixed audio", min_dur=min(out_dur, 12.0))
    corr = assert_mix_contains_voice(mixed, voice)
    print(f"VO_MIX_CORR={corr:.3f}", flush=True)
    music_stats = assert_mix_contains_music(mixed, voice, music)
    print(
        f"MUSIC_OK=1 low_band={music_stats['mix_low']:.1f}dB voice_low={music_stats['voice_low']:.1f}dB "
        f"delta={music_stats['delta']:.1f}dB",
        flush=True,
    )

    # 2) Burn captions (ASS is more reliable than force_style commas)
    ass_arg = str(ass).replace("\\", "\\\\").replace(":", "\\:").replace("'", r"\'")
    fonts_arg = str(fontdir).replace("\\", "\\\\").replace(":", "\\:")
    vf = f"ass={ass_arg}:fontsdir={fonts_arg}"
    pad = max(0.0, out_dur - vid_dur)
    if pad > 0.04:
        vf = vf + f",tpad=stop_mode=clone:stop_duration={pad:.3f}"
    vcmd = [
        "ffmpeg", "-y", "-i", str(video), "-t", f"{out_dur:.3f}",
        "-vf", vf, "-an",
        "-c:v", "libx264", "-preset", "fast", "-crf", "20",
        "-profile:v", "high", "-level", "4.1", "-pix_fmt", "yuv420p", "-r", "30",
        str(captioned),
    ]
    try:
        _run_ffmpeg(vcmd)
    except RuntimeError:
        # fallback: no captions rather than failing the whole episode? Better retry with subtitles=
        vcmd[vcmd.index("-vf") + 1] = f"subtitles={str(srt)}"
        try:
            _run_ffmpeg(vcmd)
        except RuntimeError:
            # last resort: video without captions
            shutil.copyfile(video, captioned)

    # 2b) Original subscribe/follow + like sticker during the end CTA, held
    # through the logo so a loop lands on the opening hook more naturally.
    sticker_png = overlays.get("sticker_png")
    platform = str(overlays.get("platform") or "")
    cta_start = overlays.get("cta_start")
    if cta_start is not None and not sticker_png:
        try:
            sticker_png = render_cta_sticker(work / "cta_sticker.png", platform or "youtube")
        except Exception as exc:  # noqa: BLE001
            print(f"CTA_STICKER_SKIP={exc}", flush=True)
            sticker_png = None
    if sticker_png and Path(sticker_png).is_file() and cta_start is not None:
        st = max(0.0, float(cta_start))
        en = float(overlays.get("cta_end") or st + 4.0)
        en = max(en, out_dur)
        stamped = work / "stickered.mp4"
        ov = (
            f"[1:v]format=rgba,scale=780:-1,"
            f"fade=t=in:st={st:.3f}:d=0.22:alpha=1,"
            f"fade=t=out:st={max(st, en-0.25):.3f}:d=0.22:alpha=1[st];"
            f"[0:v][st]overlay=x=(W-w)/2:y=H-h-280+if(lt(t\\,{st}+0.25)\\,20*(1-(t-{st})/0.25)\\,0)"
            f":enable='gte(t,{st:.3f})'[v]"
        )
        try:
            _run_ffmpeg([
                "ffmpeg", "-y", "-i", str(captioned),
                "-loop", "1", "-t", f"{out_dur:.3f}", "-i", str(sticker_png),
                "-filter_complex", ov, "-map", "[v]", "-an",
                "-c:v", "libx264", "-preset", "fast", "-crf", "20",
                "-pix_fmt", "yuv420p", "-r", "30",
                str(stamped),
            ])
            if stamped.is_file() and stamped.stat().st_size > 1000:
                captioned = stamped
        except RuntimeError as exc:
            print(f"CTA_STICKER_OVERLAY_SKIP={exc}", flush=True)

    # 3) Mux
    _run_ffmpeg([
        "ffmpeg", "-y", "-i", str(captioned), "-i", str(mixed),
        "-t", f"{out_dur:.3f}",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart",
        str(dest),
    ])
    if not dest.is_file() or dest.stat().st_size < 1000:
        shutil.rmtree(work, ignore_errors=True)
        raise RuntimeError("mux produced an empty file")
    shutil.rmtree(work, ignore_errors=True)

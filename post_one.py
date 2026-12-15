#!/usr/bin/env python3
"""Build one inspirational 9:16 episode and publish it as a Facebook Reel+Story, plus YouTube Short (TikTok and Instagram optional)."""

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
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

def _bootstrap_venv() -> None:
    """Re-exec into local .venv when edge-tts is not in this interpreter (box routine stays `python3 post_one.py`)."""
    if os.environ.get("FBREELS_VENV_OK") == "1":
        return
    try:
        import edge_tts  # noqa: F401
        return
    except ImportError:
        pass
    base = Path(__file__).resolve().parent
    for rel in ((".venv/bin/python",), (".venv/Scripts/python.exe",)):
        py = base.joinpath(*rel)
        if py.is_file():
            env = os.environ.copy()
            env["FBREELS_VENV_OK"] = "1"
            os.execve(str(py), [str(py), *sys.argv], env)
    # leave a clear error later when TTS is needed

_bootstrap_venv()

import episode
import hook_gen

BASE = Path(__file__).resolve().parent
SECRETS = BASE / "secrets"
TOKEN_PATH = SECRETS / "page_token"
POSTED_PATH = BASE / "posted.json"
LOG_PATH = BASE / "post.log"

DEFAULT_PAGE_ID = "1541912895665344"
PAGE_ID = DEFAULT_PAGE_ID
MUSIC_DIR = BASE / "music"
MUSIC_EXTS = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".flac", ".opus"}
FADE_SEC = 1.5
TARGET_LUFS = -16.0
GRAPH = "https://graph.facebook.com/v21.0"
ZONE = ZoneInfo("Asia/Makassar")
ZONE_LABEL = "WITA"

THEMES: dict[str, list[str]] = {
    "space": ["space", "galaxy", "universe", "stars", "nebula"],
    "mystery": ["ancient ruins", "temple", "fog", "desert ruins", "archaeology"],
    "nature": ["nature", "forest", "wildlife", "waterfall", "mountains"],
    "ocean": ["ocean", "underwater", "sea", "coral reef", "waves"],
    "tubuh": ["human body", "anatomy", "heartbeat", "human eye", "skeleton"],
    "sains": ["lightning", "laboratory", "volcano", "earth from space", "microscope"],
}

CAPTIONS: dict[str, list[str]] = {
    "space": [
        "Di luar sana, masih banyak yang belum kita pahami.",
        "Langit malam menyimpan rahasia yang tak terduga.",
        "Galaksi ini lebih luas dari yang kita bayangkan.",
        "Di antara bintang-bintang, kita hanya setitik debu.",
    ],
    "mystery": [
        "Ada yang tersembunyi di balik kabut ini.",
        "Tidak semua yang gelap berarti kosong.",
        "Tempat ini menyimpan cerita yang tak pernah diceritakan.",
        "Semakin lama dipandang, semakin banyak yang terasa janggal.",
    ],
    "nature": [
        "Alam selalu punya cara untuk membuat kita terdiam.",
        "Di hutan, waktu seperti berjalan pelan.",
        "Keindahan seperti ini tak butuh banyak kata.",
        "Di sini, dunia terasa lebih jujur.",
    ],
    "ocean": [
        "Di bawah permukaan, dunia lain sedang bergerak.",
        "Laut menyimpan lebih banyak rahasia daripada daratan.",
        "Gelombang ini sudah mengembara lebih jauh dari kita.",
        "Yang terlihat di permukaan hanyalah sebagian kecil ceritanya.",
    ],
    "tubuh": [
        "Tubuhmu menyimpan fakta yang sering terlewat.",
        "Di balik yang biasa, ada mekanisme yang luar biasa.",
        "Kamu membawanya setiap hari, tanpa selalu memahaminya.",
        "Ada dunia yang bergerak diam-diam di dalam dirimu.",
    ],
    "sains": [
        "Sains sering lebih mengejutkan daripada fiksi.",
        "Hukum alam bekerja, meski kita tidak sedang memperhatikannya.",
        "Yang terlihat biasa, sering menyimpan penjelasan yang indah.",
        "Dunia ini bisa dipahami... dan tetap membuat kita kagum.",
    ],
}

HASHTAGS: dict[str, str] = {
    "space": "#RahasiaDunia #LuarAngkasa #Galaksi #Universe",
    "mystery": "#RahasiaDunia #Misteri #Sejarah #Tersembunyi",
    "nature": "#RahasiaDunia #Alam #Hewan #Nature",
    "ocean": "#RahasiaDunia #Laut #Ocean #Hewan",
    "tubuh": "#RahasiaDunia #TubuhManusia #Sains #Fakta",
    "sains": "#RahasiaDunia #Sains #Pengetahuan #Fakta",
}

MIN_PREF_SEC = 8
MAX_PREF_SEC = 60
MAX_OUT_SEC = 90
CURL_UA = "fbreels-poster/1.0"


class PostError(Exception):
    pass


def now_wita() -> datetime:
    return datetime.now(ZONE)


def ts() -> str:
    return now_wita().strftime("%Y-%m-%d %H:%M:%S") + f" {ZONE_LABEL}"


def iso_now() -> str:
    return now_wita().isoformat(timespec="seconds")


# Two guaranteed slots per WITA day. Morning covers a late GitHub cron
# (today's 06:43 job arrived at 11:27). Evening after midnight still
# belongs to the previous night, so a 00:30 late run cannot double-post.
SLOT_MORNING_START = 5   # 05:00 inclusive
SLOT_EVENING_START = 16  # 16:00 inclusive


def parse_posted_time(value: object) -> datetime | None:
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        ts = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=ZONE)
    return ts.astimezone(ZONE)


def post_slot(ts: datetime) -> str:
    """Return 'YYYY-MM-DD-pagi' or 'YYYY-MM-DD-malam' in WITA."""
    local = ts.astimezone(ZONE)
    hour = local.hour
    if SLOT_MORNING_START <= hour < SLOT_EVENING_START:
        return f"{local.date().isoformat()}-pagi"
    if hour >= SLOT_EVENING_START:
        return f"{local.date().isoformat()}-malam"
    prev = (local.date() - timedelta(days=1)).isoformat()
    return f"{prev}-malam"


def successful_facebook_post(record: dict) -> bool:
    return bool(record.get("reel_url") or record.get("reel_id") or record.get("reel_post_id"))


def facebook_attempted(record: dict) -> bool:
    """True if this slot already tried Facebook (success or recorded failure)."""
    if successful_facebook_post(record):
        return True
    if record.get("facebook_attempted") or record.get("facebook_error"):
        return True
    story = record.get("story") if isinstance(record.get("story"), dict) else {}
    return bool(story)

# --backfill: extra YouTube Short/TikTok for a slot that was missed earlier. Never touches Facebook/Instagram and is
# invisible to the slot gates, so the next scheduled slot still posts normally (no double post, no skipped slot).
BACKFILL = False


def records_in_slot(records: list[dict], slot: str) -> list[dict]:
    found: list[dict] = []
    for rec in records:
        if rec.get('backfill'):
            continue
        ts = parse_posted_time(rec.get("timestamp"))
        if ts is None:
            continue
        if post_slot(ts) == slot:
            found.append(rec)
    return found


def posts_in_slot(records: list[dict], slot: str) -> list[dict]:
    return [rec for rec in records_in_slot(records, slot) if successful_facebook_post(rec)]


def current_slot_post(records: list[dict], now: datetime | None = None) -> dict | None:
    slot = post_slot(now or now_wita())
    found = posts_in_slot(records, slot)
    return found[-1] if found else None


def current_slot_attempt(records: list[dict], now: datetime | None = None) -> dict | None:
    """Last record in this WITA slot, including a failed Facebook attempt."""
    found = records_in_slot(records, post_slot(now or now_wita()))
    return found[-1] if found else None


def successful_youtube_post(record: dict) -> bool:
    yt = record.get("youtube") if isinstance(record.get("youtube"), dict) else {}
    if not yt or (yt.get("skipped") and not yt.get("ok")):
        return False
    return bool(yt.get("ok") and (yt.get("video_id") or yt.get("url")))


def current_slot_youtube(records: list[dict], now: datetime | None = None) -> dict | None:
    """Last successful YouTube Short in this WITA slot, if any."""
    slot = post_slot(now or now_wita())
    found: list[dict] = []
    for rec in records:
        if rec.get('backfill') or not successful_youtube_post(rec):
            continue
        ts = parse_posted_time(rec.get("timestamp"))
        if ts is None:
            continue
        if post_slot(ts) == slot:
            found.append(rec)
    return found[-1] if found else None


def successful_tiktok_post(record: dict) -> bool:
    ttk = record.get("tiktok") if isinstance(record.get("tiktok"), dict) else {}
    if not ttk or ttk.get("skipped") and not ttk.get("ok"):
        return False
    return bool(ttk.get("ok") and (ttk.get("publish_id") or ttk.get("url")))


def current_slot_tiktok(records: list[dict], now: datetime | None = None) -> dict | None:
    """Last successful TikTok in this WITA slot, if any."""
    slot = post_slot(now or now_wita())
    found: list[dict] = []
    for rec in records:
        if rec.get('backfill') or not successful_tiktok_post(rec):
            continue
        ts = parse_posted_time(rec.get("timestamp"))
        if ts is None:
            continue
        if post_slot(ts) == slot:
            found.append(rec)
    return found[-1] if found else None


def successful_instagram_post(record: dict) -> bool:
    ig = record.get("instagram") if isinstance(record.get("instagram"), dict) else {}
    if not ig or (ig.get("skipped") and not ig.get("ok")):
        return False
    return bool(ig.get("ok") and (ig.get("media_id") or ig.get("url") or ig.get("id")))


def current_slot_instagram(records: list[dict], now: datetime | None = None) -> dict | None:
    """Last successful Instagram Reel in this WITA slot, if any."""
    slot = post_slot(now or now_wita())
    found: list[dict] = []
    for rec in records:
        if rec.get('backfill') or not successful_instagram_post(rec):
            continue
        ts = parse_posted_time(rec.get("timestamp"))
        if ts is None:
            continue
        if post_slot(ts) == slot:
            found.append(rec)
    return found[-1] if found else None


_SECRETS_TO_SCRUB: list[str] = []


def register_secret(value: str | None) -> None:
    if value and value not in _SECRETS_TO_SCRUB:
        _SECRETS_TO_SCRUB.append(value)


def scrub(text: str) -> str:
    text = str(text)
    for secret in _SECRETS_TO_SCRUB:
        if secret:
            text = text.replace(secret, "***")
    text = re.sub(r"(access_token=)[^&\s]+", r"\1***", text, flags=re.I)
    text = re.sub(r"(OAuth\s+)\S+", r"\1***", text, flags=re.I)
    text = re.sub(r"([?&]key=)[^&\s]+", r"\1***", text, flags=re.I)
    return text


def log(level: str, msg: str) -> None:
    line = f"{ts()} [{level}] {scrub(msg)}"
    try:
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass
    print(line, flush=True)


def load_config_file() -> dict:
    path = BASE / "config.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log("WARN", f"config.json unreadable: {exc}")
        return {}
    return data if isinstance(data, dict) else {}


def _first(*values: str) -> str:
    for v in values:
        if v and str(v).strip():
            return str(v).strip()
    return ""


def load_settings() -> dict:
    """Prefer env (FB_PAGE_TOKEN, PAGE_ID, PIXABAY_API_KEY) when set, else config.json / secrets.

    On the local box, secrets/page_token still wins over a stale FB_PAGE_TOKEN in the
    shell, unless GITHUB_ACTIONS=true (where only env secrets exist).
    """
    global PAGE_ID
    cfg = load_config_file()
    env_page = (os.environ.get("PAGE_ID") or os.environ.get("FB_PAGE_ID") or "").strip()
    env_token = (os.environ.get("FB_PAGE_TOKEN") or "").strip()
    env_pix = (os.environ.get("PIXABAY_API_KEY") or "").strip()
    cfg_page = str(cfg.get("page_id") or "").strip()
    cfg_token = str(cfg.get("page_token") or "").strip()
    cfg_pix = str(cfg.get("pixabay_api_key") or cfg.get("pixabay_key") or "").strip()
    file_token = TOKEN_PATH.read_text(encoding="utf-8").strip() if TOKEN_PATH.is_file() else ""
    in_actions = (os.environ.get("GITHUB_ACTIONS") or "").lower() == "true"

    page_id = _first(env_page, cfg_page, DEFAULT_PAGE_ID)
    pix_key = _first(env_pix, cfg_pix)
    if in_actions:
        token = _first(env_token, cfg_token, file_token)
    else:
        # Local/box: permanent page token file outranks a leftover user token in env.
        token = _first(file_token, cfg_token, env_token)

    PAGE_ID = page_id
    register_secret(token)
    register_secret(pix_key)
    return {"page_id": page_id, "page_token": token, "pixabay_api_key": pix_key}


def load_token() -> str:
    settings = load_settings()
    token = settings["page_token"]
    if not token:
        raise PostError(
            "Page token missing. Isi page_token di config.json, atau simpan di secrets/page_token, "
            "atau set FB_PAGE_TOKEN."
        )
    return token


def load_pixabay_key() -> str:
    settings = load_settings()
    key = settings["pixabay_api_key"]
    if not key:
        raise PostError(
            "PIXABAY_API_KEY is not set. Isi pixabay_api_key di config.json, "
            "atau jalankan via bash -lc agar env-nya terisi."
        )
    return key


def load_posted() -> list[dict]:
    if not POSTED_PATH.is_file():
        return []
    try:
        data = json.loads(POSTED_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log("WARN", f"Could not read posted.json, starting fresh: {exc}")
        return []
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and isinstance(data.get("posted"), list):
        return data["posted"]
    return []


def posted_ids(records: list[dict]) -> set[int]:
    ids: set[int] = set()
    for rec in records:
        for key in ("id",):
            try:
                ids.add(int(rec[key]))
            except (KeyError, TypeError, ValueError):
                pass
        extra = rec.get("clip_ids") or rec.get("ids") or []
        if isinstance(extra, list):
            for cid in extra:
                try:
                    ids.add(int(cid))
                except (TypeError, ValueError):
                    pass
    return ids


def save_posted(records: list[dict]) -> None:
    tmp = POSTED_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(POSTED_PATH)


def curl(args: list[str], timeout: int = 180, raw: bool = False) -> str:
    cmd = ["curl", "-sS", "-L", "-A", CURL_UA, "--fail-with-body", *args]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise PostError(f"curl timed out after {timeout}s") from exc
    out = proc.stdout or ""
    err = proc.stderr or ""
    if proc.returncode != 0:
        snippet = scrub((out or err or "").strip().replace("\n", " "))[:400]
        raise PostError(f"curl failed (exit {proc.returncode}): {snippet}")
    return out if raw else out


def curl_json(args: list[str], timeout: int = 180) -> dict:
    out = curl(args, timeout=timeout)
    if not out.strip():
        return {}
    try:
        data = json.loads(out)
    except json.JSONDecodeError as exc:
        raise PostError(f"Non-JSON response: {scrub(out)[:300]}") from exc
    if not isinstance(data, dict):
        raise PostError(f"Unexpected JSON type: {type(data).__name__}")
    return data


def graph_error(data: dict) -> str | None:
    err = data.get("error")
    if not isinstance(err, dict):
        return None
    parts = [str(err.get("message") or "Graph API error")]
    if err.get("code") is not None:
        parts.append(f"code={err['code']}")
    if err.get("error_subcode") is not None:
        parts.append(f"subcode={err['error_subcode']}")
    return ", ".join(parts)


_PIXABAY_CACHE: dict[str, list[dict]] = {}


def pixabay_search(api_key: str, query: str) -> list[dict]:
    cached = _PIXABAY_CACHE.get(query)
    if cached is not None:
        return cached
    url = "https://pixabay.com/api/videos/?" + urllib.parse.urlencode(
        {
            "key": api_key,
            "q": query,
            "per_page": 50,
            "safesearch": "true",
        }
    )
    data = curl_json([url], timeout=60)
    if data.get("error"):
        raise PostError(f"Pixabay error: {data.get('error')}")
    hits = data.get("hits") or []
    if not isinstance(hits, list):
        raise PostError("Pixabay returned an unexpected hits payload")
    _PIXABAY_CACHE[query] = hits
    return hits


def duration_of(hit: dict) -> float:
    try:
        return float(hit.get("duration") or 0)
    except (TypeError, ValueError):
        return 0.0


def pick_video_url(hit: dict) -> str:
    videos = hit.get("videos") or {}
    for quality in ("large", "medium"):
        info = videos.get(quality) or {}
        url = info.get("url")
        size = int(info.get("size") or 0)
        if url and (quality == "medium" or size == 0 or size <= 80 * 1024 * 1024):
            return str(url)
        if url and quality == "large" and size > 80 * 1024 * 1024:
            log("INFO", f"Pixabay large file is {size} bytes, preferring medium")
            continue
    raise PostError(f"No large/medium download URL for Pixabay id={hit.get('id')}")


_TAG_STOP = {
    "the", "of", "and", "a", "an", "in", "on", "to", "for", "from", "with",
    "video", "footage", "clip", "view",
}
# Tags that mean the clip is almost certainly off-topic even if a keyword appears.
_TAG_DENY = {
    "carnival", "carousel", "amusement", "funfair", "theme park", "roller coaster",
    "playground", "daffodil", "daffodils", "easter bunny", "easter bell", "easter bells",
    "keyboard", "typing", "subway", "metro",
    "skyscraper", "skyline", "cityscape", "cyberpunk", "metropolis", "downtown",
    "fantasy", "monster", "alien",
}

# Alone these are too common (e.g. "easter" flowers, generic "island").
_TAG_WEAK = {
    "island", "easter", "stone", "ancient", "statue", "sea", "ocean", "sky",
    "nature", "travel", "old", "mystery", "landscape", "aerial", "beach",
    "holiday", "water", "blue", "close", "up",
    "underwater", "marine", "aquatic", "animal", "creature", "wildlife",
}


def clip_tag_text(hit: dict) -> str:
    return " " + str(hit.get("tags") or "").lower().replace(",", " ") + " "


def clip_relevance(hit: dict, keywords: list[str]) -> float:
    """How well Pixabay tags match the requested keywords.

    Phrase matches and distinctive tokens count as a strong signal.
    Weak common words (island, statue, easter, stone...) cannot pass on their
    own — otherwise "easter island" would pick daffodils or a lighthouse.
    """
    tags = clip_tag_text(hit)
    raw = (hit.get("tags") or "").lower()
    if not tags.strip() or not keywords:
        return 0.0
    if any(f" {deny} " in tags or deny in raw for deny in _TAG_DENY):
        return 0.0
    strong = 0.0
    weak = 0.0
    for kw in keywords:
        kwl = str(kw).lower().strip()
        if not kwl:
            continue
        if f" {kwl} " in tags or kwl in raw:
            strong += 5.0
        for tok in kwl.split():
            if tok in _TAG_STOP or len(tok) < 3:
                continue
            if f" {tok} " in tags:
                if tok in _TAG_WEAK:
                    weak += 0.4
                else:
                    strong += 2.0
    if strong < 2.0:
        return 0.0
    return strong + min(weak, 1.5)


def filter_hits(
    hits: list[dict],
    used: set[int],
    lo: int,
    hi: int,
    keywords: list[str] | None = None,
    min_score: float = 0.0,
) -> list[dict]:
    out: list[tuple[float, dict]] = []
    for hit in hits:
        try:
            hid = int(hit["id"])
        except (KeyError, TypeError, ValueError):
            continue
        if hid in used:
            continue
        dur = duration_of(hit)
        if dur < lo or dur > hi:
            continue
        videos = hit.get("videos") or {}
        if not (videos.get("large") or videos.get("medium")):
            continue
        score = clip_relevance(hit, keywords or []) if keywords else 1.0
        if score < min_score:
            continue
        out.append((score, hit))
    out.sort(key=lambda x: -x[0])
    return [h for _, h in out]


def collect_candidates(api_key: str, used: set[int], forced_theme: str | None = None) -> tuple[str, str, list[dict]]:
    theme_names = list(THEMES.keys())
    random.shuffle(theme_names)
    if forced_theme and forced_theme in THEMES:
        theme_names = [forced_theme] + [t for t in theme_names if t != forced_theme]
    first_theme = theme_names[0]
    first_query = random.choice(THEMES[first_theme])
    # Search the chosen theme first (random keyword), then remaining keywords/themes.
    search_plan: list[tuple[str, str]] = [(first_theme, first_query)]
    for kw in THEMES[first_theme]:
        if kw != first_query:
            search_plan.append((first_theme, kw))
    for theme in theme_names[1:]:
        kws = list(THEMES[theme])
        random.shuffle(kws)
        for kw in kws:
            search_plan.append((theme, kw))

    preferred: dict[tuple[str, str], list[dict]] = {}
    loose: dict[tuple[str, str], list[dict]] = {}
    seen_queries = set()
    for theme, query in search_plan:
        key = (theme, query)
        if key in seen_queries:
            continue
        seen_queries.add(key)
        try:
            hits = pixabay_search(api_key, query)
        except PostError as exc:
            log("WARN", f"Pixabay search failed for theme={theme} query={query}: {exc}")
            continue
        pref = filter_hits(hits, used, MIN_PREF_SEC, MAX_PREF_SEC)
        log("INFO", f"Pixabay theme={theme} query={query} hits={len(hits)} preferred={len(pref)}")
        if pref:
            preferred[key] = pref
            # Return as soon as the first planned search (or later) has preferred clips.
            if key == (first_theme, first_query) or preferred:
                # Keep a second clip from this result for the retry.
                return theme, query, pref
        loose[key] = filter_hits(hits, used, 3, 180)

    if preferred:
        (theme, query), hits = next(iter(preferred.items()))
        return theme, query, hits

    for (theme, query), hits in loose.items():
        if hits:
            log("WARN", f"No 8-60s unused clips; falling back to other durations theme={theme} query={query}")
            return theme, query, hits

    raise PostError("No unused Pixabay clips found across all themes")




def _fact_query_lists(fact: dict) -> tuple[list[str], list[list[str]]]:
    queries = [str(q).strip() for q in (fact.get("queries") or []) if str(q).strip()]
    segments: list[list[str]] = []
    for seg in fact.get("segments") or []:
        if isinstance(seg, str) and seg.strip():
            segments.append([seg.strip()])
        elif isinstance(seg, dict):
            raw = seg.get("q") or seg.get("queries") or []
            if isinstance(raw, str):
                raw = [raw]
            kws = [str(q).strip() for q in raw if str(q).strip()]
            if kws:
                segments.append(kws)
        elif isinstance(seg, (list, tuple)):
            kws = [str(q).strip() for q in seg if str(q).strip()]
            if kws:
                segments.append(kws)
    return queries, segments


def _first_unused_clip(api_key: str, keywords: list[str], used: set[int], loose: bool = False) -> tuple[dict | None, str]:
    """Search keywords in order (specific -> general); return first unused preferred clip."""
    lo, hi = (3, 180) if loose else (MIN_PREF_SEC, MAX_PREF_SEC)
    for query in keywords:
        try:
            hits = pixabay_search(api_key, query)
        except PostError as exc:
            log("WARN", f"Pixabay search failed for query={query}: {exc}")
            continue
        pref = filter_hits(hits, used, lo, hi, keywords=keywords, min_score=2.0)
        log("INFO", f"Pixabay query={query!r} hits={len(hits)} usable={len(pref)} loose={loose}")
        if pref:
            return pref[0], query
    return None, ""


# Narration uses Indonesian; stock tags usually use English.
_VISUAL_SUBJECTS = {
    "cat": ("kucing", "cat", "cats", "kitten", "kittens"),
    "dog": ("anjing", "dog", "dogs", "puppy", "puppies"),
    "rabbit": ("kelinci", "rabbit", "rabbits", "bunny"),
    "tiger": ("harimau", "tiger", "tigers"),
    "elephant": ("gajah", "elephant", "elephants"),
    "dolphin": ("lumba lumba", "dolphin", "dolphins"),
    "shark": ("hiu", "shark", "sharks"),
    "octopus": ("gurita", "octopus", "octopuses"),
    "turtle": ("kura kura", "penyu", "turtle", "turtles", "tortoise"),
    "owl": ("burung hantu", "owl", "owls"),
    "eagle": ("elang", "eagle", "eagles"),
    "butterfly": ("kupu kupu", "butterfly", "butterflies"),
    "bee": ("lebah", "bee", "bees", "honeybee"),
    "whale": ("paus", "whale", "whales"),
    "moai": ("moai",),
    "volcano": ("gunung api", "gunung berapi", "volcano", "volcanoes"),
    "moon": ("bulan purnama", "permukaan bulan", "moon", "lunar"),
    "pyramid": ("piramida", "pyramid", "pyramids"),
}


def visual_subjects(text: str) -> list[str]:
    words = " ".join(re.findall(r"\w+", text.lower()))
    words = re.sub(r"\bhot dogs?\b", "", words)
    words = re.sub(r"\bwhale sharks?\b|\bhiu paus\b", "shark", words)
    matches = []
    for subject, aliases in _VISUAL_SUBJECTS.items():
        positions = [m.start() for term in aliases
                     for m in re.finditer(rf"(?<!\w){re.escape(term)}(?!\w)", words)]
        if positions:
            matches.append((min(positions), subject))
    return [subject for _, subject in sorted(matches)]


def fact_visual_subjects(fact: dict) -> list[str]:
    queries, _ = _fact_query_lists(fact)
    evidence = [*queries[:1], str(fact.get("hook") or ""), *queries[1:2]]
    return list(dict.fromkeys(subject for text in evidence for subject in visual_subjects(text)))


def rosa_clip_index(picks: list[dict], shot: dict, timeline: list[dict],
                    primary: str | None, cursor: int) -> int:
    """Match the phrase being spoken, then prefer the main subject over background shots."""
    start = float(shot.get("start") or 0)
    end = start + float(shot.get("duration") or 0)
    phrases = sorted(
        (event for event in timeline
         if float(event.get("end") or 0) > start and float(event.get("start") or 0) < end),
        key=lambda event: min(end, float(event["end"])) - max(start, float(event["start"])),
        reverse=True,
    )
    requested = list(dict.fromkeys(
        subject for phrase in phrases for subject in visual_subjects(str(phrase.get("text") or ""))
    ))
    if cursor == 0 and primary:
        requested.insert(0, primary)
    elif primary and primary not in requested:
        requested.append(primary)
    for subject in requested:
        candidates = [i for i, hit in enumerate(picks)
                      if subject in visual_subjects(str(hit.get("tags") or ""))]
        if candidates:
            return candidates[cursor % len(candidates)]
    return cursor % len(picks)


def collect_clips_for_fact(
    api_key: str,
    fact: dict,
    theme: str,
    used: set[int],
    want: int = 8,
    allow_generic: bool = False,
) -> tuple[list[dict], str, bool]:
    """4-8 clips matching this fact. Specific keywords first; theme-generic only if allowed."""
    queries, segments = _fact_query_lists(fact)
    seen: set[int] = set()
    found: list[dict] = []
    used_queries: list[str] = []

    def add_clip(hit: dict, query: str) -> None:
        hid = int(hit["id"])
        if hid in seen or hid in used:
            return
        seen.add(hid)
        found.append(hit)
        used_queries.append(query)

    subjects = fact_visual_subjects(fact)
    primary = subjects[0] if subjects else None
    if primary:
        try:
            stock = pixabay_search(api_key, primary)
        except PostError:
            stock = []
        matching = filter_hits(stock, used, 3, 180, keywords=[primary], min_score=2.0)
        for hit in matching:
            if primary in visual_subjects(str(hit.get("tags") or "")):
                add_clip(hit, primary)
                break
        queries = list(dict.fromkeys([*queries, *subjects]))

    # 1) One clip per narration segment, searching that segment's keywords then the fact list.
    for seg_kws in segments:
        if len(found) >= want:
            break
        hit, q = _first_unused_clip(api_key, seg_kws + [k for k in queries if k not in seg_kws], used | seen)
        if hit:
            add_clip(hit, q)

    # 2) Fill remaining slots from the fact's own queries, specific first.
    if len(found) < want:
        for query in queries:
            if len(found) >= want:
                break
            try:
                hits = pixabay_search(api_key, query)
            except PostError:
                continue
            for hit in filter_hits(hits, used | seen, MIN_PREF_SEC, MAX_PREF_SEC, keywords=queries, min_score=2.0):
                add_clip(hit, query)
                if len(found) >= want:
                    break

    # 3) Loosen duration on the same specific keywords before giving up.
    min_needed = episode.MIN_CLIPS
    if len(found) < min_needed:
        for query in queries:
            hit, q = _first_unused_clip(api_key, [query], used | seen, loose=True)
            if hit:
                add_clip(hit, q or query)
            if len(found) >= min_needed:
                break

    core = queries[:2]
    missing_subject = primary and not any(
        primary in visual_subjects(str(hit.get("tags") or "")) for hit in found
    )
    if core and not primary and not allow_generic:
        found = [hit for hit in found if clip_relevance(hit, core) >= 2.0]
    if missing_subject or len(found) < min_needed:
        for term in ([primary] if primary else core):
            try:
                illustrations = pixabay_search(api_key, f"{term} animation")
            except PostError:
                continue
            for hit in filter_hits(illustrations, used | seen, 3, 180, keywords=[term], min_score=2.0):
                if primary and primary not in visual_subjects(str(hit.get("tags") or "")):
                    continue
                if missing_subject and len(found) >= want:
                    found.pop()
                add_clip(hit, term)
                if missing_subject:
                    found.insert(0, found.pop())
                    missing_subject = False
                if len(found) >= min_needed:
                    break
            if len(found) >= min_needed and not missing_subject:
                break
    if missing_subject:
        return [], ",".join(used_queries), False
    if core and found and not allow_generic and not primary:
        specific = [h for h in found if clip_relevance(h, core) >= 2.0]
        if len(specific) < min_needed:
            log("INFO", f"Fact {fact.get('id')} has only {len(specific)} core-matching clip(s); skipping")
            return specific, ",".join(used_queries), False
        found = specific

    generic = False
    if len(found) < min_needed and allow_generic:
        generic = True
        log("WARN", f"Fact {fact.get('id')} has no matching clips; falling back to theme={theme} keywords")
        for query in THEMES.get(theme) or []:
            if len(found) >= want:
                break
            try:
                hits = pixabay_search(api_key, query)
            except PostError:
                continue
            for hit in filter_hits(hits, used | seen, MIN_PREF_SEC, MAX_PREF_SEC, keywords=[query], min_score=0.0):
                add_clip(hit, query)
                if len(found) >= want:
                    break

    label = ",".join(used_queries) if used_queries else (queries[0] if queries else theme)
    return found[:want], label, generic


def iter_fact_candidates(
    facts: dict,
    theme: str,
    used_facts: set[str],
    forced_fact: str | None = None,
    theme_locked: bool = False,
):
    """Yield fresh facts in the preferred theme, followed by other themes."""
    def find_forced():
        for t, items in facts.items():
            for fact in items:
                if fact.get("id") == forced_fact:
                    return t, fact
        return None, None

    if forced_fact:
        t, fact = find_forced()
        if not fact:
            raise PostError(f"Unknown fact id: {forced_fact}")
        if episode.fact_is_excluded(fact):
            raise PostError(f"Fact {forced_fact} is excluded and will not be used")
        if theme_locked and t != theme:
            raise PostError(f"Fact {forced_fact} belongs to theme={t}, not {theme}")
        yield t, fact
        return

    def unused(items):
        return [
            f for f in items
            if f.get("id") not in used_facts
            and not f.get("covered_in_long")
            and not episode.fact_is_excluded(f)
        ]

    pool = unused(facts.get(theme) or [])
    random.shuffle(pool)
    for fact in pool:
        yield theme, fact
    if not theme_locked:
        others = []
        for t, items in facts.items():
            if t == theme:
                continue
            for fact in unused(items):
                others.append((t, fact))
        random.shuffle(others)
        for t, fact in others:
            yield t, fact


def collect_clips_for_theme(api_key: str, theme: str, used: set[int], want: int = 8) -> tuple[list[dict], str]:
    """Gather 4-8 unused same-theme clips, preferring 8-60s."""
    seen: set[int] = set()
    found: list[dict] = []
    last_query = THEMES[theme][0]
    kws = list(THEMES[theme])
    random.shuffle(kws)
    for query in kws:
        last_query = query
        try:
            hits = pixabay_search(api_key, query)
        except PostError as exc:
            log("WARN", f"Pixabay search failed for theme={theme} query={query}: {exc}")
            continue
        pref = filter_hits(hits, used | seen, MIN_PREF_SEC, MAX_PREF_SEC)
        log("INFO", f"Pixabay theme={theme} query={query} hits={len(hits)} preferred={len(pref)}")
        for hit in pref:
            hid = int(hit["id"])
            if hid in seen:
                continue
            seen.add(hid)
            found.append(hit)
            if len(found) >= want:
                return found, query
    if len(found) < 2:
        # loosen duration across the same keywords
        for query in kws:
            last_query = query
            try:
                hits = pixabay_search(api_key, query)
            except PostError:
                continue
            loose = filter_hits(hits, used | seen, 3, 180)
            for hit in loose:
                hid = int(hit["id"])
                if hid in seen:
                    continue
                seen.add(hid)
                found.append(hit)
                if len(found) >= episode.MIN_CLIPS:
                    log("WARN", f"Loosened duration to fill clips theme={theme}")
                    return found[:want], query
    if len(found) < episode.MIN_CLIPS:
        raise PostError(f"Need at least {episode.MIN_CLIPS} unused clips for theme={theme}, found {len(found)}")
    return found[:want], last_query


def clip_striking_score(hit: dict) -> float:
    """Prefer a sharp, popular clip as the opening visual (no dead air on a weak shot)."""
    videos = hit.get("videos") or {}
    best = videos.get("large") or videos.get("medium") or videos.get("small") or videos.get("tiny") or {}
    try:
        pixels = int(best.get("width") or 0) * int(best.get("height") or 0)
    except (TypeError, ValueError):
        pixels = 0
    try:
        views = float(hit.get("views") or 0)
    except (TypeError, ValueError):
        views = 0.0
    try:
        likes = float(hit.get("likes") or 0)
    except (TypeError, ValueError):
        likes = 0.0
    dur = duration_of(hit)
    dur_bonus = 1200.0 if 8 <= dur <= 40 else (400.0 if dur >= 5 else 0.0)
    return pixels + likes * 80.0 + min(views, 2_000_000) * 0.02 + dur_bonus


def sort_hits_striking_first(hits: list[dict]) -> list[dict]:
    return sorted(hits, key=clip_striking_score, reverse=True)


def _cta_windows(srt: Path) -> tuple[float | None, float | None]:
    timeline = episode.load_timeline(srt)
    evs = [e for e in timeline if e.get("kind") == "cta"]
    if not evs:
        return None, None
    return float(evs[0]["start"]), float(evs[-1]["end"])


def _short_overlays(hook: dict, platform: str, srt: Path) -> dict:
    cta_start, cta_end = _cta_windows(srt)
    return {
        "hook_text": str(hook.get("screen") or hook.get("spoken") or "").strip(),
        "hook_end": episode.HOOK_ONSCREEN,
        "hook_font": episode.hook_font_family(episode.find_hook_font()),
        "sticker": hook_gen.sticker_label(platform),
        "platform": platform,
        "cta_start": cta_start if hook_gen.sticker_label(platform) else None,
        "cta_end": cta_end if hook_gen.sticker_label(platform) else None,
    }


def assemble_episode(
    theme: str,
    hits: list[dict],
    fact: dict,
    workdir: Path,
    dest: Path,
) -> dict:
    """Download 4-8 clips, narrate, caption, mix music; write dest. Does not post."""
    script = str(fact.get("script") or "").strip()
    if not script:
        raise PostError("Fact script is empty")
    hook_info = hook_gen.generate_hook(fact)
    hook = str(hook_info.get("spoken") or fact.get("hook") or "").strip()
    comment_prompt = str(hook_info.get("comment_prompt") or "")
    cta_yt = hook_gen.spoken_cta("youtube", hook_info)
    cta_social = hook_gen.spoken_cta("social", hook_info)
    log(
        "INFO",
        f"Hook style={hook_info.get('style')} source={hook_info.get('source')} "
        f"fact={fact.get('id')}",
    )
    vo = workdir / "voice_social.mp3"
    srt = workdir / "voice_social.srt"
    vo_yt = workdir / "voice_yt.mp3"
    srt_yt = workdir / "voice_yt.srt"
    voice_cache = {"dir": str(workdir / "vo_cache")}
    try:
        # YouTube: hook + fact + logo only (no subscribe CTA, no follow-outro).
        # Social keeps the follow CTA and signature outro. Hook/fact audio is cached.
        # Reset once so both mixes keep the same locked Charon voice/model.
        episode.reset_narration_engine()
        voice = episode.synthesize_voice(
            script, vo_yt, srt_yt,
            hook=hook, cta=cta_yt, include_outro=False, cache=voice_cache,
            reset_engine=False,
        )
        episode.synthesize_voice(
            script, vo, srt,
            hook=hook, cta=cta_social, include_outro=True, cache=voice_cache,
            reset_engine=False,
        )
    except Exception as exc:
        raise PostError(f"Narasi TTS gagal: {exc}") from exc
    vo_dur = episode.ffprobe_duration(vo_yt)
    vo_dur_social = episode.ffprobe_duration(vo)
    log(
        "INFO",
        f"TTS voice={voice} rate={episode.TTS_RATE} pitch={episode.TTS_PITCH} "
        f"duration_yt={vo_dur:.1f}s duration_social={vo_dur_social:.1f}s fact={fact.get('id')}",
    )
    if vo_dur < 8 or vo_dur_social < 8:
        raise PostError(f"Voice-over too short (yt={vo_dur:.1f}s social={vo_dur_social:.1f}s)")
    # pick 4-8 matching clips; the most striking shot opens the video.
    n = len(hits)
    if n < episode.MIN_CLIPS:
        raise PostError(f"Need at least {episode.MIN_CLIPS} matching clips, got {n}")
    subjects = fact_visual_subjects(fact)
    primary_subject = subjects[0] if subjects else None
    ranked = sort_hits_striking_first(hits)
    if primary_subject:
        ranked.sort(key=lambda hit: primary_subject not in visual_subjects(str(hit.get("tags") or "")))
        if primary_subject not in visual_subjects(str(ranked[0].get("tags") or "")):
            raise PostError(f"No footage with the main subject: {primary_subject}")
    picks = ranked[:episode.MAX_CLIPS]
    paths: list[Path] = []
    durs: list[float] = []
    for hit in picks:
        pix_id = int(hit["id"])
        raw = workdir / f"src_{pix_id}.mp4"
        download(pick_video_url(hit), raw)
        # prefer reported duration, else probe
        d = duration_of(hit) or episode.ffprobe_duration(raw)
        paths.append(raw)
        durs.append(float(d))
    def _stitch_from_voice(srt_path: Path, vo_path: Path, label: str) -> tuple[Path, list]:
        vo_len = episode.ffprobe_duration(vo_path)
        timeline = episode.load_timeline(srt_path)
        shots = episode.plan_visual_shots(timeline) if timeline else []
        segs: list[Path] = []
        used: list = []
        if not shots:
            pieces = episode.allocate_pieces(vo_len, durs)
            kept = [
                (hit, raw, take)
                for hit, raw, take in zip(picks, paths, pieces)
                if take >= (episode.MIN_PIECE - 0.2)
            ]
            if len(kept) < episode.MIN_CLIPS:
                raise PostError("Not enough usable clip duration to stitch")
            for i, (hit, raw, take) in enumerate(kept):
                seg = workdir / f"seg_{label}_{i}.mp4"
                episode.vertical_segment(raw, seg, take, zoom=(i == 0))
                segs.append(seg)
                used.append(hit)
        else:
            if len(paths) < episode.MIN_CLIPS:
                raise PostError("Not enough usable clip duration to stitch")
            clip_i = 0
            for i, shot in enumerate(shots):
                seg = workdir / f"seg_{label}_{i}.mp4"
                kind = shot.get("kind")
                take = float(shot.get("duration") or episode.MIN_PIECE)
                if kind == "black":
                    episode.make_black_segment(seg, take)
                    segs.append(seg)
                else:
                    clip_index = rosa_clip_index(picks, shot, timeline, primary_subject, clip_i)
                    raw = paths[clip_index]
                    hit = picks[clip_index]
                    episode.vertical_segment(
                        raw, seg, take, logo=(kind == "logo"),
                        zoom=(i == 0 and kind == "clip"),
                    )
                    used.append(hit)
                    segs.append(seg)
                    clip_i += 1
            if not used:
                raise PostError("Not enough usable clip duration to stitch")
        stitched_path = workdir / f"stitched_{label}.mp4"
        episode.concat_segments(segs, stitched_path)
        return stitched_path, used

    stitched, used_hits = _stitch_from_voice(srt, vo, "social")
    stitched_yt, _used_yt = _stitch_from_voice(srt_yt, vo_yt, "yt")
    music = pick_music(theme)
    if not music or not music.is_file():
        raise PostError("Musik latar gagal dipilih; video tanpa musik tidak akan dirender.")
    log("INFO", f"Background music={music.name} theme={theme} (ducked under VO, {episode.MUSIC_DUCK_DB} dB)")
    font = episode.find_font()
    dest_yt = dest.with_name(dest.stem + "_yt.mp4")
    try:
        try:
            episode.mux_voice_music_captions(
                stitched, vo, music, srt, dest, font,
                overlays=_short_overlays(hook_info, "social", srt),
            )
            episode.mux_voice_music_captions(
                stitched_yt, vo_yt, music, srt_yt, dest_yt, font,
                overlays=_short_overlays(hook_info, "youtube", srt_yt),
            )
        except Exception as exc:
            raise PostError(f"Audio mix/narasi gagal (video tanpa suara bicara tidak akan diunggah): {exc}") from exc
        try:
            episode.assert_narration_audible(dest, label="final video", min_dur=12.0)
            corr = episode.assert_mix_contains_voice(dest, vo)
            music_stats = episode.assert_mix_contains_music(dest, vo, music)
            log(
                "INFO",
                f"Narration verified in final video correlation={corr:.3f} "
                f"music_low={music_stats['mix_low']:.1f}dB delta={music_stats['delta']:.1f}dB",
            )
        except Exception as exc:
            raise PostError(f"Narasi tidak terdengar di video akhir; unggahan dibatalkan: {exc}") from exc

    except Exception as exc:
        raise PostError(f"ffmpeg assemble failed: {exc}") from exc
    if not dest.is_file() or dest.stat().st_size < 1000:
        raise PostError("Assembled video missing")
    if not dest_yt.is_file() or dest_yt.stat().st_size < 1000:
        raise PostError("YouTube Short mix missing")
    ok, report = audio_stream_ok(dest)
    if not ok:
        raise PostError(f"Assembled video has no audible audio: {report}")
    log("INFO", f"Episode ready size={dest.stat().st_size} {report}")
    return {
        "voice": voice,
        "fact_id": fact.get("id"),
        "hook": hook,
        "hook_screen": hook_info.get("screen"),
        "hook_style": hook_info.get("style"),
        "hook_source": hook_info.get("source"),
        "comment_prompt": comment_prompt,
        "script": script,
        "music": music.name if music else None,
        "clip_ids": [int(h["id"]) for h in used_hits],
        "n_clips": len(used_hits),
        "vo_duration": round(vo_dur, 2),
        "audio": report,
        "video_social": str(dest),
        "video_yt": str(dest_yt),
        "caption": hook_gen.caption_block(
            hook, HASHTAGS.get(theme) or "#RahasiaDunia",
            platform="social", comment_prompt=comment_prompt,
        ),
        "caption_yt": hook_gen.caption_block(
            hook, HASHTAGS.get(theme) or "#RahasiaDunia",
            platform="youtube", comment_prompt=comment_prompt,
        ),
    }


def download(url: str, dest: Path) -> None:
    log("INFO", f"Downloading clip to {dest.name}")
    # Write to dest directly; do not log the URL if it ever contains a token-like query.
    curl(["-o", str(dest), url], timeout=180, raw=True)
    if not dest.is_file() or dest.stat().st_size < 1000:
        raise PostError("Downloaded file is missing or too small")


def ffprobe(path: Path, args: list[str]) -> str:
    cmd = ["ffprobe", "-v", "error", *args, str(path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        raise PostError(f"ffprobe failed: {scrub(proc.stderr or proc.stdout or '')[:300]}")
    return (proc.stdout or "").strip()


def has_audio_stream(path: Path) -> bool:
    out = ffprobe(
        path,
        ["-select_streams", "a:0", "-show_entries", "stream=codec_type", "-of", "csv=p=0"],
    )
    return bool(out)


def media_duration(path: Path) -> float:
    out = ffprobe(
        path,
        ["-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1"],
    )
    try:
        return float(out)
    except ValueError as exc:
        raise PostError(f"Could not read duration: {out!r}") from exc


THEME_MUSIC_DIRS: dict[str, list[str]] = {
    "space": ["space"],
    "mystery": ["mystery"],
    "nature": ["nature"],
    "ocean": ["ocean"],
    "tubuh": ["nature", "cinematic"],
    "sains": ["space", "mystery"],
}
FALLBACK_MUSIC = MUSIC_DIR / "ocean" / "bavarian-seascape.mp3"


def _music_mean_volume(path: Path, ss: float | None = None, dur: float | None = None) -> float | None:
    """Return ffmpeg volumedetect mean_volume in dB, or None."""
    cmd = ["ffmpeg", "-hide_banner"]
    if ss is not None:
        cmd += ["-ss", f"{ss:.3f}"]
    if dur is not None:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += ["-i", str(path), "-af", "volumedetect", "-f", "null", "-"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    for line in (r.stderr or "").splitlines():
        if "mean_volume" in line:
            try:
                return float(line.split("mean_volume:")[-1].replace("dB", "").strip())
            except ValueError:
                return None
    return None


def _usable_music(path: Path) -> bool:
    """Reject missing, tiny, or too-quiet beds (they vanish after ducking)."""
    if not (path.is_file() and path.suffix.lower() in MUSIC_EXTS and path.stat().st_size > 10_000):
        return False
    overall = _music_mean_volume(path)
    if overall is None or overall < -28.0:
        return False
    # Skip tracks that start in near-silence; those make the opening feel music-less.
    start = _music_mean_volume(path, ss=0.0, dur=2.0)
    if start is not None and start < -40.0:
        return False
    return True


def _music_in(*folders: Path) -> list[Path]:
    files: list[Path] = []
    for folder in folders:
        if folder.is_dir():
            files.extend(p for p in folder.iterdir() if _usable_music(p))
    return files


def pick_music(theme: str) -> Path:
    """Pick a theme bed like the gurita video. Tracks may vary; music is never optional."""
    names = THEME_MUSIC_DIRS.get(theme) or [theme]
    files = _music_in(*(MUSIC_DIR / name for name in names))
    if files:
        return random.choice(files)
    files = _music_in(*(MUSIC_DIR / name for name in ("ocean", "space", "nature", "mystery")))
    if files:
        log("WARN", f"No music in theme={theme}; using another theme folder")
        return random.choice(files)
    if _usable_music(FALLBACK_MUSIC):
        log("WARN", f"Using fallback music {FALLBACK_MUSIC.name}")
        return FALLBACK_MUSIC
    if MUSIC_DIR.is_dir():
        any_files = [p for p in MUSIC_DIR.rglob("*") if _usable_music(p)]
        if any_files:
            log("WARN", f"Using last-resort music {any_files[0].name}")
            return any_files[0]
    raise PostError("Tidak ada musik latar. Video tanpa musik tidak akan dirender.")


def _loudnorm_filter() -> str:
    return f"loudnorm=I={TARGET_LUFS}:TP=-1.5:LRA=11"


def convert_vertical(src: Path, dest: Path, theme: str | None = None) -> str | None:
    audio = has_audio_stream(src)
    dur = media_duration(src)
    out_dur = min(dur, MAX_OUT_SEC) if dur > 0 else MAX_OUT_SEC
    music = pick_music(theme) if theme else None
    if music:
        log("INFO", f"Background music={music.name} theme={theme}")
    log("INFO", f"Converting to 1080x1920 duration={out_dur:.1f}s clip_audio={audio} music={bool(music)}")
    fade = min(FADE_SEC, max(0.2, out_dur / 3))
    fade_out_st = max(0.0, out_dur - fade)
    video_filter = (
        "[0:v]split=2[orig][blur];"
        "[blur]scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,gblur=sigma=25[bg];"
        "[orig]scale=1080:1920:force_original_aspect_ratio=decrease[fg];"
        "[bg][fg]overlay=(W-w)/2:(H-h)/2,format=yuv420p[v]"
    )
    if music and audio:
        audio_filter = (
            f"[0:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
            f"volume=0.3,atrim=0:{out_dur:.3f},asetpts=PTS-STARTPTS[va];"
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
            f"atrim=0:{out_dur:.3f},asetpts=PTS-STARTPTS,volume=0.7[m];"
            f"[va][m]amix=inputs=2:duration=first:dropout_transition=0,"
            f"afade=t=in:st=0:d={fade:.3f},"
            f"afade=t=out:st={fade_out_st:.3f}:d={fade:.3f},"
            f"{_loudnorm_filter()}[a]"
        )
    elif music:
        audio_filter = (
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
            f"atrim=0:{out_dur:.3f},asetpts=PTS-STARTPTS,"
            f"afade=t=in:st=0:d={fade:.3f},"
            f"afade=t=out:st={fade_out_st:.3f}:d={fade:.3f},"
            f"{_loudnorm_filter()}[a]"
        )
    else:
        audio_filter = None

    def run_ffmpeg(use_loudnorm: bool) -> subprocess.CompletedProcess:
        a_filter = audio_filter
        if a_filter and not use_loudnorm:
            a_filter = a_filter.replace("," + _loudnorm_filter(), "")
        fc = video_filter if not a_filter else video_filter + ";" + a_filter
        cmd = ["ffmpeg", "-y", "-i", str(src)]
        if music:
            cmd += ["-stream_loop", "-1", "-i", str(music)]
        elif not audio:
            cmd += [
                "-f", "lavfi",
                "-t", f"{out_dur:.3f}",
                "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
            ]
        cmd += ["-t", f"{out_dur:.3f}", "-filter_complex", fc, "-map", "[v]"]
        if music or audio_filter:
            cmd += ["-map", "[a]"]
        elif audio:
            cmd += ["-map", "0:a"]
        else:
            cmd += ["-map", "1:a"]
        cmd += [
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "20",
            "-profile:v", "high",
            "-level", "4.1",
            "-pix_fmt", "yuv420p",
            "-r", "30",
            "-c:a", "aac",
            "-b:a", "128k",
            "-ar", "44100",
            "-ac", "2",
            "-shortest",
            "-movflags", "+faststart",
            str(dest),
        ]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=240)

    proc = run_ffmpeg(True)
    if proc.returncode != 0 and music:
        log("WARN", "ffmpeg with loudnorm failed, retrying without loudnorm")
        proc = run_ffmpeg(False)
    if proc.returncode != 0 or not dest.is_file() or dest.stat().st_size < 1000:
        err = scrub((proc.stderr or "")[-500:])
        raise PostError(f"ffmpeg failed: {err}")
    log("INFO", f"Converted file size={dest.stat().st_size} bytes")
    return music.name if music else None


def build_caption(
    theme: str,
    hook: str | None = None,
    comment_prompt: str | None = None,
    platform: str = "social",
) -> str:
    line = (hook or "").strip() or random.choice(CAPTIONS[theme])
    tags = HASHTAGS[theme]
    return hook_gen.caption_block(
        line, tags, platform=platform, comment_prompt=comment_prompt or "",
    )


def graph_post_form(path: str, token: str, fields: dict[str, str], timeout: int = 60) -> dict:
    url = f"{GRAPH}{path}"
    args = ["-X", "POST", url, "-F", f"access_token={token}"]
    for key, value in fields.items():
        args += ["-F", f"{key}={value}"]
    data = curl_json(args, timeout=timeout)
    err = graph_error(data)
    if err:
        raise PostError(err)
    return data


def graph_get(path: str, token: str, fields: str | None = None, timeout: int = 30) -> dict:
    params = {"access_token": token}
    if fields:
        params["fields"] = fields
    url = f"{GRAPH}{path}?" + urllib.parse.urlencode(params)
    try:
        data = curl_json([url], timeout=timeout)
    except PostError:
        return {}
    if graph_error(data):
        return {}
    return data


def rupload(upload_url: str, token: str, video_path: Path) -> dict:
    size = video_path.stat().st_size
    # Upload can take a while for larger clips.
    data = curl_json(
        [
            "-X", "POST",
            upload_url,
            "-H", f"Authorization: OAuth {token}",
            "-H", "offset: 0",
            "-H", f"file_size: {size}",
            "-H", "Content-Type: application/octet-stream",
            "--data-binary", f"@{video_path}",
        ],
        timeout=300,
    )
    err = graph_error(data)
    if err:
        raise PostError(f"rupload failed: {err}")
    # Success is usually {"success": true}. Some responses nest a status object instead.
    if data.get("success") is False:
        raise PostError(f"rupload rejected the file: {scrub(json.dumps(data))[:300]}")
    return data


def start_upload(token: str, edge: str) -> tuple[str, str]:
    data = graph_post_form(f"/{PAGE_ID}/{edge}", token, {"upload_phase": "start"})
    video_id = str(data.get("video_id") or "")
    upload_url = str(data.get("upload_url") or "")
    if not video_id or not upload_url:
        raise PostError(f"{edge} start did not return video_id/upload_url: {scrub(json.dumps(data))[:300]}")
    return video_id, upload_url


def wait_uploaded(token: str, video_id: str) -> None:
    """Best-effort wait until the uploading phase is complete; do not fail hard here."""
    deadline = time.time() + 90
    while time.time() < deadline:
        data = graph_get(f"/{video_id}", token, "status")
        status = data.get("status") if isinstance(data.get("status"), dict) else {}
        uploading = status.get("uploading_phase") if isinstance(status.get("uploading_phase"), dict) else {}
        phase = str(uploading.get("status") or "").lower()
        if phase in {"complete", "completed"}:
            return
        if phase in {"error", "failed"}:
            raise PostError(f"Upload processing error for {video_id}: {scrub(json.dumps(status))[:300]}")
        time.sleep(3)


def publish_reel(token: str, video_path: Path, caption: str) -> dict:
    log("INFO", "Starting Reel upload")
    video_id, upload_url = start_upload(token, "video_reels")
    log("INFO", f"Reel video_id={video_id}")
    rupload(upload_url, token, video_path)
    wait_uploaded(token, video_id)
    data = graph_post_form(
        f"/{PAGE_ID}/video_reels",
        token,
        {
            "upload_phase": "finish",
            "video_id": video_id,
            "video_state": "PUBLISHED",
            "description": caption,
        },
        timeout=90,
    )
    if data.get("success") is False:
        raise PostError(f"Reel finish failed: {scrub(json.dumps(data))[:300]}")
    post_id = str(data.get("post_id") or video_id)
    permalink = ""
    meta = graph_get(f"/{video_id}", token, "permalink_url,id")
    rel = str(meta.get("permalink_url") or "")
    if rel:
        permalink = rel if rel.startswith("http") else "https://www.facebook.com" + rel
    if not permalink:
        permalink = f"https://www.facebook.com/reel/{video_id}"
    log("INFO", f"Reel published id={video_id} post_id={post_id} url={permalink}")
    return {"video_id": video_id, "post_id": post_id, "url": permalink, "raw": data}


def publish_story(token: str, video_path: Path) -> dict:
    log("INFO", "Starting Story upload")
    video_id, upload_url = start_upload(token, "video_stories")
    log("INFO", f"Story video_id={video_id}")
    rupload(upload_url, token, video_path)
    wait_uploaded(token, video_id)
    data = graph_post_form(
        f"/{PAGE_ID}/video_stories",
        token,
        {
            "upload_phase": "finish",
            "video_id": video_id,
        },
        timeout=90,
    )
    if data.get("success") is False:
        raise PostError(f"Story finish failed: {scrub(json.dumps(data))[:300]}")
    post_id = str(data.get("post_id") or video_id)
    log("INFO", f"Story published video_id={video_id} post_id={post_id}")
    return {"ok": True, "video_id": video_id, "post_id": post_id, "raw": data}


def append_record(records: list[dict], record: dict) -> None:
    records.append(record)
    save_posted(records)
    log("INFO", f"Recorded Pixabay id={record.get('id')} in posted.json")


def pick_theme(forced: str | None = None) -> str:
    if forced and forced in THEMES:
        return forced
    return random.choice(list(THEMES))


def make_episode(
    theme: str,
    api_key: str,
    workdir: Path,
    records: list[dict],
    dest: Path,
    forced_fact: str | None = None,
    theme_locked: bool = False,
    allow_review_reuse: bool = False,
) -> dict:
    facts = episode.load_facts(BASE)
    used_facts = episode.used_fact_ids(records)
    if forced_fact and not allow_review_reuse:
        if forced_fact in used_facts or any(
            fact.get("id") == forced_fact and fact.get("covered_in_long")
            for items in facts.values() for fact in items
        ):
            raise PostError(f"Naskah {forced_fact} sudah dibahas. Pilih naskah baru untuk publikasi.")
    used_clips = posted_ids(records)
    chosen: tuple[str, dict, list[dict], str] | None = None
    # Prefer a fact that actually has matching Pixabay footage.
    has_fresh_candidate = False
    for cand_theme, fact in iter_fact_candidates(
        facts, theme, used_facts, forced_fact=forced_fact, theme_locked=theme_locked,
    ):
        has_fresh_candidate = True
        hits, query, generic = collect_clips_for_fact(
            api_key, fact, cand_theme, used_clips, want=episode.MAX_CLIPS, allow_generic=False,
        )
        if len(hits) >= episode.MIN_CLIPS and not generic:
            chosen = (cand_theme, fact, hits, query)
            log("INFO", f"Matched footage fact={fact.get('id')} theme={cand_theme} queries={query} clips={len(hits)}")
            break
        log("INFO", f"Skip fact={fact.get('id')}: only {len(hits)} relevant clip(s), need {episode.MIN_CLIPS}")
    if chosen is None:
        if not has_fresh_candidate:
            raise PostError("Stok naskah Short baru habis untuk pilihan ini. Tambahkan topik baru di facts.json.")
        raise PostError("Tidak ada stok visual yang sesuai dengan naskah Short baru.")
    theme, fact, hits, query = chosen
    log("INFO", f"Episode theme={theme} query={query} clips={len(hits)} fact={fact.get('id')}")
    meta = assemble_episode(theme, hits, fact, workdir, dest)
    meta["theme"] = theme
    meta["query"] = query
    meta["caption"] = build_caption(
        theme, meta.get("hook"),
        comment_prompt=str(meta.get("comment_prompt") or ""),
        platform="social",
    )
    meta["caption_yt"] = build_caption(
        theme, meta.get("hook"),
        comment_prompt=str(meta.get("comment_prompt") or ""),
        platform="youtube",
    )
    sources = fact.get("sources") or []
    if sources:
        meta["caption_yt"] += "\n\nSumber:\n" + "\n".join(sources)
    return meta


def publish_pair(token: str, video: Path, caption: str) -> tuple[dict, dict]:
    reel = publish_reel(token, video, caption)
    try:
        story_result = publish_story(token, video)
    except PostError as exc:
        log("WARN", f"Story publish failed once, retrying same video: {exc}")
        time.sleep(2)
        try:
            story_result = publish_story(token, video)
        except PostError as exc2:
            story_result = {"ok": False, "error": str(exc2)}
            log("ERROR", f"Story publish failed after retry: {exc2}")
    return reel, story_result


def record_from_meta(meta: dict, reel: dict | None, story_result: dict | None) -> dict:
    clip_ids = list(meta.get("clip_ids") or [])
    rec = {
        "id": int(clip_ids[0]) if clip_ids else None,
        "clip_ids": clip_ids,
        "n_clips": meta.get("n_clips") or len(clip_ids),
        "theme": meta.get("theme"),
        "query": meta.get("query"),
        "fact_id": meta.get("fact_id"),
        "hook": meta.get("hook"),
        "hook_style": meta.get("hook_style"),
        "comment_prompt": meta.get("comment_prompt"),
        "voice": meta.get("voice"),
        "music": meta.get("music"),
        "vo_duration": meta.get("vo_duration"),
        "timestamp": iso_now(),
        "caption": meta.get("caption"),
    }
    if reel:
        rec["reel_id"] = reel.get("video_id")
        rec["reel_post_id"] = reel.get("post_id")
        rec["reel_url"] = reel.get("url")
    if story_result is not None:
        rec["story"] = {k: v for k, v in story_result.items() if k != "raw"}
    return rec


def audio_stream_ok(path: Path) -> tuple[bool, str]:
    """Return whether the file has a non-silent audio stream, plus a short report."""
    probe = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-select_streams", "a:0",
            "-show_entries", "stream=codec_name,channels,sample_rate,duration",
            "-of", "default=noprint_wrappers=1",
            str(path),
        ],
        capture_output=True, text=True, timeout=30,
    )
    info = (probe.stdout or "").strip() or "no audio stream"
    if probe.returncode != 0 or "codec_name=" not in info:
        return False, info
    vol = subprocess.run(
        ["ffmpeg", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, timeout=60,
    )
    err = vol.stderr or ""
    mean = None
    for line in err.splitlines():
        if "mean_volume" in line:
            info += " | " + line.strip().split("]", 1)[-1].strip()
            try:
                mean = float(line.split("mean_volume:")[-1].replace("dB", "").strip())
            except ValueError:
                pass
    if mean is None:
        return False, info + " | mean_volume missing"
    if mean <= -50:
        return False, info + " | too quiet / likely silent"
    return True, info


def find_local_test_clip() -> Path:
    for name in ("test_reel.mp4", "src.mp4"):
        p = BASE / name
        if p.is_file() and p.stat().st_size > 1000:
            return p
    raise PostError("No local test clip (test_reel.mp4 or src.mp4) found")


def run_local_audio_test(theme: str | None = None) -> int:
    """Legacy single-clip music test. Prefer --dry-run for the full episode."""
    workdir = Path(tempfile.mkdtemp(prefix="fbreels-test-"))
    dest = BASE / "test_with_music.mp4"
    try:
        theme = theme if theme in THEMES else random.choice(list(THEMES))
        src = find_local_test_clip()
        log("INFO", f"Local audio test theme={theme} src={src.name}")
        if not pick_music(theme):
            raise PostError(f"No music tracks in {MUSIC_DIR / theme}")
        tmp = workdir / "out.mp4"
        music_name = convert_vertical(src, tmp, theme=theme)
        dest.write_bytes(tmp.read_bytes())
        ok, report = audio_stream_ok(dest)
        log("INFO" if ok else "ERROR", f"Audio check: {report}")
        if not ok:
            raise PostError("Converted file has no audible audio stream")
        print("TEST_OK=1", flush=True)
        print(f"THEME={theme}", flush=True)
        print(f"MUSIC={music_name}", flush=True)
        print(f"OUTPUT={dest}", flush=True)
        print(f"AUDIO={report}", flush=True)
        return 0
    except PostError as exc:
        log("ERROR", str(exc))
        return 1
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def run_dry_run(theme: str | None = None, output: Path | None = None, fact_id: str | None = None) -> int:
    """Download 4-8 clips, narrate, caption, mix music; do not upload or write posted.json."""
    workdir = Path(tempfile.mkdtemp(prefix="fbreels-dry-"))
    keep_output = output is not None
    dest = Path(output) if output else workdir / "episode.mp4"
    try:
        api_key = load_pixabay_key()
        records = load_posted()
        theme_name = pick_theme(theme)
        import tiktok_upload
        import ig_upload
        log(
            "INFO",
            f"Starting dry-run theme={theme_name} already_posted={len(posted_ids(records))} "
            f"tiktok_enabled={int(tiktok_upload.tiktok_enabled())} "
            f"tiktok_privacy={tiktok_upload.requested_privacy()} "
            f"tiktok_audited={int(tiktok_upload.tiktok_audited())} "
            f"ig_enabled={int(ig_upload.ig_enabled())}",
        )
        last_error = "unknown error"
        for idx in (1, 2):
            try:
                # unique work dir slice so retries do not collide
                sub = workdir / f"try{idx}"
                sub.mkdir()
                tmp = dest if keep_output and idx == 1 else sub / "episode.mp4"
                if keep_output:
                    tmp = dest
                meta = make_episode(
                    theme_name, api_key, sub, records, tmp, forced_fact=fact_id,
                    theme_locked=bool(theme), allow_review_reuse=True,
                )
                if keep_output and tmp != dest:
                    dest.write_bytes(tmp.read_bytes())
                yt_video = Path(meta.get("video_yt") or tmp)
                if keep_output and yt_video.is_file() and yt_video.resolve() != dest.resolve():
                    dest.write_bytes(yt_video.read_bytes())
                print("DRY_RUN_OK=1", flush=True)
                print(f"THEME={meta.get('theme')}", flush=True)
                print(f"QUERY={meta.get('query')}", flush=True)
                print(f"FACT_ID={meta.get('fact_id')}", flush=True)
                print(f"HOOK={meta.get('hook')}", flush=True)
                print(f"HOOK_SCREEN={str(meta.get('hook_screen') or '').replace(chr(10), ' / ')}", flush=True)
                print(f"HOOK_STYLE={meta.get('hook_style') or ''}", flush=True)
                print(f"HOOK_SOURCE={meta.get('hook_source') or ''}", flush=True)
                print(f"COMMENT_PROMPT={meta.get('comment_prompt') or ''}", flush=True)
                print(f"CLIPS={','.join(str(i) for i in meta.get('clip_ids') or [])}", flush=True)
                print(f"VOICE={meta.get('voice')}", flush=True)
                print(f"TTS_RATE={episode.TTS_RATE}", flush=True)
                print(f"TTS_PITCH={episode.TTS_PITCH}", flush=True)
                print(f"VOICE_SPEED={episode.VOICE_SPEED}", flush=True)
                print(f"OUTRO_SPEED={episode.OUTRO_SPEED}", flush=True)

                print(f"MUSIC={meta.get('music')}", flush=True)
                print(f"VO_DURATION={meta.get('vo_duration')}", flush=True)
                print(f"OUTPUT={dest if keep_output else ''}", flush=True)
                print(f"AUDIO={meta.get('audio')}", flush=True)
                return 0
            except PostError as exc:
                last_error = str(exc)
                log("ERROR", f"Dry-run attempt {idx} failed: {exc}")
                continue
        raise PostError(f"Dry-run failed: {last_error}")
    except PostError as exc:
        log("ERROR", str(exc))
        return 1
    except Exception as exc:
        log("ERROR", f"Unexpected error: {type(exc).__name__}: {exc}")
        return 1
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
        log("INFO", "Temp files cleaned")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Post one stitched Pixabay episode to Facebook Reels + Story")
    p.add_argument(
        "--test-local",
        action="store_true",
        help="Legacy: convert one local clip with music; do not post",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Download 4-8 clips, add narasi and captions; do not upload to Facebook",
    )
    p.add_argument("--theme", choices=sorted(THEMES), help="Force a theme (optional)")
    p.add_argument("--fact", help="Force a fact id from facts.json (optional, dry-run/testing)")
    p.add_argument("--output", help="Where to write the dry-run video (optional)")
    p.add_argument(
        "--youtube-only",
        action="store_true",
        help="Upload an existing video to YouTube only (no Facebook post)",
    )
    p.add_argument("--video", help="Existing mp4 for --youtube-only")
    p.add_argument("--backfill", action="store_true", help="Extra YouTube Short/TikTok for a missed slot; no Facebook/Instagram, ignores slot gates")
    p.add_argument(
        "--voice-candidate",
        choices=sorted(episode.VOICE_CANDIDATES),
        default=None,
        help="Narrator candidate: v1 (Ardi, gurita default) or v3 (Remy, optional).",
    )
    return p.parse_args(argv)


def _fact_by_id(fact_id: str | None) -> dict | None:
    if not fact_id:
        return None
    facts = episode.load_facts(BASE)
    for items in facts.values():
        for fact in items:
            if fact.get("id") == fact_id:
                return fact
    return None


def _clean_platform(result: dict | None) -> dict:
    if not isinstance(result, dict):
        return {}
    return {k: v for k, v in result.items() if k != "raw"}


def _print_platform_results(record: dict) -> None:
    print(f"REEL_URL={record.get('reel_url') or ''}", flush=True)
    print(f"REEL_ID={record.get('reel_id') or ''}", flush=True)
    story = record.get("story") if isinstance(record.get("story"), dict) else {}
    print(f"STORY_ID={story.get('post_id') or story.get('video_id') or ''}", flush=True)
    print(f"STORY_OK={int(bool(story.get('ok')))}", flush=True)
    print(f"FB_OK={int(bool(successful_facebook_post(record)))}", flush=True)
    if record.get("facebook_error"):
        print(f"FB_ERROR={record.get('facebook_error')}", flush=True)
    print(f"FACT_ID={record.get('fact_id') or ''}", flush=True)
    print(f"CLIPS={','.join(str(i) for i in record.get('clip_ids') or [])}", flush=True)
    print(f"THEME={record.get('theme') or ''}", flush=True)
    yt = record.get("youtube") if isinstance(record.get("youtube"), dict) else {}
    print(f"YT_OK={int(bool(yt.get('ok')))}", flush=True)
    print(f"YT_URL={yt.get('url') or ''}", flush=True)
    print(f"YT_ID={yt.get('video_id') or ''}", flush=True)
    print(f"YT_PRIVACY={yt.get('privacy_status') or ''}", flush=True)
    if yt.get("error"):
        print(f"YT_ERROR={yt.get('error')}", flush=True)
    ttk = record.get("tiktok") if isinstance(record.get("tiktok"), dict) else {}
    if ttk:
        print(f"TIKTOK_OK={int(bool(ttk.get('ok')))}", flush=True)
        print(f"TIKTOK_PUBLISH_ID={ttk.get('publish_id') or ''}", flush=True)
        if ttk.get("url"):
            print(f"TIKTOK_URL={ttk.get('url')}", flush=True)
        if ttk.get("error"):
            print(f"TIKTOK_ERROR={ttk.get('error')}", flush=True)
        if ttk.get("privacy_level") or ttk.get("privacy"):
            print(f"TIKTOK_PRIVACY={ttk.get('privacy_level') or ttk.get('privacy')}", flush=True)
    ig = record.get("instagram") if isinstance(record.get("instagram"), dict) else {}
    if ig:
        print(f"IG_OK={int(bool(ig.get('ok')))}", flush=True)
        print(f"IG_URL={ig.get('url') or ''}", flush=True)
        if ig.get("error"):
            print(f"IG_ERROR={ig.get('error')}", flush=True)


def _write_job_summary(record: dict, fb_failed: bool) -> None:
    lines = ["## Poster result"]
    if successful_facebook_post(record):
        lines.append(f"- Facebook Reel: OK {record.get('reel_url') or record.get('reel_id')}")
    else:
        lines.append(f"- Facebook Reel: FAILED {record.get('facebook_error') or 'no reel published'}")
    story = record.get("story") if isinstance(record.get("story"), dict) else {}
    if story.get("ok"):
        lines.append(f"- Facebook Story: OK {story.get('post_id') or story.get('video_id') or ''}")
    elif story or record.get("facebook_error"):
        lines.append(f"- Facebook Story: FAILED {story.get('error') or record.get('facebook_error') or ''}")
    yt = record.get("youtube") if isinstance(record.get("youtube"), dict) else {}
    if yt.get("ok"):
        lines.append(f"- YouTube Short: OK {yt.get('url') or yt.get('video_id')}")
    elif yt.get("skipped"):
        lines.append(f"- YouTube Short: skipped {yt.get('error') or ''}")
    else:
        lines.append(f"- YouTube Short: FAILED {yt.get('error') or 'not attempted'}")
    ttk = record.get("tiktok") if isinstance(record.get("tiktok"), dict) else {}
    if ttk.get("ok"):
        lines.append(f"- TikTok: OK {ttk.get('publish_id') or ttk.get('url')}")
    elif ttk.get("skipped"):
        lines.append(f"- TikTok: skipped {ttk.get('error') or ''}")
    elif ttk:
        lines.append(f"- TikTok: FAILED {ttk.get('error') or ''}")
    ig = record.get("instagram") if isinstance(record.get("instagram"), dict) else {}
    if ig.get("ok"):
        lines.append(f"- Instagram: OK {ig.get('url') or ig.get('media_id')}")
    elif ig.get("skipped"):
        lines.append(f"- Instagram: skipped {ig.get('error') or ''}")
    elif ig:
        lines.append(f"- Instagram: FAILED {ig.get('error') or ''}")
    if fb_failed:
        lines.append("")
        lines.append("Job marked failed because Facebook Reel or Story failed after other platforms were attempted.")
    summary = "\n".join(lines) + "\n"
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        try:
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(summary)
        except OSError:
            pass
    marker = BASE / "platform_failures.txt"
    if fb_failed:
        marker.write_text(
            "Facebook Reel or Story failed after other platforms were attempted. "
            f"{record.get('facebook_error') or ''}\n",
            encoding="utf-8",
        )
    elif marker.is_file():
        marker.unlink(missing_ok=True)


def _attach_shares(record: dict, yt: dict, tt: dict, ig: dict) -> None:
    record["youtube"] = _clean_platform(yt)
    if tt.get("ok") or not tt.get("skipped"):
        record["tiktok"] = _clean_platform(tt)
    if ig.get("ok") or not ig.get("skipped"):
        record["instagram"] = _clean_platform(ig)


def _instagram_caption(meta: dict) -> str:

    caption = str(meta.get("caption") or "").strip()
    if caption:
        return caption
    theme = str(meta.get("theme") or "")
    hook = str(meta.get("hook") or "").strip() or "Rahasia Dunia"
    tags = HASHTAGS.get(theme) or "#RahasiaDunia #FaktaDunia"
    return f"{hook}\n\n{tags}\n\nVideo: Pixabay\nMusik: FreePD (CC0)"


def _share_to_other_platforms(video: Path, meta: dict) -> tuple[dict, dict, dict]:
    """YouTube + optional TikTok + optional Instagram. Never raise; never break a Facebook success."""
    import youtube_upload
    import tiktok_upload
    import ig_upload
    import mailer

    youtube_upload.log = log
    youtube_upload.register_secret = register_secret
    youtube_upload.scrub = scrub
    tiktok_upload.log = log
    tiktok_upload.register_secret = register_secret
    ig_upload.log = log
    ig_upload.register_secret = register_secret
    ig_upload.scrub = scrub

    hook = str(meta.get("hook") or "")
    script = str(meta.get("script") or "")
    theme = str(meta.get("theme") or "")
    tags = HASHTAGS.get(theme) or "#RahasiaDunia #FaktaDunia"
    comment_prompt = str(meta.get("comment_prompt") or "")
    yt_video = Path(meta.get("video_yt") or video)
    if not yt_video.is_file():
        yt_video = video
    already_yt = None if BACKFILL else current_slot_youtube(load_posted())
    if already_yt:
        prev = already_yt.get("youtube") or {}
        slot = post_slot(now_wita())
        log(
            "INFO",
            f"Skipping YouTube Short; slot {slot} already has id={prev.get('video_id') or prev.get('url')}",
        )
        yt = {
            "ok": False,
            "skipped": True,
            "kind": "slot",
            "error": f"Slot {slot} already has a YouTube Short",
            "video_id": prev.get("video_id"),
            "url": prev.get("url"),
            "privacy_status": prev.get("privacy_status"),
        }
        youtube_upload.write_job_summary(yt)
    else:
        yt = youtube_upload.publish_youtube_short(
            BASE, yt_video, hook, script, tags, comment_prompt=comment_prompt,
        )
        youtube_upload.write_job_summary(yt)
    if yt.get("kind") == "invalid_grant" or (not yt.get("ok") and not yt.get("skipped") and yt.get("kind") == "auth"):
        mailer.send_alert(
            "Token YouTube bermasalah",
            yt.get("error") or "Refresh token Google gagal. Periksa OAuth (youtube.upload, youtube.readonly, gmail.send).",
        )
    title = youtube_upload.yt_title(hook)
    already_tt = None if BACKFILL else current_slot_tiktok(load_posted())
    if already_tt:
        ttk = already_tt.get("tiktok") or {}
        slot = post_slot(now_wita())
        log(
            "INFO",
            f"Skipping TikTok; slot {slot} already has publish_id={ttk.get('publish_id') or ttk.get('url')}",
        )
        tt = {
            "ok": False,
            "skipped": True,
            "kind": "slot",
            "error": f"Slot {slot} already has a TikTok post",
            "publish_id": ttk.get("publish_id"),
        }
    else:
        tt = tiktok_upload.publish_tiktok(video, title)

    already_ig = current_slot_instagram(load_posted())
    if BACKFILL:
        ig = {"ok": False, "skipped": True, "kind": "backfill", "error": "Instagram not used for backfill"}
    elif already_ig:
        prev = already_ig.get("instagram") or {}
        slot = post_slot(now_wita())
        log(
            "INFO",
            f"Skipping Instagram; slot {slot} already has media_id={prev.get('media_id') or prev.get('url')}",
        )
        ig = {
            "ok": False,
            "skipped": True,
            "kind": "slot",
            "error": f"Slot {slot} already has an Instagram Reel",
            "media_id": prev.get("media_id"),
            "url": prev.get("url"),
        }
    else:
        try:
            ig = ig_upload.publish_instagram_reel(video, _instagram_caption(meta))
        except Exception as exc:  # noqa: BLE001
            log("WARN", f"Instagram share failed (other platforms already attempted): {exc}")
            ig = {"ok": False, "kind": "upload", "error": f"{type(exc).__name__}: {exc}"}
    return yt, tt, ig


def _youtube_only(video: Path, fact_id: str | None) -> int:
    """Upload an already-rendered video to YouTube; do not post to Facebook."""
    import youtube_upload
    import tiktok_upload

    youtube_upload.log = log
    youtube_upload.register_secret = register_secret
    youtube_upload.scrub = scrub
    tiktok_upload.log = log
    tiktok_upload.register_secret = register_secret

    if not video.is_file():
        log("ERROR", f"Video not found: {video}")
        return 1
    fact = _fact_by_id(fact_id) or {}
    hook = str(fact.get("hook") or "")
    script = str(fact.get("script") or "")
    if fact_id and (not hook or not script):
        for rec in reversed(load_posted()):
            if rec.get("fact_id") == fact_id:
                hook = hook or str(rec.get("hook") or "")
                script = script or str(rec.get("script") or "")
                break
    hook = hook or "Rahasia Dunia"
    theme = ""
    if fact_id:
        facts = episode.load_facts(BASE)
        for tname, items in facts.items():
            if any(f.get("id") == fact_id for f in items):
                theme = tname
                break
    tags = HASHTAGS.get(theme) or "#RahasiaDunia #FaktaDunia"
    meta = {"hook": hook, "script": script, "theme": theme, "fact_id": fact_id}
    yt, tt, ig = _share_to_other_platforms(video, meta)
    print(f"YT_OK={int(bool(yt.get('ok')))}", flush=True)
    print(f"YT_URL={yt.get('url') or ''}", flush=True)
    print(f"YT_ID={yt.get('video_id') or ''}", flush=True)
    print(f"YT_PRIVACY={yt.get('privacy_status') or ''}", flush=True)
    print(f"YT_LOCKED_PRIVATE={int(bool(yt.get('locked_private')))}", flush=True)
    if yt.get("error"):
        print(f"YT_ERROR={yt.get('error')}", flush=True)
    if tt.get("ok") or not tt.get("skipped"):
        print(f"TIKTOK_OK={int(bool(tt.get('ok')))}", flush=True)
        if tt.get("error"):
            print(f"TIKTOK_ERROR={tt.get('error')}", flush=True)
    if ig.get("ok") or not ig.get("skipped"):
        print(f"IG_OK={int(bool(ig.get('ok')))}", flush=True)
        if ig.get("url"):
            print(f"IG_URL={ig.get('url')}", flush=True)
        if ig.get("error"):
            print(f"IG_ERROR={ig.get('error')}", flush=True)
    # Record on the existing fact entry when possible; otherwise append a note-only record.
    if yt.get("ok") or tt.get("ok") or ig.get("ok"):
        records = load_posted()
        updated = False
        if fact_id:
            for rec in reversed(records):
                if rec.get("fact_id") == fact_id:
                    rec["youtube"] = {k: v for k, v in yt.items() if k != "raw"}
                    if tt.get("ok") or not tt.get("skipped"):
                        rec["tiktok"] = {k: v for k, v in tt.items() if k != "raw"}
                    if ig.get("ok") or not ig.get("skipped"):
                        rec["instagram"] = {k: v for k, v in ig.items() if k != "raw"}
                    updated = True
                    break
        if updated:
            save_posted(records)
            log("INFO", f"Updated posted.json with YouTube id={yt.get('video_id')}")
        else:
            rec = record_from_meta(
                {"fact_id": fact_id, "hook": hook, "theme": theme, "caption": "", "clip_ids": []},
                None, None,
            )
            rec["youtube"] = {k: v for k, v in yt.items() if k != "raw"}
            if tt.get("ok") or not tt.get("skipped"):
                rec["tiktok"] = {k: v for k, v in tt.items() if k != "raw"}
            if ig.get("ok") or not ig.get("skipped"):
                rec["instagram"] = {k: v for k, v in ig.items() if k != "raw"}
            rec["note"] = "youtube-only"
            append_record(records, rec)
    return 0 if yt.get("ok") or yt.get("skipped") else 1


def _review_copy(dest, meta=None):
    """t863u: keep a copy of the finished video for the Drive review job (never affects posting)."""
    out = os.environ.get("REVIEW_COPY_DIR", "").strip()
    if not out:
        return
    try:
        import shutil
        o = Path(out)
        o.mkdir(parents=True, exist_ok=True)
        stamp = (datetime.utcnow() + timedelta(hours=8)).strftime("%Y%m%d-%H%M")
        fid = str((meta or {}).get("fact_id") or "short")[:40].replace("/", "_")
        shutil.copy2(dest, o / f"rosa-short-{stamp}-{fid}.mp4")
    except Exception as exc:  # noqa
        print(f"::warning::review copy skipped: {type(exc).__name__}", flush=True)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if getattr(args, "voice_candidate", None):
        episode.apply_voice_candidate(args.voice_candidate)
    if args.test_local:
        return run_local_audio_test(args.theme)
    if getattr(args, "youtube_only", False):
        if not args.video:
            log("ERROR", "--youtube-only membutuhkan --video")
            return 1
        return _youtube_only(Path(args.video).expanduser().resolve(), getattr(args, "fact", None))
    if args.dry_run:
        out = Path(args.output).expanduser().resolve() if args.output else None
        return run_dry_run(args.theme, out, fact_id=getattr(args, "fact", None))

    global BACKFILL
    BACKFILL = bool(getattr(args, "backfill", False))
    workdir = Path(tempfile.mkdtemp(prefix="fbreels-"))
    try:
        fb_preload_error = ""
        token = ""
        try:
            if BACKFILL:
                raise PostError("Facebook skipped (backfill)")
            token = load_token()
        except PostError as exc:
            fb_preload_error = str(exc)
            log("ERROR", f"Facebook token unavailable; continuing with other platforms: {exc}")
            try:
                import mailer
                if not BACKFILL:
                    mailer.send_alert("Facebook token tidak tersedia", fb_preload_error)
            except Exception:
                pass
        api_key = load_pixabay_key()
        records = load_posted()
        slot = post_slot(now_wita())
        existing_fb = None if BACKFILL else current_slot_post(records)
        existing_any = None if BACKFILL else current_slot_attempt(records)
        if existing_fb:
            log(
                "INFO",
                f"Skipping upload; slot {slot} already posted "
                f"fact={existing_fb.get('fact_id')} at {existing_fb.get('timestamp')} "
                f"reel={existing_fb.get('reel_url')}",
            )
            print("SLOT_SKIP=1", flush=True)
            print(f"SLOT={slot}", flush=True)
            print(f"FACT_ID={existing_fb.get('fact_id') or ''}", flush=True)
            print(f"REEL_URL={existing_fb.get('reel_url') or ''}", flush=True)
            print(f"POSTED_AT={existing_fb.get('timestamp') or ''}", flush=True)
            return 0
        if existing_any:
            # Slot already ran (Facebook may have failed). Do not post Facebook
            # for this missed/attempted slot when the token comes back, and do
            # not render a second Short/TikTok for the same slot.
            log(
                "INFO",
                f"Skipping upload; slot {slot} already attempted "
                f"fact={existing_any.get('fact_id')} at {existing_any.get('timestamp')} "
                f"fb_ok={int(successful_facebook_post(existing_any))} "
                f"yt={((existing_any.get('youtube') or {}).get('url') or '')} "
                f"facebook_error={existing_any.get('facebook_error') or ''}",
            )
            print("SLOT_SKIP=1", flush=True)
            print(f"SLOT={slot}", flush=True)
            print(f"FACT_ID={existing_any.get('fact_id') or ''}", flush=True)
            print(f"REEL_URL={existing_any.get('reel_url') or ''}", flush=True)
            print(f"POSTED_AT={existing_any.get('timestamp') or ''}", flush=True)
            _print_platform_results(existing_any)
            if not successful_facebook_post(existing_any):
                # Jangan terlihat hijau: slot ini Facebook-nya gagal (mis. token
                # mati). Catch-up berikutnya tetap tidak posting dobel, tapi
                # run harus merah supaya watchdog/email menangkapnya.
                print("PLATFORM_PARTIAL=1", flush=True)
                return 1
            return 0
        theme = pick_theme(args.theme)
        log("INFO", f"Starting post_one; already posted={len(posted_ids(records))} theme={theme} slot={slot}")

        last_error = "unknown error"
        for idx in (1, 2):
            sub = workdir / f"try{idx}"
            sub.mkdir()
            dest = sub / "episode.mp4"
            try:
                meta = make_episode(theme, api_key, sub, records, dest, forced_fact=getattr(args, "fact", None), theme_locked=bool(args.theme))
                _review_copy(dest, meta)
            except PostError as exc:
                last_error = str(exc)
                log("ERROR", f"Attempt {idx} failed before upload: {exc}")
                continue

            fb_error = fb_preload_error
            reel: dict = {}
            story_result: dict = {"ok": False}
            if token:
                try:
                    reel, story_result = publish_pair(token, dest, meta["caption"])
                except PostError as exc:
                    fb_error = scrub(str(exc))
                    log("ERROR", f"Facebook Reel/Story failed; continuing with YouTube/TikTok/Instagram: {fb_error}")
                    reel, story_result = {}, {"ok": False, "error": fb_error}
                    try:
                        import mailer
                        mailer.send_alert("Facebook Reel/Story gagal", fb_error)
                    except Exception:
                        pass
            else:
                story_result = {"ok": False, "error": fb_error or "Facebook token unavailable"}
                log("ERROR", "Skipping Facebook Reel/Story; token unavailable")

            record = record_from_meta(meta, reel or None, story_result)
            record["facebook_attempted"] = not BACKFILL
            if BACKFILL:
                record["backfill"] = True
            if fb_error and not successful_facebook_post(record):
                record["facebook_error"] = fb_error
            try:
                yt, tt, ig = _share_to_other_platforms(dest, meta)
                _attach_shares(record, yt, tt, ig)
            except Exception as exc:  # noqa: BLE001
                log("WARN", f"YouTube/TikTok/Instagram share failed (continuing): {exc}")
            append_record(records, record)

            if BACKFILL:
                yt_ok = bool((record.get("youtube") or {}).get("ok"))
                _print_platform_results(record)
                log("INFO", f"Backfill done fact={record.get('fact_id')} yt={(record.get('youtube') or {}).get('url')} ok={int(yt_ok)}")
                return 0 if yt_ok else 1

            story_ok = bool((record.get("story") or {}).get("ok"))
            fb_ok = successful_facebook_post(record)
            fb_failed = (not fb_ok) or (not story_ok)
            _print_platform_results(record)
            _write_job_summary(record, fb_failed)
            if not fb_failed:
                log("INFO", f"Done. Reel {record.get('reel_url')} fact={record.get('fact_id')} yt={record.get('youtube', {}).get('url')}")
                return 0
            if fb_ok and not story_ok:
                last_error = f"Reel published but Story failed for fact={record.get('fact_id')}"
            else:
                last_error = f"Facebook Reel failed for fact={record.get('fact_id')}: {record.get('facebook_error') or 'no reel published'}"
            log("ERROR", last_error)
            print("PLATFORM_PARTIAL=1", flush=True)
            return 1

        log("ERROR", f"Both attempts failed: {last_error}")
        try:
            import mailer
            mailer.send_alert("Poster gagal sebelum unggah", last_error)
        except Exception:
            pass
        return 1
    except PostError as exc:
        log("ERROR", str(exc))
        try:
            import mailer
            mailer.send_alert("Poster gagal", str(exc))
        except Exception:
            pass
        return 1
    except Exception as exc:
        log("ERROR", f"Unexpected error: {type(exc).__name__}: {exc}")
        try:
            import mailer
            mailer.send_alert("Poster gagal (kesalahan tak terduga)", f"{type(exc).__name__}: {exc}")
        except Exception:
            pass
        return 1
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
        log("INFO", "Temp files cleaned")


if __name__ == "__main__":
    sys.exit(main())

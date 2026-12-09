#!/usr/bin/env python3
"""yt_guard: anti "mass-produced / inauthentic / reused content" safeguards for every YouTube upload.

One shared module (stdlib only), imported by the uploaders of Rosa, Kids Family and Pararel Story.
It NEVER prints secrets and fails OPEN on infrastructure problems (no network, no ffmpeg, no token)
so autonomy is kept; it fails CLOSED only on a firm finding (exact/near duplicate video, daily cap hit).

    pre = yt_guard.preflight("rosa", "short", video, title, description, tags, token=access, summary="...")
    if not pre.ok: ... skip upload, log pre.reasons
    ... upload with pre.title / pre.description / pre.tags and yt_guard.synthetic_status(status) ...
    yt_guard.record(pre, video_id, url)

State: JSON registry (last uploads per channel with title/description/tags/fingerprints/WITA day).
Stored on the dedicated branch `guard-state` (file guard_state.json) through the GitHub Contents API
(GITHUB_TOKEN / GH_TOKEN, GITHUB_REPOSITORY), so no workflow commit step can race with it;
falls back to ./guard_state.local.json when there is no token.
"""
from __future__ import annotations

import base64
import difflib
import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

WITA = timezone(timedelta(hours=8))
STATE_BRANCH = os.environ.get("YT_GUARD_BRANCH", "guard-state")
STATE_FILE = "guard_state.json"
LOCAL_FILE = Path(os.environ.get("YT_GUARD_LOCAL", "guard_state.local.json"))
HISTORY_N = 30            # titles/descriptions compared against the last N uploads per channel
KEEP_PER_CHANNEL = 80
KEEP_FP = 40              # fingerprints are kept for the last N uploads per channel

# Per WITA day, per channel: max long-form, max Shorts, max total. Existing schedules are
# Rosa 1 long + 2 Shorts, Pararel 2 episodes + 1 Short, Kids 2 long (ID+EN) + 1 Short, so these never cut output;
# they only stop a runaway loop / duplicate catch-ups from flooding a channel.
CAPS = {
    "rosa":    {"long": 2, "short": 2, "total": 3},
    "pararel": {"long": 2, "short": 2, "total": 3},
    "kids":    {"long": 2, "short": 2, "total": 3},
}
JITTER_MAX_S = int(os.environ.get("YT_GUARD_JITTER_MAX", "150"))


def log(msg: str) -> None:
    print(f"[guard] {msg}", flush=True)


def today_wita() -> str:
    return datetime.now(WITA).strftime("%Y-%m-%d")


# ----------------------------------------------------------------------------- state backend
def _repo() -> str:
    return os.environ.get("GITHUB_REPOSITORY", "") or "kikiehhh/rahasiadunia"


def _gh_token() -> str:
    return os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""


def _gh(method: str, path: str, body: dict | None = None, timeout: int = 30):
    tok = _gh_token()
    if not tok:
        return None, None
    req = urllib.request.Request(
        f"https://api.github.com/repos/{_repo()}/{path}", method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "yt-guard"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except Exception:
            return e.code, {}
    except Exception:
        return None, None


def _empty() -> dict:
    return {"version": 1, "uploads": []}


def load_state() -> tuple[dict, str | None]:
    """-> (state, sha or None). Remote first, then local file, then empty."""
    st, js = _gh("GET", f"contents/{STATE_FILE}?ref={STATE_BRANCH}")
    if st == 200 and js.get("content"):
        try:
            return json.loads(base64.b64decode(js["content"]).decode()), js.get("sha")
        except Exception:
            pass
    if LOCAL_FILE.is_file():
        try:
            return json.loads(LOCAL_FILE.read_text(encoding="utf-8")), None
        except Exception:
            pass
    return _empty(), None


def _prune(state: dict) -> dict:
    keep, per_ch = [], {}
    for u in reversed(state.get("uploads", [])):
        n = per_ch.get(u.get("ch"), 0)
        per_ch[u.get("ch")] = n + 1
        if n >= KEEP_PER_CHANNEL:
            continue
        if n >= KEEP_FP:
            u = {k: v for k, v in u.items() if k not in ("vfp", "afp")}
        keep.append(u)
    state["uploads"] = list(reversed(keep))
    return state


def append_entry(entry: dict) -> bool:
    """Append one upload entry (remote w/ optimistic retry, plus local mirror). True if persisted."""
    ok = False
    for _ in range(5):
        state, sha = load_state()
        if any(u.get("id") and u.get("id") == entry.get("id") for u in state["uploads"]):
            ok = True
            break
        state["uploads"].append(entry)
        _prune(state)
        if not _gh_token():
            break
        body = {"message": f"guard: record {entry.get('ch')} {entry.get('kind')} {entry.get('id')}",
                "content": base64.b64encode(json.dumps(state, ensure_ascii=False).encode()).decode(),
                "branch": STATE_BRANCH}
        if sha:
            body["sha"] = sha
        st, _ = _gh("PUT", f"contents/{STATE_FILE}", body)
        if st in (200, 201):
            ok = True
            break
        time.sleep(1 + random.random() * 2)  # 409/422 = someone else wrote: reload and retry
    try:
        st2, _s = load_state()
        if not any(u.get("id") == entry.get("id") for u in st2["uploads"]):
            st2["uploads"].append(entry)
        LOCAL_FILE.write_text(json.dumps(_prune(st2), ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return ok


# ----------------------------------------------------------------------------- text similarity
_STOP_PREFIX = re.compile(r"^(episode|eps\.?|ep\.?)\s*\d+[:.\- ]*", re.I)


def norm_title(t: str) -> str:
    t = (t or "").lower()
    t = re.sub(r"#\w+", " ", t)
    t = re.sub(r"\b(eps?\.?|episode)\s*\d+\b", " ", t)
    t = re.sub(r"[^\w\s]", " ", t, flags=re.U)
    return re.sub(r"\s+", " ", t).strip()


def title_sim(a: str, b: str) -> float:
    na, nb = norm_title(a), norm_title(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    r = difflib.SequenceMatcher(None, na, nb).ratio()
    sa, sb = set(na.split()), set(nb.split())
    j = len(sa & sb) / max(1, len(sa | sb))
    return max(r, j)


def _lines(desc: str) -> list[str]:
    return [re.sub(r"\s+", " ", l).strip() for l in (desc or "").splitlines() if l.strip()]


def unique_body(desc: str, history_descs: list[str]) -> str:
    """Description without lines/hashtags/credits that repeat in >=40% of recent descriptions (= boilerplate)."""
    from collections import Counter
    cnt: Counter = Counter()
    for d in history_descs:
        for l in set(_lines(d)):
            cnt[l.lower()] += 1
    cut = max(2, int(len(history_descs) * 0.4))
    out = []
    for l in _lines(desc):
        if l.startswith("#") or re.fullmatch(r"(#\w+\s*)+", l):
            continue
        if cnt[l.lower()] >= cut:
            continue
        out.append(l)
    return " ".join(out)


def _shingles(text: str, k: int = 3) -> set:
    w = re.findall(r"\w+", (text or "").lower(), flags=re.U)
    return {" ".join(w[i:i + k]) for i in range(max(0, len(w) - k + 1))} or set(w)


def body_sim(a: str, b: str) -> float:
    sa, sb = _shingles(a), _shingles(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def tag_sim(a: list[str], b: list[str]) -> float:
    sa, sb = {x.lower() for x in a}, {x.lower() for x in b}
    return len(sa & sb) / max(1, len(sa | sb))


# ----------------------------------------------------------------------------- fingerprints
def _have_ffmpeg() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def _duration(path: Path) -> float:
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                           capture_output=True, text=True, timeout=60)
        return float(r.stdout.strip() or 0)
    except Exception:
        return 0.0


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def video_hashes(path: Path, dur: float, n: int = 16) -> list[str]:
    """n evenly spaced frames -> 8x8 dHash each (hex). [] if ffmpeg missing."""
    if not _have_ffmpeg() or dur <= 2:
        return []
    out = []
    for i in range(n):
        t = dur * (i + 0.5) / n
        try:
            r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1",
                                "-vf", "scale=9:8:flags=area,format=gray", "-f", "rawvideo", "-"],
                               capture_output=True, timeout=90)
            px = r.stdout
            if len(px) != 72:
                continue
            bits = 0
            for y in range(8):
                for x in range(8):
                    bits = (bits << 1) | (1 if px[y * 9 + x] > px[y * 9 + x + 1] else 0)
            out.append(f"{bits:016x}")
        except Exception:
            continue
    return out


def audio_envelope(path: Path, max_s: int = 1800) -> str:
    """Per 0.5 s two hex chars: quantized log-RMS and zero-crossing rate (pitch proxy). '' if ffmpeg missing."""
    if not _have_ffmpeg():
        return ""
    try:
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "2000",
                            "-t", str(max_s), "-f", "s16le", "-"], capture_output=True, timeout=600)
    except Exception:
        return ""
    import array
    import math
    a = array.array("h")
    data = r.stdout
    a.frombytes(data[: len(data) // 2 * 2])
    W = 1000  # 0.5 s
    hexd = "0123456789abcdef"
    out = []
    for i in range(0, len(a) - W + 1, W):
        seg = a[i:i + W]
        rms = math.sqrt(sum(x * x for x in seg) / W) or 1.0
        zc = sum(1 for j in range(1, W) if (seg[j - 1] < 0) != (seg[j] < 0))
        out.append(hexd[int(max(0, min(15, (math.log10(rms) - 1.0) * 4.5)))])
        out.append(hexd[min(15, zc // 25)])
    return "".join(out)


def fingerprint(path: Path) -> dict:
    fp = {"sha": "", "dur": 0.0, "vh": [], "env": "", "asha": ""}
    try:
        fp["sha"] = sha256_file(path)
        fp["dur"] = round(_duration(path), 2)
        fp["vh"] = video_hashes(path, fp["dur"])
        fp["env"] = audio_envelope(path)
        if fp["env"]:
            fp["asha"] = hashlib.sha256(fp["env"].encode()).hexdigest()[:16]
    except Exception as exc:  # fail open
        log(f"fingerprint partial ({type(exc).__name__})")
    return fp


def video_distance(a: list[str], b: list[str]) -> float:
    n = min(len(a), len(b))
    if n < 8:
        return 1.0
    tot = sum(bin(int(a[i], 16) ^ int(b[i], 16)).count("1") for i in range(n))
    return tot / (n * 64.0)


def env_distance(a: str, b: str) -> float:
    n = min(len(a), len(b))
    if n < 15:
        return 1.0
    return sum(abs(int(a[i], 16) - int(b[i], 16)) for i in range(n)) / (n * 15.0)


# calibrated on real renders of all three channels (test_yt_guard.py): a re-encode of the same video scores
# audio ~0.004 / video ~0.06; different videos of the same channel score audio >=0.04.
VIDEO_NEAR = 0.12     # sets/backgrounds repeat inside a channel, so video alone is weak evidence
AUDIO_NEAR = 0.015    # re-encode of the same audio ~0.004; different songs/voices >= 0.04


def _silent(env: str) -> bool:
    rms = env[0::2]
    return len(rms) < 15 or sum(1 for c in rms if c in "012") >= 0.9 * len(rms)


def compare_fp(new: dict, old: dict) -> str | None:
    if new.get("sha") and new.get("sha") == old.get("sha"):
        return "identik (sha256 sama)"
    if (new.get("asha") and new.get("asha") == old.get("asha") and new.get("env")
            and (new.get("dur") or 0) >= 30 and not _silent(new["env"])):
        return "audio identik"
    if abs((new.get("dur") or 0) - (old.get("dur") or 0)) > max(2.0, 0.03 * (old.get("dur") or 0)):
        return None
    vd = video_distance(new.get("vh") or [], old.get("vh") or [])
    ne, oe = new.get("env") or "", old.get("env") or ""
    if _silent(ne) or _silent(oe):
        return f"nyaris sama (video {vd:.3f}, tanpa audio)" if vd <= 0.02 else None
    ed = env_distance(ne, oe)
    if ed <= AUDIO_NEAR and vd <= VIDEO_NEAR:
        return f"nyaris sama (video {vd:.3f}, audio {ed:.3f})"
    return None


# ----------------------------------------------------------------------------- preflight
@dataclass
class Preflight:
    ok: bool
    channel: str
    kind: str
    title: str
    description: str
    tags: list
    fp: dict = field(default_factory=dict)
    reasons: list = field(default_factory=list)
    changed: list = field(default_factory=list)


def _count_today(uploads: list[dict], ch: str, kind: str | None = None) -> int:
    d = today_wita()
    return sum(1 for u in uploads if u.get("ch") == ch and u.get("day") == d and (kind is None or u.get("kind") == kind))


def _diff_suffix(seed: str, summary: str) -> str:
    """Honest differentiator for a title that collides with a recent one."""
    words = [w for w in re.findall(r"[A-Za-zÀ-ÿ]{5,}", summary or "")][:40]
    if words:
        pick = words[int(hashlib.md5(seed.encode()).hexdigest(), 16) % len(words)]
        return pick.capitalize()
    return datetime.now(WITA).strftime("%d %b")


def uniquify_title(title: str, recent_titles: list[str], variants: list[str] | None, summary: str, seed: str,
                   limit: int = 100) -> tuple[str, str]:
    """-> (title, note). Keeps title when it is unique enough, else tries variants, else a differentiated one."""
    def clash(t: str) -> float:
        return max([title_sim(t, r) for r in recent_titles] or [0.0])

    if clash(title) < 0.82:
        return title, ""
    for v in variants or []:
        if v and clash(v) < 0.82:
            return v[:limit], "judul diganti varian"
    tag = ""
    m = re.search(r"\s*(#shorts)\s*$", title, re.I)
    base = title[: m.start()].rstrip() if m else title
    if m:
        tag = " #Shorts"
    suf = _diff_suffix(seed, summary)
    for sep in (" — ", ": ", " | "):
        cand = f"{base}{sep}{suf}"
        if len(cand) + len(tag) > limit:
            cand = cand[: limit - len(tag) - 1].rstrip(" .,;:—|") + "…"
        cand += tag
        if clash(cand) < 0.82:
            return cand, "judul dibedakan"
    return (base[: limit - len(tag) - 8] + f" {datetime.now(WITA).strftime('%H%M')}" + tag)[:limit], "judul dibedakan (jam)"


def vary_tags(tags: list[str], recent_tag_sets: list[list[str]], seed: str, keep_core: int = 6) -> list[str]:
    tags = [t for t in dict.fromkeys(t.strip() for t in tags if t and t.strip())]
    if not tags or not recent_tag_sets or max(tag_sim(tags, r) for r in recent_tag_sets[:3]) < 0.9:
        return tags
    rnd = random.Random(seed)
    core, rest = tags[:keep_core], tags[keep_core:]
    rnd.shuffle(rest)
    rest = rest[: max(0, len(rest) - max(1, len(rest) // 4))]
    return core + rest


def preflight(channel: str, kind: str, video: Path | None, title: str, description: str, tags: list[str] | None = None,
              *, token: str | None = None, summary: str = "", variants: list[str] | None = None,
              seed: str = "", check_video: bool = True, bypass_cap: bool = False) -> Preflight:
    tags = list(tags or [])
    pre = Preflight(True, channel, kind, title, description, tags)
    try:
        state, _sha = load_state()
    except Exception as exc:
        log(f"state unavailable ({type(exc).__name__}); continuing without history")
        state = _empty()
    ups = state.get("uploads", [])
    mine = [u for u in ups if u.get("ch") == channel][-HISTORY_N:]

    # --- 3. daily cap
    cap = CAPS.get(channel, {"long": 2, "short": 2, "total": 3})
    if not bypass_cap:
        n_kind, n_tot = _count_today(ups, channel, kind), _count_today(ups, channel)
        if n_kind >= cap.get(kind, 2) or n_tot >= cap["total"]:
            pre.ok = False
            pre.reasons.append(f"batas harian {channel}: {n_kind} {kind} / {n_tot} total hari ini (maks {cap.get(kind, 2)}/{cap['total']})")
            return pre

    # --- 1. titles / descriptions / tags vs last N (state + live channel history)
    recent = list(mine)
    if token:
        try:
            for r in recent_from_youtube(token):
                if not any(r["id"] == u.get("id") for u in recent):
                    recent.append(r)
        except Exception as exc:
            log(f"live history skipped ({type(exc).__name__})")
    recent = recent[-HISTORY_N * 2:]
    titles = [u.get("title", "") for u in recent]
    new_title, note = uniquify_title(title, titles, variants, summary or description, seed or title)
    if note:
        pre.changed.append(note)
        pre.title = new_title
    # same opening words 3x in the last 6 -> try a variant for variety
    first = " ".join(norm_title(pre.title).split()[:2])
    if first and sum(1 for t in titles[-6:] if " ".join(norm_title(t).split()[:2]) == first) >= 3:
        for v in variants or []:
            if v and " ".join(norm_title(v).split()[:2]) != first and max([title_sim(v, t) for t in titles] or [0]) < 0.82:
                pre.title, _ = v[:100], pre.changed.append("pola judul diputar")
                break
    descs = [u.get("desc", "") for u in recent if u.get("desc") and u.get("kind") in (kind, None)]
    body = unique_body(pre.description, descs)
    prev_bodies = [unique_body(d, descs) for d in descs]
    thin = len(body) < 100
    dup_body = any(body_sim(body, pb) >= 0.6 for pb in prev_bodies if pb)
    if (thin or dup_body) and summary:
        pre.description = summary.strip() + "\n\n" + pre.description
        pre.changed.append("deskripsi ditambah ringkasan cerita/lagu")
    elif thin or dup_body:
        pre.reasons.append("deskripsi tipis/mirip upload sebelumnya (tidak ada ringkasan untuk ditambahkan)")
    pre.tags = vary_tags(pre.tags, [u.get("tags", []) for u in reversed(recent)], seed or pre.title)
    if pre.tags != tags:
        pre.changed.append("tag diputar")

    # --- 4. content fingerprint (same video / audio, also across channels)
    if check_video and video is not None and Path(video).is_file():
        fp = fingerprint(Path(video))
        pre.fp = fp
        for u in ups:
            old = u.get("vfp") or {}
            if not old and not u.get("afp"):
                continue
            old = dict(old)
            old.setdefault("env", (u.get("afp") or {}).get("env", ""))
            old.setdefault("asha", (u.get("afp") or {}).get("asha", ""))
            why = compare_fp(fp, old)
            if why:
                pre.ok = False
                pre.reasons.append(f"video duplikat dengan {u.get('ch')}/{u.get('id')}: {why}")
                break
    return pre


def record(pre: Preflight, video_id: str, url: str = "") -> bool:
    fp = pre.fp or {}
    entry = {"ch": pre.channel, "kind": pre.kind, "id": video_id, "url": url, "day": today_wita(),
             "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
             "title": pre.title, "desc": pre.description[:1500], "tags": pre.tags[:25],
             "vfp": {k: fp.get(k) for k in ("sha", "dur", "vh", "env", "asha") if fp.get(k)}}
    ok = append_entry(entry)
    log(f"recorded {pre.channel}/{pre.kind} {video_id} ({'remote' if ok else 'local only'})")
    return ok


# ----------------------------------------------------------------------------- misc helpers
def synthetic_status(status: dict) -> dict:
    """YouTube Data API: status.containsSyntheticMedia (AI/altered-content disclosure)."""
    status["containsSyntheticMedia"] = True
    return status


def jitter_sleep(event: str | None = None) -> None:
    """Small random delay before a scheduled upload so channels do not post on the exact same minute."""
    ev = event if event is not None else os.environ.get("GITHUB_EVENT_NAME", "")
    if JITTER_MAX_S <= 0 or ev != "schedule":
        return
    s = random.randint(0, JITTER_MAX_S)
    log(f"jitter {s}s")
    time.sleep(s)


def jitter_minutes(base_hhmm: str, spread_min: int = 25) -> str:
    """'20:30' -> a random 'HH:MM' within +/- spread (WITA), for publishAt scheduling."""
    try:
        h, m = (int(x) for x in base_hhmm.split(":"))
    except Exception:
        return base_hhmm
    t = (h * 60 + m + random.randint(-spread_min, spread_min)) % 1440
    return f"{t // 60:02d}:{t % 60:02d}"


def recent_from_youtube(token: str, n: int = HISTORY_N) -> list[dict]:
    """Last n uploads of the channel behind `token` (title/description/tags). One-two API calls."""
    def get(url):
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    ch = get("https://www.googleapis.com/youtube/v3/channels?part=contentDetails&mine=true")
    up = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    pl = get(f"https://www.googleapis.com/youtube/v3/playlistItems?part=snippet&maxResults={n}&playlistId={up}")
    out = []
    for it in reversed(pl.get("items", [])):
        sn = it["snippet"]
        t, d = sn.get("title", ""), sn.get("description", "")
        out.append({"id": sn["resourceId"]["videoId"], "title": t, "desc": d, "tags": [],
                    "kind": "short" if ("#shorts" in t.lower() or "#shorts" in d.lower()) else "long"})
    return out

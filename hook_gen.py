"""Curiosity-gap hooks and short CTAs for Rahasia Dunia Shorts and long-form.

Hooks are generated per fact by an LLM (Gemini, then Groq, then OpenRouter)
and fall back to templates built only from the fact itself. Never invent
numbers or claims that are not in the source. Style rotation is stored in
hook_history.json.
"""
from __future__ import annotations

import json
import os
import random
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
HISTORY_PATH = BASE / "hook_history.json"
HISTORY_LIMIT = 24

STYLES = ("nggak_tahu", "ilmuwan", "question", "number")

# Only distinctive quantities — bare words like "satu" appear in normal
# Indonesian and must not trigger a "shocking number" hook on their own.
_NUM_WORD_RE = re.compile(
    r"(?i)(?:\d+(?:[.,]\d+)?|"
    r"\bseper(?:lima|tiga|empat)\b|\bsetengah\b|"
    r"\b(?:satu|dua|tiga|empat|lima|enam|tujuh|delapan|sembilan|sepuluh|sebelas)"
    r"\s+(?:persen|sendok|meter|kilometer|km|tahun|hari|detik|jam|juta|miliar|ribu|kg)\b|"
    r"\b(?:ratusan|ribuan|jutaan|miliaran|triliunan)\b|"
    r"\b\d+\s*(?:%|persen)\b)"
)
_STOP = {
    "yang", "dan", "atau", "di", "ke", "dari", "ini", "itu", "ada", "adalah",
    "dengan", "untuk", "pada", "atau", "karena", "kalau", "kalo", "kamu",
    "kita", "mereka", "bisa", "tidak", "nggak", "gak", "sudah", "akan",
    "dalam", "juga", "lebih", "hanya", "saat", "oleh", "seperti", "agar",
    "para", "the", "of", "a", "an", "to", "in", "on", "is", "are", "yang",
    "pun", "nya", "lah", "kah", "punya", "bukan", "jadi", "serta", "namun",
    "tapi", "lalu", "kemudian", "setelah", "sebelum", "masih", "telah",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def word_count(text: str) -> int:
    return len([w for w in re.split(r"\s+", (text or "").strip()) if w])


def normalize(text: str) -> str:
    t = (text or "").replace("...", "…").strip()
    t = re.sub(r"\s+", " ", t)
    return t


# Never use clickbait "don't skip" hooks — owner asked these removed 27 Nov 2026.
_SKIP_HOOK_RE = re.compile(
    r"(?i)\b(?:"
    r"jangan\s+skip|jangan\s+di-?skip|jangan\s+dilewati|"
    r"jangan\s+lewati(?:n)?|jangan\s+dilewatin|"
    r"don't\s+skip|do\s+not\s+skip|dont\s+skip|"
    r"do\s+not\s+swipe\s+away"
    r")\b"
)


def contains_skip_hook(text: str) -> bool:
    """True if the hook uses 'jangan skip' / 'don't skip' phrasing."""
    return bool(_SKIP_HOOK_RE.search(text or ""))


def fact_source_text(fact: dict, extra: str = "") -> str:
    parts = [
        str(fact.get("hook") or ""),
        str(fact.get("script") or ""),
        str(fact.get("title") or ""),
        str(fact.get("intro") or ""),
        extra or "",
    ]
    items = fact.get("items") or []
    if isinstance(items, list):
        for it in items[:3]:
            if isinstance(it, dict):
                parts.append(str(it.get("title") or ""))
                parts.append(str(it.get("script") or "")[:400])
    return normalize(" ".join(p for p in parts if p))


def extract_numbers(text: str) -> list[str]:
    found = _NUM_WORD_RE.findall(text or "")
    out: list[str] = []
    seen: set[str] = set()
    for n in found:
        key = n.lower()
        if key not in seen:
            seen.add(key)
            out.append(n)
    return out


def content_tokens(text: str) -> set[str]:
    toks = re.findall(r"[A-Za-zÀ-ÿ0-9]+", (text or "").lower())
    return {t for t in toks if len(t) >= 4 and t not in _STOP}


_FILLERS = {
    "hanya", "sekitar", "kira-kira", "ternyata", "adalah", "tersebut",
    "pun", "sih", "dong", "sebuah", "suatu", "memang",
}
_DANGLING = {
    "dari", "yang", "dan", "untuk", "dengan", "atau", "pada", "ke", "di",
    "oleh", "karena", "saat", "tapi", "tetapi", "hanya", "sekitar",
    "adalah", "agar", "supaya", "serta", "lalu",
}


def _clean_screen_line(text: str) -> str:
    text = normalize(text)
    text = text.replace("…", " ").replace("...", " ")
    text = re.sub(r"\s+", " ", text).strip(" ,;:")
    return text


def compact_phrase(text: str) -> str:
    """Drop filler words so a shorter on-screen hook stays a complete phrase."""
    text = _clean_screen_line(text)
    if not text:
        return ""
    kept = [w for w in text.split() if w.lower().strip(".,;:!?") not in _FILLERS]
    if len(kept) < 3:
        return text
    return " ".join(kept)


_UNITS = {
    "persen", "percent", "kg", "km", "meter", "detik", "tahun", "hari",
    "jam", "orang", "kali", "derajat", "juta", "ribu", "miliar", "gram",
}


def _looks_number_word(w: str) -> bool:
    token = w.lower().strip(".,;:!?")
    if token.isdigit() or re.fullmatch(r"\d+([.,]\d+)?", token):
        return True
    return token in {
        "nol", "satu", "dua", "tiga", "empat", "lima", "enam", "tujuh",
        "delapan", "sembilan", "sepuluh", "sebelas", "seratus", "seribu",
        "seperlima", "sepertiga", "setengah",
    }


def _pack_lines(words: list[str], max_lines: int, max_chars: int) -> list[str]:
    lines: list[str] = []
    buf = ""
    for w in words:
        trial = (buf + " " + w).strip()
        if buf and len(trial) > max_chars and len(lines) < max_lines - 1:
            parts = buf.split()
            # Keep "dua persen" together instead of ending a line mid-measure.
            if (
                parts
                and _looks_number_word(parts[-1])
                and w.lower().strip(".,;:!?") in _UNITS
                and len(parts) > 1
            ):
                lines.append(" ".join(parts[:-1]))
                buf = parts[-1] + " " + w
            else:
                lines.append(buf)
                buf = w
        else:
            buf = trial
    if buf:
        lines.append(buf)
    return lines


def _drop_dangling(lines: list[str]) -> list[str]:
    if not lines:
        return lines
    last = lines[-1].split()
    while last and last[-1].lower().strip(".,;:!?") in _DANGLING:
        last.pop()
    if last:
        lines[-1] = " ".join(last)
    elif len(lines) > 1:
        lines = lines[:-1]
    return lines


def _rebalance_dangling(lines: list[str]) -> list[str]:
    """Move a trailing preposition onto the next line so no line ends mid-phrase."""
    lines = [ln for ln in lines if ln.strip()]
    if len(lines) >= 2 and len(lines[-1].split()) == 1:
        prev = lines[-2].split()
        if len(prev) >= 2:
            moved = prev.pop()
            lines[-2] = " ".join(prev)
            lines[-1] = (moved + " " + lines[-1]).strip()
    for i in range(len(lines) - 1):
        words = lines[i].split()
        if len(words) >= 2 and words[-1].lower().strip(".,;:!?") in _DANGLING:
            moved = words.pop()
            lines[i] = " ".join(words)
            lines[i + 1] = (moved + " " + lines[i + 1]).strip()
    return _drop_dangling(lines)


def wrap_screen(text: str, max_lines: int = 3, max_chars: int = 24) -> str:
    """Pack hook text into up to three complete lines. Never mid-phrase ellipsis."""
    text = normalize(text).replace("\n", " ")
    if not text:
        return ""

    def _fits(lines: list[str]) -> bool:
        return bool(lines) and len(lines) <= max_lines and all(
            len(ln) <= max_chars + 6 for ln in lines
        )

    raw = text
    text = _clean_screen_line(text)
    candidates = [text, compact_phrase(raw)]
    for pat in (r"…", r"\.\.\.", r",\s*tetapi\b", r",\s*tapi\b", r"\s+tetapi\s+", r"\s+tapi\s+", r":\s+"):
        parts = re.split(pat, normalize(raw), maxsplit=1, flags=re.I)
        if len(parts) == 2 and word_count(parts[0]) >= 4:
            candidates.append(_clean_screen_line(parts[0]))
    for cand in candidates:
        words = compact_phrase(cand).split() if cand else []
        if not words:
            continue
        lines = _rebalance_dangling(_pack_lines(words, max_lines, max_chars))
        if _fits(lines):
            return "\n".join(lines)
    # Last resort: keep complete words that fit, drop a dangling preposition.
    lines = _rebalance_dangling(_pack_lines(compact_phrase(raw).split(), max_lines, max_chars)[:max_lines])
    return "\n".join(_clean_screen_line(ln) for ln in lines if ln.strip())


def load_history(path: Path | None = None) -> list[dict]:
    p = path or HISTORY_PATH
    if not p.is_file():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if isinstance(data, dict):
        rows = data.get("hooks") or []
    elif isinstance(data, list):
        rows = data
    else:
        rows = []
    return [r for r in rows if isinstance(r, dict)]


def save_history(rows: list[dict], path: Path | None = None) -> None:
    p = path or HISTORY_PATH
    keep = rows[-HISTORY_LIMIT:]
    payload = {"hooks": keep}
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def recent_styles(history: list[dict], n: int = 4) -> list[str]:
    out: list[str] = []
    for row in reversed(history):
        s = str(row.get("style") or "")
        if s:
            out.append(s)
        if len(out) >= n:
            break
    return out


def pick_style(fact: dict, history: list[dict] | None = None) -> str:
    history = history if history is not None else load_history()
    recent = recent_styles(history)
    source = fact_source_text(fact)
    has_number = bool(extract_numbers(source))
    ranked = list(STYLES)
    random.shuffle(ranked)
    # Prefer a style that was not just used, and skip "number" if no number.
    def ok(style: str) -> bool:
        if style == "number" and not has_number:
            return False
        return style not in recent[:3]

    for style in ranked:
        if ok(style):
            return style
    for style in STYLES:
        if style != "number" or has_number:
            if style not in recent[:1]:
                return style
    return "question" if not has_number else "number"


def _core_claim(fact: dict) -> str:
    hook = normalize(str(fact.get("hook") or ""))
    script = normalize(str(fact.get("script") or ""))
    intro = normalize(str(fact.get("intro") or ""))
    title = normalize(str(fact.get("title") or ""))
    raw = hook or intro or title
    if not raw:
        m = re.split(r"(?<=[.!?…])\s+", script)
        raw = m[0] if m else script
    raw = raw.rstrip(" .")
    # Keep a short, concrete clause. Never mid-phrase ellipsis.
    words = raw.split()
    if len(words) > 16:
        raw = " ".join(words[:16]).rstrip(" ,;:")
    return raw


def _number_phrase(fact: dict) -> str | None:
    source = fact_source_text(fact)
    # Prefer a sentence that actually contains a number.
    sentences = re.split(r"(?<=[.!?…])\s+", source)
    for sent in sentences:
        if extract_numbers(sent) and 4 <= word_count(sent) <= 28:
            words = sent.split()
            if len(words) > 16:
                sent = " ".join(words[:16]).rstrip(" ,;:")
            return sent.rstrip(" .")
    nums = extract_numbers(source)
    if not nums:
        return None
    core = _core_claim(fact)
    return f"{core} — {nums[0]}"


def fallback_comment_prompt(fact: dict) -> str:
    editorial_prompt = normalize(str(fact.get("comment_prompt") or ""))
    if editorial_prompt:
        return editorial_prompt
    source = fact_source_text(fact).lower()
    if any(w in source for w in ("percaya", "mitos", "dikira", "ternyata")):
        return "Kamu percaya nggak? Tulis di komentar!"
    if any(w in source for w in ("lebih", "terbesar", "tertinggi", "paling")):
        return "Menurutmu fakta ini wajar, atau justru aneh? Komen di bawah!"
    if extract_numbers(source):
        return "Angka ini bikin kaget nggak? Tulis di komentar!"
    return "Kamu sudah tahu ini? Tulis di komentar!"


def fallback_hook(fact: dict, style: str | None = None) -> dict:
    """Build a curiosity hook strictly from the fact text."""
    style = style or pick_style(fact)
    core = _core_claim(fact)
    core_l = core[0].lower() + core[1:] if core and core[0].isupper() and (len(core) < 2 or not core[1].isupper()) else core
    number_phrase = _number_phrase(fact)

    if style == "number" and not number_phrase:
        style = "question"

    spoken = ""
    if style == "nggak_tahu":
        spoken = f"Kamu pasti nggak tahu, {core_l}."
    elif style == "ilmuwan":
        spoken = f"Ilmuwan sampai bingung soal ini: {core_l}."
    elif style == "question":
        base = core.rstrip(" .?!")
        if base.endswith("?"):
            spoken = base if base[0].isupper() else base[0].upper() + base[1:]
            if not spoken.endswith("?"):
                spoken += "?"
        else:
            spoken = f"Tahukah kamu, {core_l.rstrip(' .?!')}?"
    elif style == "number":
        spoken = f"Angkanya bikin merinding: {number_phrase}."
    else:
        spoken = f"Kamu pasti nggak tahu, {core_l}."
        style = "nggak_tahu"

    spoken = normalize(spoken)
    if word_count(spoken) > 22:
        words = spoken.split()
        spoken = " ".join(words[:22]).rstrip(" ,;:") + ("?" if style == "question" else ".")
    screen = _screen_from_spoken(spoken, style, fact)
    return {
        "style": style,
        "spoken": spoken,
        "screen": screen,
        "comment_prompt": fallback_comment_prompt(fact),
        "source": "fallback",
    }


def _screen_from_spoken(spoken: str, style: str, fact: dict) -> str:
    """Shorter complete on-screen hook; the full line stays spoken."""
    spoken_n = normalize(spoken).rstrip(" .")
    core = compact_phrase(_core_claim(fact))
    prefix = ""
    body = spoken_n
    if style == "nggak_tahu":
        prefix = "Kamu pasti nggak tahu"
        body = compact_phrase(re.sub(r"(?i)^kamu pasti nggak tahu,?\s*", "", spoken_n)) or core
    elif style == "ilmuwan":
        prefix = "Ilmuwan sampai bingung"
        body = compact_phrase(re.sub(r"(?i)^ilmuwan sampai bingung( soal ini)?:?\s*", "", spoken_n)) or core
    elif style == "question":
        body = compact_phrase(spoken_n)
    elif style == "number":
        body = compact_phrase(_number_phrase(fact) or spoken_n)
    else:
        body = compact_phrase(spoken_n)
    if prefix:
        rest = wrap_screen(body, max_lines=2, max_chars=24)
        lines = [_clean_screen_line(prefix)] + [_clean_screen_line(ln) for ln in rest.splitlines() if ln.strip()]
        return "\n".join(ln for ln in lines[:3] if ln)
    return wrap_screen(body, max_lines=3, max_chars=24)


def hook_is_faithful(hook: dict, fact: dict) -> bool:
    spoken = normalize(str(hook.get("spoken") or ""))
    screen = normalize(str(hook.get("screen") or "").replace("\n", " "))
    if not spoken or not screen:
        return False
    if contains_skip_hook(spoken) or contains_skip_hook(screen):
        return False
    if word_count(spoken) < 5 or word_count(spoken) > 24:
        return False
    screen_lines = [ln for ln in str(hook.get("screen") or "").splitlines() if ln.strip()]
    if not screen_lines or len(screen_lines) > 3:
        return False
    source = fact_source_text(fact)
    # Any number used in the hook must already appear in the fact.
    for blob in (spoken, screen):
        for num in extract_numbers(blob):
            if num.lower() not in source.lower():
                return False
    tokens = content_tokens(spoken) | content_tokens(screen)
    if tokens and not (tokens & content_tokens(source)):
        # Allow style-only wrappers when the core claim is very short, but
        # still require at least one overlapping stem from the original hook.
        origin = content_tokens(str(fact.get("hook") or "")) | content_tokens(str(fact.get("title") or ""))
        if not (tokens & origin):
            return False
    # No crude clickbait that promises something the fact does not mention.
    banned = ("gratis", "klik link", "giveaway", "100%", "dijamin")
    low = (spoken + " " + screen).lower()
    if any(b in low for b in banned):
        return False
    return True


def _looks_like_repeat(hook: dict, history: list[dict]) -> bool:
    spoken = normalize(str(hook.get("spoken") or "")).lower()
    for row in history[-8:]:
        prev = normalize(str(row.get("spoken") or "")).lower()
        if prev and prev == spoken:
            return True
    return False


def _parse_llm_json(text: str) -> dict | None:
    raw = (text or "").strip()
    if not raw:
        return None
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I | re.S).strip()
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(raw[start : end + 1])
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    return data


def _llm_prompt(fact: dict, style: str, recent: list[str]) -> str:
    source = fact_source_text(fact)
    # Keep the prompt compact so fallback providers stay cheap.
    return (
        "Buat hook singkat bahasa Indonesia untuk video Shorts fakta dunia.\n"
        "Gaya yang diminta: "
        f"{style}.\n"
        "Aturan:\n"
        "- 1 kalimat lisan (8-16 kata) yang bikin penasaran, tanpa berbohong.\n"
        "- Sebutkan objek atau kejadian yang dibahas dan apa yang akan penonton pahami.\n"
        "- Hook HARUS sesuai fakta di bawah. Jangan menambah angka, nama, atau klaim baru.\n"
        "- JANGAN pernah memakai frasa 'jangan skip', 'don't skip', 'jangan dilewati', "
        "atau ajakan supaya penonton tidak melewati videonya.\n"
        "- Teks layar maksimal 2 baris, pendek, huruf bisa kapital, tanpa emoji.\n"
        "- Jangan mengulang template yang baru dipakai: "
        f"{', '.join(recent) or '(belum ada)'}.\n"
        "- Jika mengajak komentar, tanyakan satu pengamatan konkret dari topik ini.\n"
        "- Jawaban HANYA JSON: "
        '{"style":"","spoken":"","screen":"","comment_prompt":""}\n\n'
        f"Gaya referensi: nggak_tahu = 'Kamu pasti nggak tahu...'; "
        "ilmuwan = 'Ilmuwan sampai bingung...'; "
        "question = pertanyaan; number = menonjolkan angka yang memang ada di fakta. "
        "Tidak ada gaya jangan-skip.\n\n"
        f"FAKTA:\n{source[:1200]}"
    )


def _http_json(url: str, payload: dict, headers: dict, timeout: int = 12) -> dict:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        # Do not include response body; it may echo request metadata.
        raise RuntimeError(f"LLM HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError("LLM network error") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("LLM returned non-JSON") from exc
    if not isinstance(data, dict):
        raise RuntimeError("LLM returned unexpected payload")
    return data


def _env_key(*names: str) -> str:
    for name in names:
        val = (os.environ.get(name) or "").strip()
        if val:
            return val
    return ""


def _gemini_complete(prompt: str) -> str:
    key = _env_key(*[k.strip() for k in os.environ.get("KEY_POOL", "").split(",") if k.strip()],
                   "GEMINI_API_KEY", *[f"GEMINI_API_KEY_{i}" for i in range(2, 13)])
    if not key:
        raise RuntimeError("no gemini key")
    models = [
        os.environ.get("HOOK_GEMINI_MODEL") or "gemini-3.5-flash-lite",
        "gemini-3.8-flash",
    ]
    last = "gemini failed"
    for model in models:
        model = (model or "").strip()
        if not model:
            continue
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent?key={key}"
        )
        payload = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.8, "maxOutputTokens": 256},
        }
        headers = {"Content-Type": "application/json"}
        try:
            data = _http_json(url, payload, headers)
        except RuntimeError as exc:
            last = str(exc)
            continue
        cands = data.get("candidates") or []
        parts: list[str] = []
        if cands and isinstance(cands[0], dict):
            content = cands[0].get("content") or {}
            for part in content.get("parts") or []:
                if isinstance(part, dict) and part.get("text"):
                    parts.append(str(part["text"]))
        text = "\n".join(parts).strip()
        if text:
            return text
        last = "empty gemini text"
    raise RuntimeError(last)


def _openai_compat_complete(prompt: str, env_name: str, base: str, models_env: str, default_models: str) -> str:
    key = _env_key(env_name)
    if not key:
        raise RuntimeError(f"no {env_name}")
    models = [m.strip() for m in (os.environ.get(models_env) or default_models).split(",") if m.strip()]
    last = "compat failed"
    for model in models:
        url = base.rstrip("/") + "/chat/completions"
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": "Kamu penulis hook Shorts. Jawab JSON saja."},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.8,
            "max_tokens": 256,
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
        }
        try:
            data = _http_json(url, payload, headers)
        except RuntimeError as exc:
            last = str(exc)
            continue
        choices = data.get("choices") or []
        if choices and isinstance(choices[0], dict):
            msg = choices[0].get("message") or {}
            text = str(msg.get("content") or "").strip()
            if text:
                return text
        last = "empty compat text"
    raise RuntimeError(last)


def llm_hook_text(prompt: str) -> str:
    """Try Gemini, then Groq, then OpenRouter. Never logs secrets."""
    errors: list[str] = []
    try:
        return _gemini_complete(prompt)
    except RuntimeError as exc:
        errors.append(f"gemini:{exc}")
    try:
        return _openai_compat_complete(
            prompt,
            "GROQ_API_KEY",
            "https://api.groq.com/openai/v1",
            "GROQ_MODELS",
            "openai/gpt-oss-120b,llama-3.3-70b-versatile,openai/gpt-oss-20b",
        )
    except RuntimeError as exc:
        errors.append(f"groq:{exc}")
    try:
        return _openai_compat_complete(
            prompt,
            "OPENROUTER_API_KEY",
            "https://openrouter.ai/api/v1",
            "OPENROUTER_MODELS",
            "meta-llama/llama-3.3-70b-instruct:free,google/gemini-2.0-flash-exp:free",
        )
    except RuntimeError as exc:
        errors.append(f"openrouter:{exc}")
    raise RuntimeError("all LLM providers failed: " + "; ".join(errors))


def generate_hook(
    fact: dict,
    *,
    history_path: Path | None = None,
    use_llm: bool = True,
    record: bool = True,
) -> dict:
    """Return spoken/screen hook + comment prompt. Always succeeds via fallback."""
    history = load_history(history_path)
    style = pick_style(fact, history)
    hook: dict | None = None
    if use_llm:
        try:
            raw = llm_hook_text(_llm_prompt(fact, style, recent_styles(history)))
            data = _parse_llm_json(raw) or {}
            cand = {
                "style": str(data.get("style") or style).strip() or style,
                "spoken": normalize(str(data.get("spoken") or "")),
                "screen": str(data.get("screen") or "").strip(),
                "comment_prompt": normalize(str(data.get("comment_prompt") or "")),
                "source": "llm",
            }
            if cand["screen"] and "\n" not in cand["screen"]:
                cand["screen"] = wrap_screen(cand["screen"])
            if not cand["comment_prompt"]:
                cand["comment_prompt"] = fallback_comment_prompt(fact)
            if hook_is_faithful(cand, fact) and not _looks_like_repeat(cand, history):
                hook = cand
        except (RuntimeError, TimeoutError, OSError):
            hook = None
    if hook is None:
        # Try a couple of fallback styles if the first is a recent repeat.
        tried: set[str] = set()
        for cand_style in (style, *STYLES):
            if cand_style in tried:
                continue
            tried.add(cand_style)
            cand = fallback_hook(fact, cand_style)
            if hook_is_faithful(cand, fact) and not _looks_like_repeat(cand, history):
                hook = cand
                break
        if hook is None:
            hook = fallback_hook(fact, style)
    hook["fact_id"] = fact.get("id") or fact.get("topic_id") or ""
    hook["screen"] = hook.get("screen") or wrap_screen(hook["spoken"])
    hook["spoken"] = normalize(hook["spoken"])
    hook["comment_prompt"] = normalize(hook.get("comment_prompt") or fallback_comment_prompt(fact))
    if record:
        history.append({
            "id": hook.get("fact_id"),
            "style": hook.get("style"),
            "spoken": hook.get("spoken"),
            "screen": hook.get("screen"),
            "source": hook.get("source"),
            "at": _now_iso(),
        })
        save_history(history, history_path)
    return hook


def spoken_cta(platform: str, hook: dict) -> str:
    """Short end CTA for social posts. YouTube has no spoken subscribe/like/komen CTA."""
    if platform == "youtube":
        return ""
    return "Kalau kamu penasaran, follow, like, dan komen."


def opening_cta(platform: str = "youtube") -> str:
    """Optional mid-intro CTA. YouTube long-form has none."""
    if platform == "youtube":
        return ""
    return "Sebelum lanjut, follow, like, dan komen kalau kamu penasaran."


def ending_cta(platform: str, hook: dict) -> str:
    if platform == "youtube":
        return ""
    prompt = normalize(str((hook or {}).get("comment_prompt") or "Tulis pendapatmu di komentar!"))
    lead = "Kalau kamu suka, follow, like, dan komen."
    if word_count(lead) + word_count(prompt) <= 24:
        return f"{lead} {prompt}"
    return lead


def caption_block(
    hook_line: str,
    theme_tags: str,
    *,
    platform: str,
    comment_prompt: str = "",
) -> str:
    line = normalize(hook_line) or "Rahasia Dunia"
    tags = (theme_tags or "#RahasiaDunia").strip()
    if platform == "youtube":
        # No subscribe / like / komen CTA on YouTube descriptions.
        mid = ""
    else:
        prompt = normalize(comment_prompt)
        mid = f"Follow, like, dan komen. {prompt}".strip()
    parts = [line]
    if mid:
        parts.append(mid)
    parts.append(tags)
    parts.append("Video: Pixabay\nMusik: FreePD (CC0)")
    return "\n\n".join(parts)


def sticker_label(platform: str) -> str:
    if platform == "youtube":
        return ""
    return "FOLLOW  &  LIKE"

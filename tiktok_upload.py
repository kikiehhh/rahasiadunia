#!/usr/bin/env python3
"""Optional TikTok Content Posting API (direct post).

Skipped unless TIKTOK_ENABLED is on and TIKTOK_* credentials exist.
A failure here must never break a Facebook or YouTube post.

Unaudited apps may only post SELF_ONLY to a private TikTok account
(up to 5 users / 24 hours). Public posts require a passed audit and
TIKTOK_AUDITED=1.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
CREATOR_URL = "https://open.tiktokapis.com/v2/post/publish/creator_info/query/"
DIRECT_INIT_URL = "https://open.tiktokapis.com/v2/post/publish/video/init/"
STATUS_URL = "https://open.tiktokapis.com/v2/post/publish/status/fetch/"
UA = "fbreels-poster-tt/1.0"

PUBLIC_LEVELS = {
    "PUBLIC_TO_EVERYONE",
    "MUTUAL_FOLLOW_FRIENDS",
    "FOLLOWER_OF_CREATOR",
}
ALLOWED_LEVELS = PUBLIC_LEVELS | {"SELF_ONLY"}

log = None  # optional hook from post_one
register_secret = None


def _log(level: str, msg: str) -> None:
    if log:
        log(level, msg)
    else:
        print(f"[{level}] {msg}", flush=True)


def _register(v: str | None) -> None:
    if v and register_secret:
        register_secret(v)


def _truthy(name: str) -> bool:
    return (os.environ.get(name) or "").strip().lower() in {"1", "true", "yes", "on"}


def _secrets_dir() -> Path:
    return Path(__file__).resolve().parent / "secrets"


def tiktok_enabled() -> bool:
    return _truthy("TIKTOK_ENABLED")


def tiktok_audited() -> bool:
    return _truthy("TIKTOK_AUDITED")


def requested_privacy() -> str:
    raw = (os.environ.get("TIKTOK_PRIVACY") or "").strip().upper()
    if not raw:
        return "SELF_ONLY"
    return raw


def load_tiktok_credentials() -> dict | None:
    key = (os.environ.get("TIKTOK_CLIENT_KEY") or os.environ.get("TIKTOK_CLIENT_ID") or "").strip()
    secret = (os.environ.get("TIKTOK_CLIENT_SECRET") or "").strip()
    refresh = (os.environ.get("TIKTOK_REFRESH_TOKEN") or "").strip()
    base = _secrets_dir()
    for name in ("tiktok_token.json", "tiktok_client.json"):
        path = base / name
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        key = key or str(data.get("client_key") or data.get("client_id") or "").strip()
        secret = secret or str(data.get("client_secret") or "").strip()
        refresh = refresh or str(data.get("refresh_token") or "").strip()
    _register(key)
    _register(secret)
    _register(refresh)
    if not (key and secret and refresh):
        return None
    return {"client_key": key, "client_secret": secret, "refresh_token": refresh}


MISSING = (
    "TikTok dilewati: TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET, dan "
    "TIKTOK_REFRESH_TOKEN belum diisi."
)
DISABLED = (
    "TikTok dilewati: TIKTOK_ENABLED belum diaktifkan "
    "(set variabel repositori TIKTOK_ENABLED=1 setelah OAuth selesai)."
)


def _curl_json(args: list[str], timeout: int) -> dict:
    proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        data = {"error": {"code": "invalid_json", "message": (proc.stdout or proc.stderr or "")[:200]}}
    if not isinstance(data, dict):
        return {"error": {"code": "invalid_json", "message": "unexpected response"}}
    return data


def _error_text(payload: dict) -> str:
    err = payload.get("error")
    if isinstance(err, dict):
        return str(err.get("message") or err.get("code") or err)
    if err:
        return str(err)
    return str(payload.get("error_description") or payload.get("message") or payload)[:240]


def _inner(payload: dict) -> dict:
    data = payload.get("data")
    return data if isinstance(data, dict) else payload


def refresh_access_token(creds: dict, work: Path) -> tuple[str | None, dict]:
    body = work / "tok.txt"
    form = (
        "client_key={}&client_secret={}&grant_type=refresh_token&refresh_token={}"
        .format(creds["client_key"], creds["client_secret"], creds["refresh_token"])
    )
    body.write_text(form, encoding="utf-8")
    body.chmod(0o600)
    data = _curl_json(
        [
            "curl", "-sS", "-A", UA, "-X", "POST", TOKEN_URL,
            "-H", "Content-Type: application/x-www-form-urlencoded",
            "--data-binary", f"@{body}",
        ],
        timeout=45,
    )
    inner = _inner(data)
    access = str(inner.get("access_token") or data.get("access_token") or "")
    _register(access)
    new_refresh = str(inner.get("refresh_token") or data.get("refresh_token") or "")
    if new_refresh and new_refresh != creds["refresh_token"]:
        _register(new_refresh)
        creds["refresh_token"] = new_refresh
        _persist_rotated_refresh(creds, new_refresh)
    if not access:
        return None, data
    return access, data


def _persist_rotated_refresh(creds: dict, new_refresh: str) -> None:
    path = _secrets_dir() / "tiktok_token.json"
    try:
        existing: dict = {}
        if path.is_file():
            existing = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(existing, dict):
                existing = {}
        existing["refresh_token"] = new_refresh
        existing.setdefault("client_key", creds.get("client_key"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
        path.chmod(0o600)
        _log("INFO", "TikTok refresh token rotated and saved locally; update the GitHub secret if this ran in Actions.")
    except (OSError, json.JSONDecodeError):
        _log("WARN", "TikTok refresh token rotated but could not be saved locally.")


def query_creator(access: str, work: Path) -> dict:
    auth = work / "creator.hdr"
    auth.write_text(
        f"Authorization: Bearer {access}\nContent-Type: application/json; charset=UTF-8\n",
        encoding="utf-8",
    )
    auth.chmod(0o600)
    return _curl_json(
        [
            "curl", "-sS", "-A", UA, "-X", "POST", CREATOR_URL,
            "-H", f"@{auth}",
            "--data-binary", "{}",
        ],
        timeout=45,
    )


def choose_privacy(creator: dict) -> tuple[str | None, str | None]:
    """Return (privacy_level, error). Default is unaudited SELF_ONLY."""
    wanted = requested_privacy()
    if wanted not in ALLOWED_LEVELS:
        return None, f"TIKTOK_PRIVACY tidak dikenali: {wanted}"
    if wanted in PUBLIC_LEVELS and not tiktok_audited():
        return None, (
            "Unggahan publik TikTok ditahan: aplikasi masih unaudited. "
            "Pakai SELF_ONLY (akun TikTok harus private) atau set TIKTOK_AUDITED=1 setelah lolos audit."
        )
    options = creator.get("privacy_level_options") or []
    if not isinstance(options, list):
        options = []
    options = [str(x) for x in options]
    if wanted not in options:
        if wanted == "SELF_ONLY":
            return None, (
                "Creator info tidak menawarkan SELF_ONLY. Untuk mode unaudited, "
                "ubah akun TikTok ke Private dulu, lalu coba lagi."
            )
        return None, (
            f"privacy_level {wanted} tidak ada di opsi akun ini ({', '.join(options) or 'kosong'})."
        )
    return wanted, None


def _ffprobe_duration_sec(video: Path) -> float | None:
    try:
        proc = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(video),
            ],
            capture_output=True, text=True, timeout=30,
        )
        return float((proc.stdout or "").strip())
    except (ValueError, OSError, subprocess.SubprocessError):
        return None


CHUNK_SIZE = 10 * 1024 * 1024  # TikTok: chunk 5-64MB; single chunk only for small files


def chunk_plan(size: int) -> tuple[int, int]:
    """(chunk_size, total_chunk_count) valid for TikTok FILE_UPLOAD init."""
    if size <= CHUNK_SIZE:
        return size, 1
    count = -(-size // CHUNK_SIZE)
    return CHUNK_SIZE, count


def init_direct_post(
    access: str,
    work: Path,
    video: Path,
    title: str,
    privacy: str,
    creator: dict,
) -> dict:
    size = video.stat().st_size
    disable_comment = bool(creator.get("comment_disabled"))
    disable_duet = bool(creator.get("duet_disabled"))
    disable_stitch = bool(creator.get("stitch_disabled"))
    init_payload = {
        "post_info": {
            "title": (title or "Rahasia Dunia")[:150],
            "privacy_level": privacy,
            "disable_duet": disable_duet,
            "disable_comment": disable_comment,
            "disable_stitch": disable_stitch,
            "brand_content_toggle": False,
            "brand_organic_toggle": False,
            "is_aigc": True,
        },
        "source_info": {
            "source": "FILE_UPLOAD",
            "video_size": size,
            "chunk_size": chunk_plan(size)[0],
            "total_chunk_count": chunk_plan(size)[1],
        },
    }
    init_file = work / "init.json"
    init_file.write_text(json.dumps(init_payload), encoding="utf-8")
    auth = work / "init.hdr"
    auth.write_text(
        f"Authorization: Bearer {access}\nContent-Type: application/json; charset=UTF-8\n",
        encoding="utf-8",
    )
    auth.chmod(0o600)
    return _curl_json(
        [
            "curl", "-sS", "-A", UA, "-X", "POST", DIRECT_INIT_URL,
            "-H", f"@{auth}",
            "--data-binary", f"@{init_file}",
        ],
        timeout=60,
    )


def upload_file(upload_url: str, video: Path) -> subprocess.CompletedProcess:
    """PUT the file in the same chunks declared at init (Content-Range each)."""
    size = video.stat().st_size
    chunk_size, count = chunk_plan(size)
    result = None
    with video.open("rb") as fh:
        for index in range(count):
            data = fh.read(chunk_size)
            if not data:
                break
            start = index * chunk_size
            end = start + len(data) - 1
            result = subprocess.run(
                [
                    "curl", "-sS", "-A", UA, "-X", "PUT", upload_url,
                    "-H", "Content-Type: video/mp4",
                    "-H", f"Content-Length: {len(data)}",
                    "-H", f"Content-Range: bytes {start}-{end}/{size}",
                    "--data-binary", "@-",
                ],
                input=data, capture_output=True, timeout=600,
            )
            if result.returncode != 0:
                return result
    return result


def fetch_status(access: str, work: Path, publish_id: str) -> dict:
    auth = work / "status.hdr"
    auth.write_text(
        f"Authorization: Bearer {access}\nContent-Type: application/json; charset=UTF-8\n",
        encoding="utf-8",
    )
    auth.chmod(0o600)
    body = work / "status.json"
    body.write_text(json.dumps({"publish_id": publish_id}), encoding="utf-8")
    return _curl_json(
        [
            "curl", "-sS", "-A", UA, "-X", "POST", STATUS_URL,
            "-H", f"@{auth}",
            "--data-binary", f"@{body}",
        ],
        timeout=45,
    )


def publish_tiktok(video: Path, title: str) -> dict:
    """Best-effort direct post. Always returns a result dict; never raises."""
    try:
        if not tiktok_enabled():
            _log("INFO", DISABLED)
            return {"ok": False, "skipped": True, "kind": "disabled", "error": DISABLED}
        creds = load_tiktok_credentials()
        if not creds:
            _log("INFO", MISSING)
            return {"ok": False, "skipped": True, "kind": "missing", "error": MISSING}
        if not video.is_file():
            return {"ok": False, "kind": "upload", "error": "File video TikTok tidak ada."}

        work = Path(tempfile.mkdtemp(prefix="tt_"))
        try:
            access, tok = refresh_access_token(creds, work)
            if not access:
                return {"ok": False, "kind": "auth", "error": f"Gagal refresh token TikTok: {_error_text(tok)}"}

            cdata = query_creator(access, work)
            creator = _inner(cdata)
            cerr = cdata.get("error") if isinstance(cdata.get("error"), dict) else {}
            if cerr.get("code") and cerr.get("code") != "ok":
                return {"ok": False, "kind": "upload", "error": f"Gagal query creator TikTok: {_error_text(cdata)}"}
            if creator.get("cannot_post") or creator.get("privacy_level_options") is None and not creator:
                return {"ok": False, "kind": "upload", "error": f"Creator TikTok tidak bisa posting: {_error_text(cdata)}"}
            if creator.get("cannot_post"):
                return {
                    "ok": False,
                    "kind": "upload",
                    "error": "Akun TikTok tidak bisa posting saat ini (kuota atau larangan). Coba lagi nanti.",
                }

            duration = _ffprobe_duration_sec(video)
            max_sec = creator.get("max_video_post_duration_sec")
            try:
                max_sec_f = float(max_sec) if max_sec is not None else None
            except (TypeError, ValueError):
                max_sec_f = None
            if duration is not None and max_sec_f is not None and duration > max_sec_f + 0.5:
                return {
                    "ok": False,
                    "kind": "upload",
                    "error": f"Video {duration:.0f}s melebihi batas akun TikTok ({max_sec_f:.0f}s).",
                }

            privacy, perr = choose_privacy(creator)
            if perr or not privacy:
                return {"ok": False, "kind": "upload", "error": perr or "privacy error"}

            nick = str(creator.get("creator_nickname") or creator.get("creator_username") or "?")
            _log("INFO", f"TikTok posting as {nick} privacy={privacy} audited={int(tiktok_audited())}")

            idata = init_direct_post(access, work, video, title, privacy, creator)
            d = _inner(idata)
            upload_url = str(d.get("upload_url") or "")
            publish_id = str(d.get("publish_id") or "")
            if not upload_url:
                err = _error_text(idata)
                return {
                    "ok": False,
                    "kind": "upload",
                    "error": f"Gagal init unggahan TikTok: {err}",
                    "privacy": privacy,
                }

            put = upload_file(upload_url, video)
            if put.returncode != 0:
                return {"ok": False, "kind": "upload", "error": "Gagal mengunggah berkas ke TikTok."}

            status = ""
            if publish_id:
                sdata = fetch_status(access, work, publish_id)
                status = str(_inner(sdata).get("status") or "")

            _log("INFO", f"TikTok upload finished publish_id={publish_id or '?'} status={status or '?'}")
            return {
                "ok": True,
                "publish_id": publish_id,
                "platform": "tiktok",
                "privacy": privacy,
                "status": status,
                "creator": nick,
            }
        finally:
            import shutil
            shutil.rmtree(work, ignore_errors=True)
    except Exception as exc:  # noqa: BLE001
        _log("WARN", f"TikTok skipped/failed: {type(exc).__name__}")
        return {"ok": False, "kind": "upload", "error": f"{type(exc).__name__}: {exc}"}

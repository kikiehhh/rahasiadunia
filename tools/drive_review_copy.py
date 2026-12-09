#!/usr/bin/env python3
"""Copy a finished video (and optional notes) to its riplexyz45 Drive review folder - ONLY for the owner to watch.

Owner rule t863u: this copy must NEVER block or gate production or upload. It always exits 0; any problem is a
::warning:: line in the log. A revision of the same file name REPLACES the old Drive file (no duplicates).

Env: LOKI_GDRIVE_CLIENT_ID / LOKI_GDRIVE_CLIENT_SECRET / LOKI_GDRIVE_REFRESH_TOKEN (riplexyz45 OAuth, secrets).
Usage: drive_review_copy.py --folder <folderId> FILE [FILE ...]
Folders (Loki Review): Pararel Story 1lgmWz40_Qx2g_0JT2tcohXvX7_A4Kaaz, Komplek Diamond (Home)
1qvejD4wh1gm0Kwic16IP3kVfqqShzHYi, Rahasia Dunia 1TIjWgI0MHtz3rGnpCJJHmVZJ9ko25QYL.
"""
from __future__ import annotations

import argparse
import mimetypes
import os
import sys
from pathlib import Path

DRIVE = "https://www.googleapis.com/drive/v3/files"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"


def warn(msg):
    print(f"::warning::Drive review copy: {msg}", flush=True)


def session():
    import requests
    p = {k: os.environ.get(f"LOKI_GDRIVE_{k.upper()}", "") for k in ("client_id", "client_secret", "refresh_token")}
    if not all(p.values()):
        return None, "LOKI_GDRIVE_* secrets belum diisi (salinan review dilewati)"
    r = requests.post("https://oauth2.googleapis.com/token", data={**p, "grant_type": "refresh_token"}, timeout=45)
    if not r.ok:
        return None, f"OAuth Drive gagal (HTTP {r.status_code})"
    tok = r.json()["access_token"]
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::add-mask::{tok}", flush=True)
    s = requests.Session()
    s.headers["Authorization"] = "Bearer " + tok
    return s, None


def copy(s, path: Path, folder: str):
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    q = f"'{folder}' in parents and trashed = false and name = '{path.name}'"
    r = s.get(DRIVE, params={"q": q, "fields": "files(id,name)", "supportsAllDrives": "true",
                             "includeItemsFromAllDrives": "true"}, timeout=60)
    r.raise_for_status()
    existing = r.json().get("files", [])
    if existing:   # revision: replace the old file content in place
        method, url, meta = "PATCH", f"{UPLOAD}/{existing[0]['id']}", {"mimeType": mime}
    else:
        method, url, meta = "POST", UPLOAD, {"name": path.name, "parents": [folder], "mimeType": mime,
                                             "appProperties": {"lokiReviewPackage": "v1"}}
    start = s.request(method, url, params={"uploadType": "resumable", "supportsAllDrives": "true", "fields": "id"},
                      json=meta, headers={"X-Upload-Content-Type": mime,
                                          "X-Upload-Content-Length": str(path.stat().st_size)}, timeout=60)
    start.raise_for_status()
    with path.open("rb") as f:
        up = s.put(start.headers["Location"], data=f, headers={"Content-Type": mime}, timeout=1800)
    up.raise_for_status()
    fid = up.json().get("id")
    print(f"Drive review: {'replaced' if existing else 'added'} {path.name} -> https://drive.google.com/file/d/{fid}/view")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--folder", required=True)
    ap.add_argument("files", nargs="*")
    a = ap.parse_args()
    files = [Path(f) for f in a.files if Path(f).is_file()]
    if not files:
        warn("tidak ada file video untuk disalin")
        return 0
    try:
        s, err = session()
        if err:
            warn(err)
            return 0
        for p in files:
            try:
                copy(s, p, a.folder)
            except Exception as e:  # noqa
                warn(f"{p.name}: {type(e).__name__}")
    except Exception as e:  # noqa
        warn(type(e).__name__)
    return 0


if __name__ == "__main__":
    sys.exit(main())

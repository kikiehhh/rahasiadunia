"""Kelola satu video YouTube atas perintah EKSPLISIT pemilik (dipanggil Loki v1 setelah konfirmasi 'ya hapus').

    python yt_manage.py --channel pararel --video VIDEO_ID --action delete|private|unlisted|public|info

Pengaman:
- video harus milik channel yang dipilih (snippet.channelId dicek sebelum aksi);
- tanpa video id / channel yang valid -> berhenti;
- token tidak pernah dicetak.
Token: YT_CLIENT_ID, YT_CLIENT_SECRET + refresh token per channel (Actions secrets).
Catatan: token Rosa hanya berizin upload/readonly; hapus/ubah privasi di Rosa bisa ditolak (403) -> lakukan manual di Studio.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

CHANNELS = {
    "rosa": ("UCKw7gffrMga3jMh8Z4GVZvg", "YT_REFRESH_TOKEN"),
    "pararel": ("UCsYXONkxl1DxkmvkLUdhmnA", "YT_HORROR_REFRESH_TOKEN"),
}
ACTIONS = ("info", "delete", "private", "unlisted", "public")
VID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def summary(text: str) -> None:
    print(text)
    p = os.environ.get("GITHUB_STEP_SUMMARY")
    if p:
        with open(p, "a") as f:
            f.write(text + "\n")


def http(method, url, tok=None, body=None, form=None):
    data, hdr = None, {}
    if tok:
        hdr["Authorization"] = "Bearer " + tok
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        hdr["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode()
        hdr["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdr, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"raw": raw[:300].decode("utf-8", "replace")}


def access_token(refresh_env: str) -> str:
    cid, sec, ref = (os.environ.get(k, "").strip() for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", refresh_env))
    if not (cid and sec and ref):
        raise SystemExit(f"secret {refresh_env} / YT_CLIENT_ID / YT_CLIENT_SECRET kosong")
    st, js = http("POST", "https://oauth2.googleapis.com/token",
                  form={"client_id": cid, "client_secret": sec, "refresh_token": ref, "grant_type": "refresh_token"})
    if st != 200 or not js.get("access_token"):
        raise SystemExit(f"gagal refresh token ({st}): {js.get('error', '?')}")
    return js["access_token"]


def err_reason(js) -> str:
    try:
        return js["error"]["errors"][0].get("reason") or js["error"].get("message", "")
    except Exception:
        return str(js)[:200]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--channel", required=True, choices=sorted(CHANNELS))
    ap.add_argument("--video", required=True)
    ap.add_argument("--action", required=True, choices=ACTIONS)
    a = ap.parse_args(argv)
    vid = a.video.strip()
    if not VID_RE.fullmatch(vid):
        raise SystemExit("video id tidak valid")
    cid, ref_env = CHANNELS[a.channel]
    tok = access_token(ref_env)
    st, js = http("GET", f"https://www.googleapis.com/youtube/v3/videos?part=snippet,status,contentDetails,processingDetails&id={vid}", tok)
    if st != 200:
        raise SystemExit(f"videos.list gagal ({st}): {err_reason(js)}")
    items = js.get("items") or []
    if not items and a.action == "info":
        st2, js2 = http("GET", "https://www.googleapis.com/youtube/v3/search?part=snippet&forMine=true&type=video&maxResults=8&order=date", tok)
        for r in (js2.get("items") or []):
            summary(f"  recent {r['id'].get('videoId')} {r['snippet'].get('publishedAt')} {r['snippet'].get('title')}")
    if not items:
        raise SystemExit(f"video {vid} tidak ditemukan (sudah dihapus / bukan milik akun ini)")
    it = items[0]
    sn, stt = it.get("snippet", {}), it.get("status", {})
    if sn.get("channelId") != cid:
        raise SystemExit(f"DITOLAK: video {vid} bukan milik channel {a.channel}")
    title = sn.get("title", "")
    link = f"https://youtu.be/{vid}"
    if a.action == "info":
        pd, cd = it.get("processingDetails", {}), it.get("contentDetails", {})
        summary(f"INFO {a.channel} {link} | {title} | privacy={stt.get('privacyStatus')} upload={stt.get('uploadStatus')} "
                f"rejection={stt.get('rejectionReason')} failure={stt.get('failureReason')} "
                f"processing={pd.get('processingStatus')} embeddable={stt.get('embeddable')} "
                f"region={cd.get('regionRestriction')} dur={cd.get('duration')} "
                f"synthetic={stt.get('containsSyntheticMedia')} madeForKids={stt.get('madeForKids')}")
        return 0
    if a.action == "delete":
        st, js = http("DELETE", f"https://www.googleapis.com/youtube/v3/videos?id={vid}", tok)
        if st not in (200, 204):
            raise SystemExit(f"hapus gagal ({st}): {err_reason(js)}")
        summary(f"RESULT=deleted channel={a.channel} video={vid} title={title}")
        return 0
    body = {"id": vid, "status": {"privacyStatus": a.action}}
    # keep fields YouTube would otherwise reset
    for k in ("selfDeclaredMadeForKids", "embeddable", "publicStatsViewable", "license"):
        if k in stt:
            body["status"][k] = stt[k]
    st, js = http("PUT", "https://www.googleapis.com/youtube/v3/videos?part=status", tok, body=body)
    if st != 200:
        raise SystemExit(f"ubah privasi gagal ({st}): {err_reason(js)}")
    summary(f"RESULT={a.action} channel={a.channel} video={vid} title={title}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

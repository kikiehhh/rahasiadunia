"""Statistik channel untuk Loki: subscriber, views, jam tonton (YPP 1000 sub / 4000 jam) per channel.

    python yt_stats.py --out stats.json

Hanya MEMBACA (channels.list, playlistItems.list, videos.list, dan YouTube Analytics kalau izin ada).
Jam tonton: pakai Analytics (asli) kalau token punya izin yt-analytics; kalau tidak, PERKIRAAN kasar dari views x durasi x 45%.
Token tidak pernah dicetak. Secrets: YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN / YT_HORROR_REFRESH_TOKEN.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys

import yt_manage as M  # http(), access_token(), CHANNELS

API = "https://www.googleapis.com/youtube/v3"
AVG_WATCH = 0.45


def dur_s(iso: str) -> int:
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not m:
        return 0
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


def one(name: str, cid: str, env: str) -> dict:
    out = {"id": cid, "ok": False}
    try:
        tok = M.access_token(env)
    except SystemExit as e:
        out["error"] = str(e)[:120]
        return out
    st, js = M.http("GET", f"{API}/channels?part=snippet,statistics,contentDetails&mine=true", tok)
    if st != 200 or not js.get("items"):
        out["error"] = f"channels.list {st}: {M.err_reason(js)[:100]}"
        return out
    ch = js["items"][0]
    out.update(ok=True, title=ch["snippet"].get("title"), handle=ch["snippet"].get("customUrl"),
               token_channel=ch["id"], match=(ch["id"] == cid))
    s = ch.get("statistics", {})
    out.update(subs=int(s.get("subscriberCount", 0)), subs_hidden=bool(s.get("hiddenSubscriberCount")),
               views=int(s.get("viewCount", 0)), videos=int(s.get("videoCount", 0)))
    uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    ids = []
    st, js = M.http("GET", f"{API}/playlistItems?part=contentDetails&maxResults=50&playlistId={uploads}", tok)
    if st == 200:
        ids = [i["contentDetails"]["videoId"] for i in js.get("items", [])]
    vids = []
    if ids:
        st, js = M.http("GET", f"{API}/videos?part=snippet,statistics,contentDetails,status&id={','.join(ids)}", tok)
        for v in (js.get("items", []) if st == 200 else []):
            sn, sx = v["snippet"], v.get("statistics", {})
            vids.append({"id": v["id"], "title": sn.get("title"), "published": sn.get("publishedAt"),
                         "views": int(sx.get("viewCount", 0)), "likes": int(sx.get("likeCount", 0)),
                         "comments": int(sx.get("commentCount", 0)), "dur": dur_s(v["contentDetails"].get("duration")),
                         "privacy": (v.get("status") or {}).get("privacyStatus")})
    vids.sort(key=lambda x: x["published"] or "", reverse=True)
    out["recent"] = vids[:12]
    cut = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ")
    est = sum(v["views"] * v["dur"] * AVG_WATCH for v in vids if (v["published"] or "") >= cut and v["privacy"] == "public") / 3600
    out["hours_365_est"] = round(est, 1)
    out["hours_source"] = "perkiraan"
    end = dt.date.today()
    st, js = M.http("GET", "https://youtubeanalytics.googleapis.com/v2/reports?ids=channel==MINE&metrics=estimatedMinutesWatched,views,subscribersGained"
                    f"&startDate={end - dt.timedelta(days=365)}&endDate={end}", tok)
    if st == 200 and js.get("rows"):
        out["hours_365"] = round(js["rows"][0][0] / 60, 1)
        out["hours_source"] = "analytics"
        out["subs_gained_365"] = js["rows"][0][2]
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="stats.json")
    a = ap.parse_args()
    res = {"generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "channels": {}}
    for name, (cid, env) in M.CHANNELS.items():
        res["channels"][name] = one(name, cid, env)
        c = res["channels"][name]
        print(name, "OK" if c["ok"] else "GAGAL " + c.get("error", ""), c.get("subs"), c.get("hours_source"))
    with open(a.out, "w") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())

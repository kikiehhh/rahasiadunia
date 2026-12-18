#!/usr/bin/env python3
"""Penjaga harian (pengganti cek pagi Loki). Jalan di GitHub Actions, tidak butuh box/Grok.

1. Baca RSS publik YouTube tiap channel (tanpa token) dan hitung video yang tayang 24 jam terakhir.
2. Kalau kurang dari target, jalankan ulang workflow upload-nya (semua workflow sudah idempoten:
   slot yang sudah terisi dilewati, jadi tidak ada dobel upload).
3. Cek workflow yang gagal terus 24 jam terakhir.
4. Tulis ringkasan ke satu GitHub Issue berlabel 'watchdog' (GitHub kirim email notifikasinya).
   Kalau semua normal, issue terbuka ditutup otomatis.
Tidak pernah mengubah video yang sudah tayang. Tidak mencetak rahasia."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

WITA = timezone(timedelta(hours=8))
REPO = os.environ.get("GITHUB_REPOSITORY", "kikiehhh/rahasiadunia")
DRY = os.environ.get("WATCHDOG_DRY", "") == "1"
LABEL = "watchdog"

CHANNELS = [
    # name, channel id, minimal video tayang per 24 jam, workflow yang dijalankan ulang
    ("Rosa / Rahasia Dunia", "UCKw7gffrMga3jMh8Z4GVZvg", 2, [
        ("post.yml", {"dry_run": "false"}),
        ("yt_long.yml", {"dry_run": "false"}),
    ]),
    # Pararel Story (Bayu Vlog / Nicol) is guarded by satpam.yml in kikiehhh/bayu-projek and kikiehhh/nicolas-projek.
]
WATCH_WORKFLOWS = ["post.yml", "yt_long.yml"]


def gh(*a: str, inp: str | None = None) -> tuple[int, str, str]:
    r = subprocess.run(["gh", *a], capture_output=True, text=True, input=inp)
    return r.returncode, r.stdout, r.stderr


def rss_count(cid: str, since: datetime) -> tuple[int | None, list[str]]:
    url = f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}"
    ns = {"a": "http://www.w3.org/2005/Atom"}
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 watchdog"})
            root = ET.fromstring(urllib.request.urlopen(req, timeout=30).read())
            titles = []
            for e in root.findall("a:entry", ns):
                pub = datetime.fromisoformat(e.find("a:published", ns).text)
                if pub >= since:
                    titles.append(f"{pub.astimezone(WITA):%d/%m %H:%M} {e.find('a:title', ns).text}")
            return len(titles), titles
        except Exception as ex:  # RSS kadang 404/500 sebentar
            err = ex
    print(f"RSS gagal {cid}: {err}", file=sys.stderr)
    return None, []


def running(wf: str) -> bool:
    rc, out, _ = gh("run", "list", "-R", REPO, "-w", wf, "-L", "5", "--json", "status")
    return rc == 0 and any(r["status"] in ("queued", "in_progress", "waiting", "pending") for r in json.loads(out or "[]"))


def failing(wf: str, since: datetime) -> str | None:
    """3 run terakhir yang sudah selesai gagal semua = ada masalah yang tidak sembuh sendiri."""
    rc, out, _ = gh("run", "list", "-R", REPO, "-w", wf, "-L", "15", "--json", "conclusion,createdAt,url")
    if rc != 0:
        return None
    done = [r for r in json.loads(out or "[]") if r["conclusion"] in ("success", "failure")][:3]
    if len(done) == 3 and all(r["conclusion"] == "failure" for r in done):
        return f"{wf}: 3 run terakhir gagal semua. Lihat log: {done[0]['url']}"
    return None


def issue(body: str, problem: bool) -> None:
    gh("label", "create", LABEL, "--color", "fbca04", "--description", "Penjaga harian upload", "--force")
    rc, out, _ = gh("issue", "list", "-R", REPO, "--label", LABEL, "--state", "open", "--json", "number", "--limit", "5")
    open_ = json.loads(out or "[]") if rc == 0 else []
    if problem:
        if open_:
            gh("issue", "comment", str(open_[0]["number"]), "-R", REPO, "--body", body)
        else:
            gh("issue", "create", "-R", REPO, "--label", LABEL,
               "--title", "Penjaga: ada upload yang terlewat / workflow gagal", "--body", body)
    else:
        for i in open_:
            gh("issue", "close", str(i["number"]), "-R", REPO, "--comment", body)


def rosa_long_due(today: date) -> bool | None:
    """Match the publisher's 2-day WITA guard; unknown ledger => no extra dispatch."""
    try:
        data = json.loads(Path(__file__).with_name("yt_long_posted.json").read_text(encoding="utf-8"))
        records = data["videos"]
        if not isinstance(records, list):
            return None
        days = []
        for rec in records:
            if not isinstance(rec, dict) or not (rec.get("url") or rec.get("video_id")):
                continue
            try:
                days.append(date.fromisoformat(rec["date_wita"]))
            except (KeyError, TypeError, ValueError):
                continue
        return not days or today >= max(days) + timedelta(days=2)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def main() -> int:
    now = datetime.now(timezone.utc)
    since = now - timedelta(hours=24)
    lines = [f"Cek penjaga {now.astimezone(WITA):%Y-%m-%d %H:%M} WITA (24 jam terakhir)", ""]
    problem = False
    for name, cid, need, wfs in CHANNELS:
        has_long = any(wf == "yt_long.yml" for wf, _ in wfs)
        long_due = rosa_long_due(now.astimezone(WITA).date()) if has_long else False
        if has_long:
            if long_due is None:
                lines.append("- Rosa panjang: ledger tidak terbaca; cek manual, jangan dispatch ekstra.")
                problem = True
            elif not long_due:
                lines.append("- Rosa panjang: belum waktunya (interval 2 hari WITA).")
            else:
                lines.append("- Rosa panjang: sudah waktunya dan belum tercatat tayang.")
        n, titles = rss_count(cid, since)
        if n is None:
            lines.append(f"- {name}: RSS YouTube tidak bisa dibaca, dilewati.")
            continue
        status = "OK" if n >= need else "KURANG"
        lines.append(f"- {name}: {n} video tayang (target min {need}) -> {status}")
        lines += [f"    - {t}" for t in titles[:6]]
        if n < need or long_due is True:
            problem = True
            for wf, inputs in wfs:
                if wf == "yt_long.yml" and long_due is not True:
                    continue
                if wf != "yt_long.yml" and n >= need:
                    continue
                if running(wf):
                    lines.append(f"    - {wf} sedang jalan, tidak dijalankan ulang.")
                    continue
                args = ["workflow", "run", wf, "-R", REPO, "--ref", "main"]
                for k, v in inputs.items():
                    args += ["-f", f"{k}={v}"]
                if DRY:
                    lines.append(f"    - (tes) akan menjalankan {wf}")
                    continue
                rc, _, err = gh(*args)
                lines.append(f"    - jalankan ulang {wf}: {'ok' if rc == 0 else 'GAGAL ' + err.strip()[:150]}")
    lines.append("")
    for wf in WATCH_WORKFLOWS:
        f = failing(wf, since)
        if f:
            problem = True
            lines.append(f"- GAGAL BERULANG: {f}")
    body = "\n".join(lines)
    print(body)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as fh:
            fh.write(body + "\n")
    if not DRY:
        issue(body, problem)
    return 0


if __name__ == "__main__":
    sys.exit(main())

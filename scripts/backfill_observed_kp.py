"""
ONE-OFF: fill blank max_kp / g_category in data/observed.csv from GFZ
Potsdam's published Kp (hybrid of definitive and nowcast values).

Why: NOAA's planetary-K feed only holds a few days, so Kp observations
before the fix in fetch_observed.py cannot be re-fetched from it. GFZ's
"since 1932" file covers every day.

Source file (format: 40 '#' header lines, then one line per UT day):
  YYYY MM DD days days_m Bsr dB Kp1..Kp8 ap1..ap8 Ap SN F10.7obs F10.7adj D
  Kp missing = -1.000; D = 0 preliminary, 1/2 definitive.

Behaviour
  - default: only blank cells are filled; existing values (e.g. NOAA's live
    Kp) are never touched.
  - --overwrite: replace every row's Kp with GFZ's, so all days share one
    definition. Use this if you decide GFZ Kp is the reference for all days.
  - a day is skipped if any of its eight Kp values is missing (-1), so a
    partial day never gives an understated daily maximum.
  - rows filled here get kp_source = "GFZ"; a blank kp_source means the
    value came from NOAA's live feed in fetch_observed.py.

Usage:  python scripts/backfill_observed_kp.py [--overwrite]
"""
from __future__ import annotations
import csv
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
from common import kp_to_category  # noqa: E402

OBS_CSV = os.path.join(os.path.dirname(__file__), "..", "data", "observed.csv")
GFZ_URL = ("https://kp.gfz.de/fileadmin/files_for_gfz_cms/"
           "Kp_ap_Ap_SN_F107_since_1932.txt")
UA = {"User-Agent": "space-weather-forecast-verification-bot/1.0 "
                    "(research use; contact: set-your-contact-email-here)"}


def parse_gfz(text: str) -> dict:
    """{ 'YYYY-MM-DD': max Kp of the UT day } for complete days only."""
    out = {}
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        p = line.split()
        if len(p) < 15:
            continue
        try:
            date = f"{int(p[0]):04d}-{int(p[1]):02d}-{int(p[2]):02d}"
            kps = [float(x) for x in p[7:15]]
        except ValueError:
            continue
        if any(k < 0 for k in kps):
            continue  # missing values -> incomplete day
        out[date] = max(kps)
    return out


def main(argv):
    overwrite = "--overwrite" in argv
    src = os.environ.get("GFZ_KP_FILE")  # optional local file, for testing
    if src:
        text = open(src, encoding="utf-8").read()
    else:
        req = urllib.request.Request(GFZ_URL, headers=UA)
        with urllib.request.urlopen(req, timeout=120) as r:
            text = r.read().decode("utf-8", errors="replace")
    kp_by_date = parse_gfz(text)

    with open(OBS_CSV, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames)
        rows = list(reader)
    if "kp_source" not in fieldnames:
        fieldnames.append("kp_source")

    filled = replaced = missing = 0
    for r in rows:
        kp = kp_by_date.get(r["date"])
        if kp is None:
            if not (r.get("max_kp") or "").strip():
                missing += 1
            continue
        had = bool((r.get("max_kp") or "").strip())
        if had and not overwrite:
            continue
        r["max_kp"] = f"{kp:.3f}".rstrip("0").rstrip(".")
        r["g_category"] = kp_to_category(kp)
        r["kp_source"] = "GFZ"
        replaced += had
        filled += not had

    tmp = OBS_CSV + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            r.setdefault("kp_source", "")
            w.writerow(r)
    os.replace(tmp, OBS_CSV)
    print(f"filled {filled} blank rows, replaced {replaced} existing, "
          f"{missing} rows still blank (no complete GFZ day); "
          f"{len(rows)} rows written")


if __name__ == "__main__":
    main(sys.argv[1:])

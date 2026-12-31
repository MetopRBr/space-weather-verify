"""
Fill the GFZ Kp columns (max_kp_gfz, g_category_gfz) of data/observed.csv
from GFZ Potsdam's published Kp. Runs in the daily workflow and can be run
by hand. It never touches the NOAA columns (max_kp, g_category).

First run on a file from the earlier layout (GFZ values stored in max_kp,
marked kp_source = GFZ) moves those values into the GFZ columns, blanks
max_kp, and drops kp_source. Later runs just refresh the GFZ columns, so
preliminary nowcast values are replaced by definitive ones when GFZ
publishes them.

Sources (same layout; the "since 1932" hybrid file wins where both have a day):
  https://kp.gfz.de/fileadmin/files_for_gfz_cms/Kp_ap_Ap_SN_F107_since_1932.txt
  https://kp.gfz.de/app/files/Kp_ap_Ap_SN_F107_nowcast.txt   (last 30 days)

Line layout (header lines start with '#'):
  YYYY MM DD days days_m Bsr dB Kp1..Kp8 ap1..ap8 Ap SN F10.7obs F10.7adj D
  Kp missing = -1.000. A day with any missing Kp is skipped, so a partial day
  never gives an understated daily maximum.

Usage:  python scripts/backfill_observed_kp.py
Testing: GFZ_KP_FILES=file1.txt,file2.txt uses local files instead of downloading.
"""
from __future__ import annotations
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))
from common import kp_to_category, load_observed, save_observed  # noqa: E402

OBS_CSV = os.path.join(os.path.dirname(__file__), "..", "data", "observed.csv")
HISTORY_URL = ("https://kp.gfz.de/fileadmin/files_for_gfz_cms/"
               "Kp_ap_Ap_SN_F107_since_1932.txt")
NOWCAST_URL = "https://kp.gfz.de/app/files/Kp_ap_Ap_SN_F107_nowcast.txt"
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
            continue
        out[date] = max(kps)
    return out


def _download(url: str) -> str:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read().decode("utf-8", errors="replace")


def gfz_kp_by_date() -> dict:
    local = os.environ.get("GFZ_KP_FILES")
    texts = []  # lowest priority first
    if local:
        for path in local.split(","):
            texts.append(open(path.strip(), encoding="utf-8").read())
    else:
        for name, url in (("nowcast", NOWCAST_URL), ("history", HISTORY_URL)):
            try:
                texts.append(_download(url))
            except Exception as exc:
                print(f"WARNING: GFZ {name} file download failed: {exc}", file=sys.stderr)
    if not texts:
        print("WARNING: no GFZ Kp file available; leaving observed.csv unchanged",
              file=sys.stderr)
        return {}
    merged = {}
    for t in texts:
        merged.update(parse_gfz(t))
    if not merged:
        print("WARNING: no usable GFZ Kp data; leaving observed.csv unchanged",
              file=sys.stderr)
    return merged


def main():
    kp_by_date = gfz_kp_by_date()
    if not kp_by_date:
        return
    fieldnames, rows = load_observed(OBS_CSV)   # also migrates the old layout
    filled = updated = unchanged = missing = 0
    for r in rows:
        kp = kp_by_date.get(r["date"])
        if kp is None:
            missing += 1
            continue
        new = f"{kp:.3f}".rstrip("0").rstrip(".")
        old = (r.get("max_kp_gfz") or "").strip()
        if not old:
            filled += 1
        elif old != new:
            updated += 1
        else:
            unchanged += 1
        r["max_kp_gfz"] = new
        r["g_category_gfz"] = kp_to_category(kp)
    save_observed(OBS_CSV, fieldnames, rows)
    print(f"GFZ Kp: filled {filled}, updated {updated}, unchanged {unchanged}, "
          f"no complete GFZ day for {missing} rows; {len(rows)} rows written")


if __name__ == "__main__":
    main()

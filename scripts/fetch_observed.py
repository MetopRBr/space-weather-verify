"""
Fetch OBSERVED conditions for the previous UTC day, used as ground truth
to score all four forecast sources against.

Sources (all NOAA SWPC):
  - Kp:      https://services.swpc.noaa.gov/products/noaa-planetary-k-index.json
  - X-ray:   https://services.swpc.noaa.gov/json/goes/primary/xrays-3-day.json
  - Protons: https://services.swpc.noaa.gov/products/alerts.json (S1+ alert text)

Appends one row per day to data/observed.csv. In that file:
  max_kp / g_category          NOAA's live planetary Kp (this script)
  max_kp_gfz / g_category_gfz  GFZ Potsdam Kp (filled by backfill_observed_kp.py)

Every run also fills blank max_kp cells for earlier days that are still in
NOAA's feed (about a week) when the feed has all eight 3-hourly values for
that day, so a missed run can be repaired within that window.

Usage:
  python scripts/fetch_observed.py              # log yesterday + fill gaps
  python scripts/fetch_observed.py --fill-only  # only upgrade the file and fill gaps

NOTE: the X-ray feed is the 3-day file, not the 1-day file: the 1-day feed
only covers the last 24 hours, so at 07:00 UTC it would miss the first seven
hours of "yesterday". If a parser here starts raising exceptions, fetch the
URL directly and compare its structure with what is assumed below.
"""
from __future__ import annotations
import datetime as dt
import json
import math
import os
import sys
import urllib.request
from collections import defaultdict

sys.path.insert(0, os.path.dirname(__file__))
from common import (  # noqa: E402
    xray_flux_to_class, kp_to_category, flare_class_to_category,
    iso_date, today_utc, load_observed, save_observed,
)

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
OUT_CSV = os.path.join(DATA_DIR, "observed.csv")

NOAA_KP_URL = "https://services.swpc.noaa.gov/products/noaa-planetary-k-index.json"
SLOTS_PER_DAY = 8

UA = {"User-Agent": "space-weather-forecast-verification-bot/1.0 "
                     "(research use; contact: set-your-contact-email-here)"}


def _get_json(url: str, timeout: int = 60):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def noaa_kp_slots() -> dict[dt.date, dict[str, float]]:
    """{UTC date: {time_tag: Kp}} from NOAA's planetary-K feed. Accepts both
    list-of-objects rows and list-of-lists rows; header and malformed rows
    are skipped."""
    data = _get_json(NOAA_KP_URL)
    slots: dict[dt.date, dict[str, float]] = defaultdict(dict)
    for row in data:
        try:
            if isinstance(row, dict):
                ts = row["time_tag"]
                kp = row["Kp"]
            else:
                ts = row[0]
                kp = row[1]
            timestamp = dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
            value = float(kp)
            if math.isfinite(value) and 0 <= value <= 9:
                slots[timestamp.date()][str(ts)] = value
        except (KeyError, IndexError, TypeError, ValueError):
            continue
    return slots


def observed_kp(target_date: dt.date, slots=None) -> float | None:
    if slots is None:
        slots = noaa_kp_slots()
    values = slots.get(target_date, {})
    return max(values.values()) if values else None


def fill_recent_noaa_kp(rows: list[dict], slots) -> int:
    """Fill blank max_kp for earlier days still in the feed, complete days only."""
    filled = 0
    for r in rows:
        max_kp = r.get("max_kp")
        if max_kp is not None and str(max_kp).strip():
            continue
        try:
            day = dt.date.fromisoformat(r["date"])
        except (KeyError, ValueError):
            continue
        day_slots = slots.get(day, {})
        if len(day_slots) >= SLOTS_PER_DAY:
            kp = max(day_slots.values())
            r["max_kp"] = kp
            r["g_category"] = kp_to_category(kp)
            filled += 1
    return filled


def observed_max_xray(target_date: dt.date) -> tuple[float | None, str | None]:
    data = _get_json("https://services.swpc.noaa.gov/json/goes/primary/xrays-3-day.json")
    fluxes = []
    for row in data:
        try:
            if row.get("energy") not in ("0.1-0.8nm", "0.1-0.8 nm"):
                continue
            ts = dt.datetime.fromisoformat(row["time_tag"].replace("Z", "+00:00"))
            if ts.date() == target_date:
                flux = float(row["flux"])
                if flux > 0 and not math.isnan(flux):
                    fluxes.append(flux)
        except (KeyError, ValueError, TypeError):
            continue
    if not fluxes:
        return None, None
    max_flux = max(fluxes)
    return max_flux, xray_flux_to_class(max_flux)


def observed_proton_event(target_date: dt.date) -> bool | None:
    try:
        alerts = _get_json("https://services.swpc.noaa.gov/products/alerts.json")
    except Exception:
        return None
    for alert in alerts:
        msg = (alert.get("message") or "")
        issue = alert.get("issue_datetime") or alert.get("issue_time") or ""
        try:
            ts = dt.datetime.fromisoformat(issue.replace("Z", "+00:00"))
        except ValueError:
            continue
        if ts.date() != target_date:
            continue
        upper = msg.upper()
        if "RADIATION STORM" in upper or "10PFU" in upper or " S1" in upper \
                or " S2" in upper or " S3" in upper:
            if "WARNING" in upper or "ALERT" in upper or "EXCEEDED" in upper:
                return True
    return False  # no matching alert found for that date -> treat as no event


def main(argv):
    fill_only = "--fill-only" in argv
    fieldnames, rows = load_observed(OUT_CSV)   # upgrades layout in memory

    slots = {}
    try:
        slots = noaa_kp_slots()
    except Exception as exc:
        print(f"WARNING: NOAA Kp fetch failed: {exc}", file=sys.stderr)

    if not fill_only:
        target_date = today_utc() - dt.timedelta(days=1)
        max_kp = observed_kp(target_date, slots) if slots else None
        if max_kp is None:
            print(f"WARNING: no NOAA Kp found for {target_date}", file=sys.stderr)

        max_flux = max_class = proton_event = None
        try:
            max_flux, max_class = observed_max_xray(target_date)
        except Exception as exc:
            print(f"WARNING: X-ray fetch failed: {exc}", file=sys.stderr)
        try:
            proton_event = observed_proton_event(target_date)
        except Exception as exc:
            print(f"WARNING: proton alert fetch failed: {exc}", file=sys.stderr)

        row = {c: "" for c in fieldnames}
        row.update({
            "date": iso_date(target_date),
            "max_kp": "" if max_kp is None else max_kp,
            "g_category": kp_to_category(max_kp) or "",
            "max_xray_flux_wm2": "" if max_flux is None else max_flux,
            "max_xray_class": max_class or "",
            "flare_category": (flare_class_to_category(max_class) or "") if max_class else "",
            "proton_event_s1plus": "" if proton_event is None else proton_event,
        })
        rows.append(row)
        print(f"Logged observed conditions for {target_date}: {row}")

    if not rows:
        print("observed.csv has no rows; nothing to write")
        return
    filled = fill_recent_noaa_kp(rows, slots) if slots else 0
    save_observed(OUT_CSV, fieldnames, rows)
    print(f"NOAA Kp gaps filled from the live feed: {filled}; rows written: {len(rows)}")


if __name__ == "__main__":
    main(sys.argv[1:])

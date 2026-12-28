"""
Join data/forecasts.csv (date_valid) to data/observed.csv (date) and score
each source on:
  - Geomagnetic category (exact G-scale bin match)
  - Flare category (exact match on Below M / M / X, plus under-forecast rate)
  - Proton event (binary hit / miss / false alarm / correct rejection)

Writes data/scorecard.csv (one row per source, rebuilt every run) and
prints a markdown summary table to stdout for the GitHub Actions summary.

Categories are re-derived at scoring time from the raw logged values
(max_kp, max_xray_flux_wm2, kp_raw) with the current definitions in
common.py, so rows logged by earlier versions of the pipeline are scored
on the same basis as new ones. Legacy flare labels in forecasts.csv are
mapped onto the current bins.
"""
from __future__ import annotations
import csv
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(__file__))
from common import (  # noqa: E402
    GEOMAG_RANK, FLARE_RANK, kp_to_category, xray_flux_to_class,
    flare_class_to_category, normalize_flare_category,
)

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
FORECASTS_CSV = os.path.join(DATA_DIR, "forecasts.csv")
OBSERVED_CSV = os.path.join(DATA_DIR, "observed.csv")
SCORECARD_CSV = os.path.join(DATA_DIR, "scorecard.csv")


def load_csv(path):
    if not os.path.isfile(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def to_bool(v):
    if v in (None, "", "None"):
        return None
    return str(v).strip().lower() in ("true", "1", "yes")


def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def observed_categories(obs: dict) -> tuple[str | None, str | None]:
    """(G category, flare category) for an observed row, from raw values."""
    kp = to_float(obs.get("max_kp"))
    flux = to_float(obs.get("max_xray_flux_wm2"))
    g = kp_to_category(kp) if kp is not None else obs.get("g_category") or None
    if flux is not None and flux > 0:
        flare = flare_class_to_category(xray_flux_to_class(flux))
    else:
        flare = normalize_flare_category(obs.get("flare_category"))
    return g, flare


def forecast_categories(f: dict) -> tuple[str | None, str | None]:
    kp = to_float(f.get("kp_raw"))
    g = kp_to_category(kp) if kp is not None else f.get("g_category") or None
    return g, normalize_flare_category(f.get("flare_category"))


def main():
    all_forecasts = load_csv(FORECASTS_CSV)
    observed = {row["date"]: row for row in load_csv(OBSERVED_CSV)}

    if not all_forecasts:
        print("No forecasts logged yet.")
        return
    if not observed:
        print("No observed data logged yet.")
        return

    # Drop failed fetches, and keep only the latest row per (date_valid, source)
    # so a re-run on the same day is not counted twice.
    latest = {}
    for f in all_forecasts:
        if (f.get("notes") or "").startswith("FETCH FAILED"):
            continue
        latest[(f["date_valid"], f["source"])] = f
    forecasts = list(latest.values())

    stats = defaultdict(lambda: {
        "n": 0,
        "geomag_hit": 0, "geomag_scored": 0, "geomag_underforecast": 0,
        "flare_hit": 0, "flare_scored": 0, "flare_underforecast": 0,
        "proton_hit": 0, "proton_miss": 0,
        "proton_false_alarm": 0, "proton_correct_reject": 0,
    })

    for f in forecasts:
        obs = observed.get(f["date_valid"])
        if obs is None:
            continue  # no ground truth yet for that date
        s = stats[f["source"]]
        scored_any = False

        # --- geomagnetic ---
        fc, _ = forecast_categories(f)
        oc, ofl = observed_categories(obs)
        if fc in GEOMAG_RANK and oc in GEOMAG_RANK:
            scored_any = True
            s["geomag_scored"] += 1
            if fc == oc:
                s["geomag_hit"] += 1
            if GEOMAG_RANK[fc] < GEOMAG_RANK[oc]:
                s["geomag_underforecast"] += 1

        # --- flares ---
        _, ffc = forecast_categories(f)
        if ffc in FLARE_RANK and ofl in FLARE_RANK:
            scored_any = True
            s["flare_scored"] += 1
            if ffc == ofl:
                s["flare_hit"] += 1
            if FLARE_RANK[ffc] < FLARE_RANK[ofl]:
                s["flare_underforecast"] += 1

        # --- protons (binary contingency table) ---
        fp = to_bool(f.get("proton_expected"))
        op = to_bool(obs.get("proton_event_s1plus"))
        if fp is not None and op is not None:
            scored_any = True
            if fp and op:
                s["proton_hit"] += 1
            elif fp and not op:
                s["proton_false_alarm"] += 1
            elif not fp and op:
                s["proton_miss"] += 1
            else:
                s["proton_correct_reject"] += 1

        if scored_any:
            s["n"] += 1

    fieldnames = ["source", "n_scored_days",
                  "geomag_accuracy", "geomag_underforecast_rate",
                  "flare_accuracy", "flare_underforecast_rate",
                  "proton_hits", "proton_misses",
                  "proton_false_alarms", "proton_correct_rejections"]

    def rate(num, den):
        return round(num / den, 3) if den else ""

    rows = []
    for src, s in sorted(stats.items()):
        rows.append({
            "source": src,
            "n_scored_days": s["n"],
            "geomag_accuracy": rate(s["geomag_hit"], s["geomag_scored"]),
            "geomag_underforecast_rate": rate(s["geomag_underforecast"], s["geomag_scored"]),
            "flare_accuracy": rate(s["flare_hit"], s["flare_scored"]),
            "flare_underforecast_rate": rate(s["flare_underforecast"], s["flare_scored"]),
            "proton_hits": s["proton_hit"],
            "proton_misses": s["proton_miss"],
            "proton_false_alarms": s["proton_false_alarm"],
            "proton_correct_rejections": s["proton_correct_reject"],
        })

    os.makedirs(DATA_DIR, exist_ok=True)
    with open(SCORECARD_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    print("| Source | Days | Geomag acc. | Geomag under-fc. | Flare acc. | "
          "Flare under-fc. | Proton hit/miss/FA/CR |")
    print("|---|---|---|---|---|---|---|")
    for r in rows:
        print(f"| {r['source']} | {r['n_scored_days']} | {r['geomag_accuracy']} | "
              f"{r['geomag_underforecast_rate']} | {r['flare_accuracy']} | "
              f"{r['flare_underforecast_rate']} | "
              f"{r['proton_hits']}/{r['proton_misses']}/"
              f"{r['proton_false_alarms']}/{r['proton_correct_rejections']} |")


if __name__ == "__main__":
    main()

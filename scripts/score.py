"""
Join data/forecasts.csv (date_valid) to data/observed.csv (date) and score
each source on:
  - Geomagnetic category (exact G-scale bin match), reported separately
    against TWO reference Kp series:
        NOAA  -> observed.csv column max_kp      (NOAA live planetary Kp)
        GFZ   -> observed.csv column max_kp_gfz  (GFZ Potsdam Kp)
  - Flare category (Below M / M / X)
  - Proton event (binary hit / miss / false alarm / correct rejection)

Writes data/scorecard.csv (one row per source, rebuilt every run) and prints
a markdown summary to stdout for the GitHub Actions job summary.

Every accuracy column has its own sample size (..._n). The NOAA-reference Kp
series is much shorter than the GFZ one, so compare the two only with those
sizes in view.

Categories are re-derived at scoring time from the raw logged values
(max_kp, max_kp_gfz, max_xray_flux_wm2, kp_raw), so rows logged by earlier
versions of the pipeline are scored on the same basis as new ones.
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

GEO_REFS = {"noaa": "max_kp", "gfz": "max_kp_gfz"}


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


def observed_geomag(obs: dict) -> dict:
    """{'noaa': G category or None, 'gfz': G category or None}."""
    kp_noaa = to_float(obs.get("max_kp"))
    kp_gfz = to_float(obs.get("max_kp_gfz"))
    # Earlier layout (before migration): GFZ values sat in max_kp,
    # marked kp_source == GFZ.
    if (obs.get("kp_source") or "").strip() == "GFZ":
        kp_gfz = kp_gfz if kp_gfz is not None else kp_noaa
        kp_noaa = None
    return {
        "noaa": kp_to_category(kp_noaa) if kp_noaa is not None else None,
        "gfz": kp_to_category(kp_gfz) if kp_gfz is not None else None,
    }


def observed_flare(obs: dict) -> str | None:
    flux = to_float(obs.get("max_xray_flux_wm2"))
    if flux is not None and flux > 0:
        return flare_class_to_category(xray_flux_to_class(flux))
    return normalize_flare_category(obs.get("flare_category"))


def forecast_categories(f: dict) -> tuple[str | None, str | None]:
    kp = to_float(f.get("kp_raw"))
    g = kp_to_category(kp) if kp is not None else f.get("g_category") or None
    return g, normalize_flare_category(f.get("flare_category"))


def rate(num, den):
    return round(num / den, 3) if den else ""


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

    def new_stats():
        return {
            "days": 0,
            "geo": {ref: {"n": 0, "hit": 0, "under": 0, "over": 0} for ref in GEO_REFS},
            "flare": {"n": 0, "hit": 0, "under": 0},
            "proton": {"hit": 0, "miss": 0, "fa": 0, "cr": 0},
        }
    stats = defaultdict(new_stats)

    for f in latest.values():
        obs = observed.get(f["date_valid"])
        if obs is None:
            continue  # no ground truth yet for that date
        s = stats[f["source"]]
        scored_any = False

        # --- geomagnetic, against each reference Kp ---
        fc, ffc = forecast_categories(f)
        obs_geo = observed_geomag(obs)
        for ref, oc in obs_geo.items():
            if fc in GEOMAG_RANK and oc in GEOMAG_RANK:
                scored_any = True
                g = s["geo"][ref]
                g["n"] += 1
                if fc == oc:
                    g["hit"] += 1
                elif GEOMAG_RANK[fc] < GEOMAG_RANK[oc]:
                    g["under"] += 1
                else:
                    g["over"] += 1

        # --- flares ---
        ofl = observed_flare(obs)
        if ffc in FLARE_RANK and ofl in FLARE_RANK:
            scored_any = True
            fl = s["flare"]
            fl["n"] += 1
            if ffc == ofl:
                fl["hit"] += 1
            elif FLARE_RANK[ffc] < FLARE_RANK[ofl]:
                fl["under"] += 1

        # --- protons (binary contingency table) ---
        fp = to_bool(f.get("proton_expected"))
        # Only flux-derived labels are scored (not legacy alert-keyword ones).
        op = (to_bool(obs.get("proton_event_s1plus"))
              if to_float(obs.get("max_proton_10mev_pfu")) is not None else None)
        if fp is not None and op is not None:
            scored_any = True
            p = s["proton"]
            if fp and op:
                p["hit"] += 1
            elif fp and not op:
                p["fa"] += 1
            elif not fp and op:
                p["miss"] += 1
            else:
                p["cr"] += 1

        if scored_any:
            s["days"] += 1

    fieldnames = ["source", "n_scored_days"]
    for ref in GEO_REFS:
        fieldnames += [f"geomag_n_vs_{ref}", f"geomag_accuracy_vs_{ref}",
                       f"geomag_underforecast_vs_{ref}", f"geomag_overforecast_vs_{ref}"]
    fieldnames += ["flare_n", "flare_accuracy", "flare_underforecast_rate",
                   "proton_hits", "proton_misses",
                   "proton_false_alarms", "proton_correct_rejections"]

    rows = []
    for src, s in sorted(stats.items()):
        row = {"source": src, "n_scored_days": s["days"]}
        for ref in GEO_REFS:
            g = s["geo"][ref]
            row[f"geomag_n_vs_{ref}"] = g["n"]
            row[f"geomag_accuracy_vs_{ref}"] = rate(g["hit"], g["n"])
            row[f"geomag_underforecast_vs_{ref}"] = rate(g["under"], g["n"])
            row[f"geomag_overforecast_vs_{ref}"] = rate(g["over"], g["n"])
        fl = s["flare"]
        row["flare_n"] = fl["n"]
        row["flare_accuracy"] = rate(fl["hit"], fl["n"])
        row["flare_underforecast_rate"] = rate(fl["under"], fl["n"])
        p = s["proton"]
        row["proton_hits"] = p["hit"]
        row["proton_misses"] = p["miss"]
        row["proton_false_alarms"] = p["fa"]
        row["proton_correct_rejections"] = p["cr"]
        rows.append(row)

    os.makedirs(DATA_DIR, exist_ok=True)
    with open(SCORECARD_CSV, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    def cell(r, ref):
        return (f"{r[f'geomag_accuracy_vs_{ref}']} "
                f"({r[f'geomag_underforecast_vs_{ref}']}/{r[f'geomag_overforecast_vs_{ref}']}, "
                f"n={r[f'geomag_n_vs_{ref}']})")

    print("Geomagnetic: exact-match accuracy (under/over-forecast rate, sample size)")
    print()
    print("| Source | Days | Kp vs NOAA | Kp vs GFZ | Flares acc. (under, n) | "
          "Proton hit/miss/FA/CR |")
    print("|---|---|---|---|---|---|")
    for r in rows:
        print(f"| {r['source']} | {r['n_scored_days']} | {cell(r, 'noaa')} | "
              f"{cell(r, 'gfz')} | {r['flare_accuracy']} "
              f"({r['flare_underforecast_rate']}, n={r['flare_n']}) | "
              f"{r['proton_hits']}/{r['proton_misses']}/"
              f"{r['proton_false_alarms']}/{r['proton_correct_rejections']} |")


if __name__ == "__main__":
    main()

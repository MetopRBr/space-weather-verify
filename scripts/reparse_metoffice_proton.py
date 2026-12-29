"""
ONE-OFF: re-derive proton_expected for historical Met Office rows in
data/forecasts.csv using the corrected parser in common.py.

The whole Met Office summary is stored in the proton_raw column, so no
re-fetching is needed. Only the proton_expected column of MetOffice rows
(excluding failed fetches) is changed; every other column and row is left
as it is. Safe to run more than once.

Usage:  python scripts/reparse_metoffice_proton.py
"""
from __future__ import annotations
import collections
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from common import metoffice_sections, proton_text_to_bool  # noqa: E402

CSV_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "forecasts.csv")


def main():
    with open(CSV_PATH, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames
        rows = list(reader)

    before, after, changed = collections.Counter(), collections.Counter(), 0
    for r in rows:
        if r["source"] != "MetOffice" or (r.get("notes") or "").startswith("FETCH FAILED"):
            continue
        particles = metoffice_sections(r["proton_raw"]).get("particles", "")
        new = proton_text_to_bool(particles)
        new_s = "" if new is None else str(new)
        before[r["proton_expected"]] += 1
        after[new_s] += 1
        if r["proton_expected"] != new_s:
            changed += 1
            r["proton_expected"] = new_s

    tmp = CSV_PATH + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    os.replace(tmp, CSV_PATH)

    print(f"MetOffice proton_expected before: {dict(before)}")
    print(f"MetOffice proton_expected after:  {dict(after)}")
    print(f"rows changed: {changed}; total rows written: {len(rows)}")


if __name__ == "__main__":
    main()

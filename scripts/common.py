"""
Shared helpers: normalizing heterogeneous forecast/observation formats
onto common categorical scales so NOAA / GFZ / Met Office / SIDC can be
scored against each other and against observed conditions.

Kept deliberately simple (no external deps beyond stdlib) so it runs
in a bare GitHub Actions runner without extra setup.
"""
from __future__ import annotations
import csv
import html
import math
import os
import re
import datetime as dt

# ---------------------------------------------------------------------
# Geomagnetic: Kp -> NOAA G-scale category
# ---------------------------------------------------------------------
# https://www.spaceweather.gov/noaa-scales-explanation
def kp_to_category(kp: float | None) -> str | None:
    if kp is None:
        return None
    level = int(kp + 0.5)  # thirds notation: 4.67 = 5-, which is Kp 5 -> G1
    for threshold, label in [(9, "G5"), (8, "G4"), (7, "G3"), (6, "G2"),
                             (5, "G1"), (4, "Active"), (3, "Unsettled")]:
        if level >= threshold:
            return label
    return "Quiet"


# Ordinal rank so categories can be compared / scored (higher = more active)
GEOMAG_RANK = {"Quiet": 0, "Unsettled": 1, "Active": 2, "G1": 3, "G2": 4,
               "G3": 5, "G4": 6, "G5": 7}


def geomag_text_to_category(text: str) -> str | None:
    """Best-effort mapping from prose (Met Office / SIDC) to a G-scale bin."""
    if not text:
        return None
    t = text.lower()
    # check most severe first
    for level in ["g5", "extreme storm"]:
        if level in t:
            return "G5"
    for level in ["g4", "severe storm"]:
        if level in t:
            return "G4"
    for level in ["g3", "strong storm"]:
        if level in t:
            return "G3"
    for level in ["g2", "moderate storm"]:
        if level in t:
            return "G2"
    for level in ["g1", "minor storm"]:
        if level in t:
            return "G1"
    if "active" in t:
        return "Active"
    if "unsettled" in t:
        return "Unsettled"
    if "quiet" in t:
        return "Quiet"
    return None


# ---------------------------------------------------------------------
# Flares: three bins split at the M-class threshold
#   "Below M" = A, B or C class;  "M" = M1.0-M9.9;  "X" = X1.0 and above
# (NOAA R1 starts at M1 and R3 at X1, so this is the scale NOAA's own
#  radio-blackout probabilities speak to.)
# ---------------------------------------------------------------------
FLARE_RANK = {"Below M": 0, "M": 1, "X": 2}

# Categories written by earlier versions of the pipeline
_LEGACY_FLARE = {"None": "Below M", "A": "Below M", "B": "Below M",
                 "C": "Below M"}


def normalize_flare_category(cat: str | None) -> str | None:
    """Map a stored flare category (current or legacy) onto FLARE_RANK keys."""
    if not cat:
        return None
    cat = cat.strip()
    if cat in FLARE_RANK:
        return cat
    return _LEGACY_FLARE.get(cat)


def flare_class_to_category(label: str | None) -> str | None:
    """Collapse a raw flare class ('M2.3', 'X1', 'C-class flares') to a bin.
    Returns None when the text does not start with a recognisable class."""
    if not label:
        return None
    m = re.match(r"\s*([ABCMX])(?=\d|\.|-?\s?class\b|\s*$)", label,
                 re.IGNORECASE)
    if not m:
        return None
    return {"A": "Below M", "B": "Below M", "C": "Below M",
            "M": "M", "X": "X"}[m.group(1).upper()]


def xray_flux_to_class(flux_watts_per_m2: float) -> str:
    """GOES long-channel (0.1-0.8 nm) flux [W/m^2] -> flare class label.
    A: 1e-8..1e-7, B: 1e-7..1e-6, C: 1e-6..1e-5, M: 1e-5..1e-4, X: >=1e-4.
    e.g. 3.2e-5 -> 'M3.2'. The number is truncated, not rounded, to 1 d.p."""
    if flux_watts_per_m2 <= 0:
        return "A0.0"
    for letter, base in (("X", 1e-4), ("M", 1e-5), ("C", 1e-6), ("B", 1e-7)):
        if flux_watts_per_m2 >= base:
            break
    else:
        letter, base = "A", 1e-8
    coeff = math.floor(flux_watts_per_m2 / base * 10 + 1e-6) / 10  # epsilon: float noise
    return f"{letter}{coeff:.1f}"


def flare_text_to_category(text: str) -> str | None:
    """Best-effort mapping from prose (Met Office) to expected max flare bin.
    Keyword match only: it cannot tell 'M-class expected' from 'slight
    chance of M-class'."""
    if not text:
        return None
    t = text.lower()
    if "x-class" in t or "x class" in t:
        return "X"
    if "m-class" in t or "m class" in t:
        return "M"
    if "c-class" in t or "c class" in t:
        return "Below M"
    return None


# ---------------------------------------------------------------------
# Proton events: binary, >=10 MeV flux crossing 10 pfu (S1 threshold)
# ---------------------------------------------------------------------
def metoffice_sections(summary: str) -> dict:
    """Split the Met Office four-day summary into 'activity', 'wind' and
    'particles' sections (HTML entities unescaped, whitespace collapsed)."""
    s = html.unescape(summary or "").replace("\xa0", " ")
    pat = re.compile(r"(Solar Activity|Solar Wind\s*/\s*Geomagnetic Activity|"
                     r"Energetic Particles\s*/\s*Solar Radiation)\s*:", re.I)
    marks = [(m.start(), m.end(), m.group(1).lower()) for m in pat.finditer(s)]
    out = {}
    for i, (_, end, name) in enumerate(marks):
        stop = marks[i + 1][0] if i + 1 < len(marks) else len(s)
        key = ("activity" if name.startswith("solar activity")
               else "wind" if name.startswith("solar wind") else "particles")
        out[key] = re.sub(r"\s+", " ", s[end:stop]).strip()
    return out


_S_LEVEL = re.compile(r"\bS[1-5]\b|radiation storm", re.I)
_NEGATED = re.compile(r"\b(no|not)\b[^.]{0,60}(radiation storm|\bS[1-5]\b)", re.I)
_LIKELY = re.compile(r"\b(likely|probable|in progress|ongoing|declining|will reach)\b", re.I)
_HEDGED = re.compile(r"\bchance\b|\bunlikely\b|below (the )?S1", re.I)


def proton_text_to_bool(text: str) -> bool | None:
    """S1+ forecast from Met Office 'Energetic Particles' text. Pass the
    particles section only (see metoffice_sections), not the whole summary.
    True only when an S-level / radiation storm is described as likely or
    ongoing; 'chance of', negated or 'below S1' wording counts as False."""
    if not text:
        return None
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if not _S_LEVEL.search(sentence) or _NEGATED.search(sentence):
            continue
        if _LIKELY.search(sentence) and not _HEDGED.search(sentence):
            return True
    return False


def parse_sidc_flare(block: str):
    """(raw label, probability %) from the SIDC 'Flare:' line, e.g.
    'Flare: C-class flares\n(>=50%)' -> ('C-class flares', 50)."""
    m = re.search(r"Flare:\s*([^\n]+?)\s*(?:\n\s*\(([^)\n]*)\))?\s*(?:\n|$)", block)
    if not m:
        return None, None
    pm = re.search(r"(\d+)\s*%", m.group(2) or "")
    return m.group(1).strip(), int(pm.group(1)) if pm else None


def iso_date(d: dt.date) -> str:
    return d.isoformat()


def today_utc() -> dt.date:
    return dt.datetime.now(dt.timezone.utc).date()


# ---------------------------------------------------------------------
# data/observed.csv schema helpers (shared by fetch_observed.py and
# backfill_observed_kp.py)
#   max_kp / g_category           NOAA planetary Kp (live feed), daily max
#   max_kp_gfz / g_category_gfz   GFZ Potsdam Kp, daily max
# ---------------------------------------------------------------------
OBSERVED_HEADERS = [
    "date", "max_kp", "g_category", "max_kp_gfz", "g_category_gfz",
    "max_xray_flux_wm2", "max_xray_class", "flare_category",
    "proton_event_s1plus", "max_proton_10mev_pfu", "goes_proton_satellite",
]


def migrate_legacy_kp_layout(rows: list[dict]) -> int:
    """Earlier layout: backfilled GFZ Kp sat in max_kp / g_category with
    kp_source == 'GFZ'. Move those values to max_kp_gfz / g_category_gfz and
    blank max_kp, which from now on means NOAA only. Returns rows moved."""
    moved = 0
    for r in rows:
        if (r.get("kp_source") or "").strip() != "GFZ":
            continue
        kp = (r.get("max_kp") or "").strip()
        if kp and not (r.get("max_kp_gfz") or "").strip():
            r["max_kp_gfz"] = kp
            r["g_category_gfz"] = r.get("g_category") or kp_to_category(float(kp))
            moved += 1
        r["max_kp"] = ""
        r["g_category"] = ""
        r["kp_source"] = ""
    return moved


def load_observed(path: str):
    """(fieldnames, rows) with the schema upgraded in memory: new columns
    added, legacy Kp layout migrated, kp_source column dropped. Unknown extra
    columns are kept at the end."""
    fieldnames, rows = [], []
    if os.path.isfile(path):
        with open(path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            fieldnames = list(reader.fieldnames or [])
            rows = list(reader)
    migrate_legacy_kp_layout(rows)
    extras = [c for c in fieldnames if c not in OBSERVED_HEADERS and c != "kp_source"]
    fieldnames = OBSERVED_HEADERS + extras
    for r in rows:
        r.pop("kp_source", None)
        for c in fieldnames:
            if r.get(c) is None:
                r[c] = ""
    return fieldnames, rows


def save_observed(path: str, fieldnames: list[str], rows: list[dict]) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, restval="", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)

# Space weather forecast verification

Daily-automated comparison of 1-day-ahead forecasts from NOAA SWPC, SIDC,
the UK Met Office, and GFZ Potsdam, scored against observed conditions
(NOAA GOES/Kp data) for Kp/geomagnetic activity, solar flares, and proton
flux.

## How it works

1. **`scripts/fetch_forecasts.py`** — runs once daily, pulls each site's
   forecast for *tomorrow* (UTC), normalizes it onto common categorical
   scales and appends a row per source to `data/forecasts.csv`:
   - geomagnetic: NOAA G-scale bins (Quiet, Unsettled, Active, G1-G5), from
     the integer Kp level (4.67 = 5- = Kp 5 = G1)
   - flares: three bins split at M-class — `Below M`, `M`, `X`
   - protons: S1+ event expected yes/no
2. **`scripts/fetch_observed.py`** — pulls *yesterday's* observed Kp, GOES
   X-ray flux (3-day feed) and S1+ proton alerts from NOAA and appends a row
   to `data/observed.csv`.
3. **`scripts/score.py`** — joins forecasts and observations on date and
   writes `data/scorecard.csv`. Categories are re-derived at scoring time
   from the raw logged values (`kp_raw`, `max_kp`, `max_xray_flux_wm2`), so
   older rows are scored on the same definitions as new ones. Failed fetches
   are skipped and duplicate rows for the same date/source collapse to the
   latest.
4. **`.github/workflows/collect.yml`** — runs all three daily via GitHub
   Actions and commits the updated CSVs back to the repo.

## Setup

Push to GitHub and enable Actions (Settings → Actions → General → "Allow all
actions", and Workflow permissions → "Read and write permissions"). Trigger a
first run from the Actions tab ("Run workflow").

## Data sources

| Source | Kp | Flares | Protons |
|---|---|---|---|
| NOAA SWPC | numeric, `3-day-forecast.txt` | R-scale probabilities as proxy | S1+ probability |
| GFZ Potsdam | numeric, public SWIFT ensemble CSV (daily max of 3-hourly median) | not offered | not offered |
| SIDC | categorical, forecast box | class + probability, forecast box | Quiet / Warning / Event |
| Met Office | prose | prose | prose |

## Known limitations

- **GFZ history:** the numeric feed is only logged from 29 Dec 2026 onwards;
  earlier GFZ rows are blank and cannot be recovered (the file is
  overwritten hourly).
- **NOAA flares** are derived from radio-blackout probabilities (R1-R2 ~
  M-class, R3+ ~ X-class), not a direct flare-class probability. The
  forecast category is the highest class with probability >= 50%, so NOAA
  will almost always forecast `Below M`; accuracy mostly reflects how often
  flares occur. A "always Below M" baseline would show whether any source
  adds skill.
- **Met Office** forecasts are prose. The geomagnetic and flare categories
  take the strongest level named anywhere in the four-day text, including
  "slight chance", so they overstate (about three quarters of days came out
  G1 or higher in the first five months of data) and are not comparable with
  the other sources. The flare parser only recognises "M-class"/"X-class"/
  "C-class" wording, not "Moderate-class". The proton flag uses the Energetic
  Particles section only. Treat Met Office Kp and flare scores with caution
  until a Day-1-only parser exists.
- **SIDC** proton wording other than "Quiet" ("Warning condition", "Event in
  progress") is left blank rather than guessed, so those days are not scored
  for protons. Check `sidc.be/robots.txt` and terms of use before running
  this unattended long-term.
- **Ground truth is NOAA's own observation feeds** for all four sources, so
  the comparison inherits NOAA's definitions (GOES X-ray class boundaries,
  the 10 pfu S1 threshold).
- Sample size matters: quiet-period accuracy is high everywhere. Let it run
  through active periods before drawing conclusions.

## One-off maintenance

`scripts/reparse_metoffice_proton.py` re-derives the Met Office
`proton_expected` column in `data/forecasts.csv` from the stored summary
text with the corrected parser. Run it once (locally, or with the
"Re-parse Met Office proton history" workflow) after updating the scripts.

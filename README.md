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
  overwritten hourly). If both GFZ feeds are temporarily unavailable, the
  daily collection continues and leaves the existing GFZ reference values
  unchanged.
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

## scorecard.csv has one row per forecast source, rebuilt from scratch each run. Here is what each column means and what your numbers show.

Column	Meaning
source	The forecast provider.

n_scored_days	Forecast days with a matching observed day where at least one of Kp, flares or protons could be scored for that source. It is not the denominator of the accuracy columns, because each variable has its own count, which the file doesn't show.

geomag_accuracy	Share of days where the forecast category exactly matched the observed one (Quiet, Unsettled, Active, G1 to G5). Observed is the day's maximum Kp. A near miss, such as Active against G1, counts as wrong.

geomag_underforecast_rate	Share of days where the forecast category was lower than the observed one, meaning the storm was stronger than forecast. Overforecast isn't shown, but it equals 1 − accuracy − this column.

flare_accuracy	Share of days where the forecast flare bin matched the observed bin (Below M, M, X). Observed is the peak GOES X-ray class of the day.

flare_underforecast_rate	Share of days where the observed flare bin was higher than forecast.

proton_hits	An S1+ proton event was forecast and an S1+ alert occurred.

proton_misses	No event was forecast, but one occurred.

proton_false_alarms	An event was forecast but didn't occur.

proton_correct_rejections	No event was forecast and none occurred.

Observed (proton_event_s1plus)

The reference definition is NOAA's: a Solar Radiation Storm starts when the flux of protons at energies of 10 MeV or more reaches 10 proton flux units (pfu). The S-scale levels sit at 10, 100, 1,000, 10,000 and 100,000 pfu, so "S1+" means 10 pfu or more at 10 MeV or above. woc.noaa.gov

The pipeline doesn't test flux itself. observed_proton_event scans alerts.json for alerts whose issue date (UTC) is the target day. It returns True when the message text contains:

one of "RADIATION STORM", "10PFU", " S1", " S2" or " S3", and
one of "WARNING", "ALERT" or "EXCEEDED".

Any other day is False, including a day with no alerts. The cell is blank only if alerts.json can't be fetched.

I haven't looked at real alerts.json messages, so these keyword rules are untested against actual text. There are three known weaknesses:

Warnings count as events. NOAA issues a warning when it expects the flux to reach 10 pfu, but issues an alert only once the exceedance is confirmed. Because "WARNING" is accepted, an expected event that never happened could be logged as True. Cancellation messages may do the same, which I haven't verified. spaceweather
Events that cross midnight. A storm continuing into the next day counts only if a new alert is issued that day.
S4 and S5 are caught only if the text says "radiation storm".

Forecast (proton_expected)

Source	proton_expected is True when
NOAA	the "S1 or greater" probability for the target day in 3-day-forecast.txt is 50% or more (raw % in proton_probability_pct)
Met Office	a sentence in the Energetic Particles section names S1–S5 or "radiation storm" as likely, probable, ongoing, declining or "will reach", and has no "chance", "unlikely", "below S1" or negation. Otherwise False; blank if there is no text.
SIDC	never. "Quiet" gives False, and any other wording ("Warning condition", "Event in progress") is left blank, so it isn't scored.
GFZ	no proton forecast

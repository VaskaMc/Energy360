# ml/: synthetic bench, real-building check, cause ranker, day-part calibrator

Everything here measures the live e360 path (`backend/analysis.py::analyze()`):
`e360/ingest` → `e360/run.regularize` → `detector_v2.run_oof_12m` → `e360/run.findings`.
`ml/engine.py` runs those same steps without Excel and the API.

## Commands

Data files are git-ignored and stay outside the repo. The default location is
`~/dev/fullstack-projects/socar-energy-hackathon/data/`; set `E360_DATA_DIR` to change it.
Outputs go to `ml/data/`, which is also git-ignored.

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
PY=.venv/bin/python

# 1. Clean source year from dataset 1, plus one sample synthetic year (about 10 s)
$PY -m ml.synth --rebuild --seed 0

# 2. Bench the current engine on 1500 synthetic years (seed % 5 == 0 is the held-out test split).
#    The first run computes and caches the OOF baselines: about 35 min on 10 cores.
#    Later runs reuse the cache and take seconds.
$PY -m ml.bench --n 1500 --tag current

# 3. Train the cause ranker on the train split. Writes e360/models/cause_hgb.joblib (about 30 s)
$PY -m ml.train_cause --bench current

# 4. Bench the new engine (learned cause ranking) on the test split
$PY -m ml.bench --n 1500 --test-only --model --tag new_test

# 5. Threshold search on the train split, then check the winner on the test split
$PY -m ml.tune --trials 60 --sub 400                       # unconstrained
$PY -m ml.tune --trials 45 --sub 400 --constrained --start ml/data/start.json --tag _c
$PY -m ml.bench --n 1500 --test-only --params ml/data/best_params_c.json --tag tuned_test

# 6. Per-file baseline selection (V2 / HGB / average) on the test split (about 4 min)
$PY -m ml.bench --n 1500 --test-only --select --tag select_test

# Time analyze() on dataset 1 and print its table
$PY -m ml.time_analyze

# 7. Real buildings (BDG2, about 195 MB; needs `pip install holidays`)
$PY -m ml.bdg2 fetch
$PY -m ml.bdg2 run --n 400 --per-site 25 --k 5 --tag v1     # 322 buildings × 5 planted years; ~25 min on 12 cores, ~5 min once the baselines are cached
# 8. Day-part calibrator: synthetic train split + BDG2 train buildings. Writes e360/models/part_hgb.joblib (~1 min with caches)
$PY -m ml.train_parts --bdg2
```

All seeds are fixed. The generator, bench and training are deterministic for a given
scikit-learn version (1.9.1).

## Synthetic years (`ml/synth.py`)

1. **Clean year.** We run the engine on dataset 1 and remove what it finds. Hours in runs,
   spikes and 24-hour findings are replaced by the OOF expectation plus a clean residual
   resampled from the same (day type, hour). Cross-regime findings have their measured
   excess subtracted. This is done twice. One small residual row (241 kWh) is left.
2. **Generator model.** A full-year least-squares fit of the V2 design matrix gives
   E(regime, hour, temperature, occupancy). The residual r = clean − E keeps the building's
   real, autocorrelated noise.
3. **Per-year variation:**
   - building scale 0.5–2×
   - work start and end each shifted by −2…+2 h (the workday expectation and occupancy are time-warped)
   - temperature offset ±3 °C, with the load re-evaluated through E so heating and cooling respond physically
   - occupancy ×0.6–1.4
   - noise ×0.6–1.8
   - 0–4 extra declared holidays
4. **Injection.** Each year gets 1–5 anomalies from 16 types, each with ground truth
   (type, cause class, start, end, part of day, kWh). Magnitudes are 5–60 % of the affected
   hours' expectation; spikes are 40–100 % for 1–3 h.

| type | part of day | cause class |
|---|---|---|
| night_vent / night_cooling / night_heating | gecə (all days) | NIGHT_LEFT_ON / NIGHT_COOLING_ON / NIGHT_HEATING_ON |
| weekend_setback (3–10 weeks) | qeyri-iş günü | NONWORK_SETBACK |
| holiday_on | qeyri-iş günü | HOLIDAY_NOT_SETBACK |
| early_start / evening_overrun | səhər tezdən / axşam | EARLY_START / EVENING_OVERRUN |
| allday_override (2–12 d) | bütün gün | ALLDAY_ON |
| chiller_fault_block (hot, ∝ cooling) | iş saatları | CHILLER_FAULT |
| chiller_ramp (warm, growing) | iş saatları | CHILLER_DEGRADATION |
| heating_overrun (cold, ∝ heating) | iş saatları | HEATING_OVERRUN |
| changeover (12–26 °C, flat) | iş saatları | CHANGEOVER_OVERLAP |
| plug_heaters (cold, from 09:00) | iş saatları | PLUG_HEATERS |
| single_day (5–10 h) | iş saatları | ONE_OFF |
| spike (1–3 h) | from its hour | SPIKE |
| baseload_creep (30–120 d ramp) | bütün gün | BASELOAD_CREEP (new class) |

## Jury scoring (`ml/bench.py::score`)

- The table holds at most 25 rows: the largest findings, the same rows as `analyze()`.
- A row matches a truth if:
  - its period overlaps the truth;
  - its length is ≤ 2× the truth's length;
  - its part of day is identical.
- Rows that split one truth are merged and their kWh summed. The merged span must also be ≤ 2×.
- kWh within ±30 % of the truth earns the bonus.
- Every row not used by a match counts as a false row.
- The tuning objective per year is found + 0.5·kWh-ok − 0.25·false rows. The weights are our
  assumption; the jury's are not published.

## Real buildings and day-part calibration (server run, 8 Dec 2026)

### Real-building check (`ml/bdg2.py`)

The synthetic bench builds every year from one building. To see how the engine does on other
buildings, we took real meter years from **BDG2** (Building Data Genome 2: Miller et al.,
*Scientific Data* 7, 368, 2020; CC BY-SA 4.0). The data stays outside git and is used only for
measurement.

- **Buildings:** 322 offices and education buildings from 16 sites (US, UK, Ireland), with at most 25 per site.
  Each one-year electricity series has ≥ 97 % of hours present, no meter stuck for more than 48 h, and the site's air temperature.
  Workdays are Mon–Fri minus national holidays. Occupancy is the schedule proxy that `analyze()` uses
  for files without it.
- **Planted waste:** 5 planted years per building. Each gets 1–5 anomalies from the same injector and magnitudes as the
  synthetic bench, sized against the engine's expectation and **added on top of the untouched real meter**.
  The building's own faults, holidays and noise stay in.
- **Scoring:** jury rules against the planted truths. A row that matches no planted truth is *own* if it
  overlaps a row the engine also finds on the untouched year, with the same part of day; that is a real issue of the
  building, not counted. Otherwise it is *false*.
- **Held-out split:** every fifth building (65 buildings, 325 years, 975 anomalies). It is never used for training.

### Day-part calibrator (`e360/parts.py`, `ml/train_parts.py`)

On both benches the biggest loss was the part of day. A unit left on at night was found as a workday-night run
*and* a non-working-day run. A slow base-load creep was caught on non-working days first. Each such
case is a miss plus a false row. The calibrator works on each run's period:

1. It measures the residual in six day-parts: workday night, early morning, working hours and evening, plus non-working-day night and day.
2. It turns that into a scale-free profile: the share of the largest mean kW, and the z.
3. A calibrated gradient-boosting classifier maps the profile to the official part.
4. A run is relabelled only at p ≥ 0.6 (set beforehand, not tuned on test).
5. Its hours and kWh are recounted for the new part.
6. Pieces that a relabel puts in the same part and period are merged.

`detect.DEFAULTS["part_cal"] = 0` switches it off.

Two models were trained: one on the synthetic train split only, and one also on the BDG2 train buildings
(9 477 rows). **The second one is deployed.**

### Held-out results

The three columns of each table are: no calibrator, the calibrator trained on synthetic years only, and the calibrator trained on synthetic + BDG2 (deployed).

**Real buildings, BDG2 held-out split (65 buildings, 975 planted anomalies):**

| | no calibrator | synthetic only | synthetic + BDG2 (deployed) |
|---|---|---|---|
| recall (jury rules) | 0.398 | 0.463 | **0.550** |
| any-part recall | 0.681 | 0.673 | 0.676 |
| kWh ±30 % of all truths | 0.200 | 0.248 | **0.304** |
| kWh ±30 % of found | 0.503 | 0.537 | 0.552 |
| false rows / year | 2.63 | **1.99** | 2.44 |
| own rows / year | 14.4 | 12.9 | 13.1 |
| objective (found + 0.5·kWh-ok − 0.25·false) | 0.836 | 1.263 | **1.495** |
| cause top-1 (ranker, all buildings) | 0.865 | 0.846 | 0.842 |

**Synthetic held-out split (300 years, 935 anomalies):**

| | no calibrator | synthetic only | synthetic + BDG2 (deployed) |
|---|---|---|---|
| recall | 0.759 | **0.790** | 0.778 |
| kWh ±30 % of all truths | 0.616 | **0.634** | 0.633 |
| kWh ±30 % of found | 0.811 | 0.802 | **0.814** |
| false rows / year | 3.77 | **3.10** | 3.26 |
| objective | 2.385 | **2.678** | 2.594 |
| cause top-1 / top-3 (ranker) | 0.942 / 0.999 | 0.934 / 0.999 | 0.934 / 0.999 |

Paired bootstrap, 95 % intervals (BDG2 resampled by building, synthetic by year):

| comparison | BDG2 recall | BDG2 false rows/yr | synthetic recall | synthetic false rows/yr |
|---|---|---|---|---|
| deployed vs no calibrator | **+15.2 pt** [+12.0, +18.2] | −0.19 [−0.34, −0.04] | +1.8 pt [+0.6, +3.0] | −0.50 [−0.59, −0.42] |
| synthetic-only vs no calibrator | +6.5 pt [+3.9, +9.0] | −0.64 [−0.91, −0.39] | +3.1 pt [+1.7, +4.5] | −0.67 [−0.77, −0.57] |
| deployed vs synthetic-only | +8.7 pt [+6.1, +11.3] | +0.45 [+0.21, +0.72] | −1.3 pt [−2.4, −0.2] | +0.17 [+0.10, +0.23] |

- **Why the BDG2-trained model ships:**
  - Both calibrators beat no calibrator on both held-out sets.
  - The one that also saw real buildings gains 8.7 recall points on buildings it never saw.
  - It gives up 1.3 points on the synthetic years, which all come from one building.
  - To switch, retrain without `--bdg2` (deterministic, ~1 min).
- **Dataset 1:** the table is unchanged (8 rows, 89 874 kWh, same parts and dates), and
  `backend.check_robust` passes 24/24.
- **Real buildings are much harder than our synthetic years:** recall is 0.55 vs 0.78, and kWh is ±30 % for only half of the found anomalies.
  - The remaining part-of-day misses are mostly planted anomalies that the engine merges into a long
    "bütün gün" row together with the building's own issues.
  - Spikes (0.11), single days (0.29) and holiday-not-set-back (0.20) are rarely found on
    real meters. The holiday case is partly our protocol: many US campuses work on some federal holidays, which we mark as non-working.
- **Same caveat as the synthetic bench:** the planted anomalies and their cause labels are our generator's definitions; only
  the meters, weather, schedules and the buildings' own faults are real.

## Results (server run, 7 Dec 2026)

The full pipeline above ran on a 12-core server; its outputs are in `ml/data_server/`
(not in git) and the trained ranker is `e360/models_server/cause_hgb.joblib`
(sha256 `af4ce6ef…f321e4`). All numbers are from the **held-out test split**: seeds
with seed % 5 == 0, 300 synthetic years, 935 injected anomalies. "Current" is
`bench_current` limited to those seeds. Every configuration ran on the same 300 years with
identical truths, so the comparisons are paired.

### Detection and cause accuracy

| configuration | recall (found) | any-part recall | kWh ±30 % of found (n) | kWh ±30 % of all truths | false rows / year | rows / year | objective | cause top-1 | cause top-3 |
|---|---|---|---|---|---|---|---|---|---|
| current engine (defaults, rule causes) | **0.759** (710) | 0.831 | **0.811** (576) | 0.616 | 3.77 | 6.40 | 2.385 | 0.746 | n/a (one cause) |
| + learned cause ranker (`new_test`) | 0.759 (710) | 0.831 | 0.811 (576) | 0.616 | 3.77 | 6.40 | 2.385 | **0.942** | **0.999** |
| tuned thresholds (`best_params_c`, `tuned_test`) | 0.749 (700) | 0.817 | 0.814 (570) | 0.610 | **2.70** | 5.28 | **2.609** | 0.761 | n/a |
| tuned v1 (`params/tuned_constrained_v1`) | 0.748 (699) | 0.820 | 0.811 (567) | 0.606 | 3.21 | 5.76 | 2.472 | 0.734 | n/a |
| per-file baseline selection (`select_test`) | 0.758 (709) | 0.847 | 0.817 (579) | 0.619 | 4.52 | 7.17 | 2.198 | 0.742 | n/a |

- **Recall** follows the jury rules: overlap, length ≤ 2× and the exact part of day. So it already is part-of-day-exact recall.
  **Any-part recall** relaxes only the part-of-day condition (same `bench.score`, with each row's
  part set to the truth's part). The gap, 7.2 points for the current engine, is anomalies
  found at the right time with the wrong part of day.
- **Objective** = found + 0.5·kWh-ok − 0.25·false rows per year. These are our weights; the jury's are not published.
- **Cause accuracy:** for each found truth, the matched row with the largest kWh. Without the
  model a row carries a single rule cause, so top-3 equals top-1. The ranker applied to the
  rows of the other configurations gives top-1 0.943 (tuned), 0.939 (tuned v1) and 0.941
  (selection).

Paired against the current engine (truths gained/lost; 95 % bootstrap CI over years):

| configuration | found +/− | kWh-ok +/− | Δ recall | Δ false rows / year |
|---|---|---|---|---|
| cause ranker | +0 / −0 | +0 / −0 | 0 | 0 |
| tuned thresholds | +29 / −39 | +32 / −38 | −1.07 pt [−2.87, +0.73] | −1.07 [−1.24, −0.91] |
| tuned v1 | +24 / −35 | +30 / −39 | −1.18 pt [−2.85, +0.55] | −0.55 [−0.71, −0.39] |
| baseline selection | +42 / −43 | +62 / −59 | −0.11 pt [−2.20, +1.80] | +0.76 [+0.52, +0.99] |

On the train split, the constrained search's winner did not lose recall (0.728 vs 0.726 on
1200 years). On the test split it did. The constraint margin is within noise.

### Recall by anomaly type (test split)

| type | n | current recall | current kWh-ok | tuned recall | selection recall |
|---|---|---|---|---|---|
| allday_override | 49 | 0.73 | 0.71 | 0.78 | 0.78 |
| baseload_creep | 65 | 0.62 | 0.25 | **0.46** | 0.66 |
| changeover | 71 | 0.89 | 0.76 | 0.87 | 0.92 |
| chiller_fault_block | 66 | 0.88 | 0.74 | 0.88 | 0.89 |
| chiller_ramp | 56 | 0.89 | 0.80 | 0.93 | 0.89 |
| early_start | 47 | 0.53 | 0.38 | 0.53 | 0.47 |
| evening_overrun | 61 | 0.57 | 0.34 | 0.61 | 0.64 |
| heating_overrun | 47 | 0.96 | 0.81 | 0.98 | 0.98 |
| holiday_on | 60 | 0.83 | 0.80 | 0.88 | 0.83 |
| night_cooling | 51 | 0.82 | 0.69 | 0.78 | 0.75 |
| night_heating | 65 | 0.72 | 0.60 | 0.77 | 0.66 |
| night_vent | 54 | 0.78 | 0.63 | 0.76 | 0.74 |
| plug_heaters | 63 | 0.94 | 0.75 | **0.86** | 0.95 |
| single_day | 55 | 0.89 | 0.75 | **0.82** | 0.85 |
| spike | 67 | 0.24 | 0.16 | 0.22 | 0.27 |
| weekend_setback | 58 | 0.91 | 0.78 | 0.93 | 0.88 |

The weakest types are the same in every configuration: spikes (0.24), early start (0.53),
evening overrun (0.57) and baseload creep (kWh-ok 0.25).

The cause ranker vs the rules, top-1 per true class on the current rows (n = 710):

- **Largest gains:** BASELOAD_CREEP 0.00 → 0.98 (a new class the rules cannot output),
  NONWORK_SETBACK 0.47 → 1.00, CHILLER_FAULT 0.43 → 0.88, SPIKE 0.31 → 0.88 (n = 16),
  CHILLER_DEGRADATION 0.68 → 0.92, NIGHT_LEFT_ON 0.45 → 0.69.
- **Losses:** NIGHT_HEATING_ON 1.00 → 0.91, PLUG_HEATERS 1.00 → 0.97.
- **Without BASELOAD_CREEP:** 0.791 → 0.940.
- **Disagreements:** the rules are right and the model wrong on 15 rows; the reverse on 154.
- **Calibration** (top-1 p vs accuracy):

  | top-1 p | rows | accuracy |
  |---|---|---|
  | 0.5–0.6 | 36 | 0.61 |
  | 0.6–0.8 | 79 | 0.81 |
  | 0.8–0.9 | 92 | 0.95 |
  | > 0.9 | 494 | 0.998 |

### Dataset 1 (real file)

`ml.time_analyze` on the server (with the cause ranker) gives the same table as production:
8 findings, 89 874 kWh, identical periods and kWh. `analyze()` took 10.8 s on the first call
and 8.4 s on the second. On a laptop, `analyze()` takes 2.1 s with rules and 2.7 s with the
ranker (3.4 s on the first call, which loads the model).

The ranker changes 3 of the 8 cause labels. The probabilities below are the server's; a laptop run differs by at most 0.02:

| period | part | kWh | rules | ranker (p) |
|---|---|---|---|---|
| 23 Jun–16 Jul | iş saatları | 21 579 | CHILLER_DEGRADATION | CHILLER_FAULT 0.50 / CHILLER_DEGRADATION 0.49 |
| 25 Aug–26 Sep | iş saatları | 19 116 | CHANGEOVER_OVERLAP | CHILLER_DEGRADATION 0.76 / CHANGEOVER_OVERLAP 0.19 |
| 13–20 Aug | iş saatları | 4 384 | CHILLER_FAULT | CHILLER_DEGRADATION 0.58 / CHILLER_FAULT 0.40 |

The other five labels are unchanged: NONWORK_SETBACK 0.96, CHANGEOVER_OVERLAP 0.96,
HEATING_OVERRUN 0.79, PLUG_HEATERS 0.96 and 0.71. The first row is a coin flip. The
model trained on the earlier local partial run (`e360/models/cause_hgb.joblib`, different
file) calls it CHILLER_DEGRADATION 0.65, so that label is not stable across retraining.

What the other configurations do on dataset 1:

- **Tuned thresholds (both sets):** 9 rows, 89 470 / 89 473 kWh.
  - 7 Apr–2 May (12 228) narrows to 8–30 Apr (11 524).
  - The whole-year qeyri-iş günü row rises to 18 101 / 18 103.
  - A new row appears: 1–31 Jul axşam, 237 kWh (EVENING_OVERRUN). The default engine also finds it but drops it under the
    240 kWh floor (2e-4 × 1 199 913 kWh). `floor_rel` 1.97e-4 lowers the floor to 236.5 kWh.
  - Without ground truth we cannot call these an improvement. The new row is marginal.
- **Unconstrained "precision" set** (`best_params.json`): splits the whole-year qeyri-iş
  günü row into Jan–May (9 548) and Sep–Dec (6 008) and totals 86 941 kWh. It was not
  benched on the test split in this run.
- **Baseline selection:** keeps V2 on dataset 1, with no change. CV(RMSE): V2 0.119, average 0.166,
  HGB 0.240. It costs about 3 s more (`hgb_oof`). Forcing HGB or the average would reshape the
  table: 23 Jun–15 Jul drops to 12 467 / 16 671, and 12–30 Nov becomes a bütün gün row.

### Cause label policy (which class `cause_class` shows)

The table shows these policies scored on the same 710 found test anomalies, using each
anomaly's largest matched row and the server model. No retraining.

| policy | label top-1 | excluding BASELOAD_CREEP (n = 670) | labels that differ from the rule |
|---|---|---|---|
| (a) rules only | 0.746 (530) | 0.791 | 0 % |
| (b) ranker only | 0.942 (669) | 0.940 | 24.5 % |
| (c) ranker if top p ≥ 0.5, else rule | 0.944 (670) | 0.942 | 23.4 % |
| **(c) ranker if top p ≥ 0.6, else rule** | **0.939 (667)** | **0.937** | 21.0 % |
| (c) ranker if top p ≥ 0.7, else rule | 0.925 (657) | 0.922 | 18.9 % |
| (c) ranker if top p ≥ 0.8, else rule | 0.908 (645) | 0.905 | 16.6 % |
| (d) ranker only if p ≥ T and the rule class is not in the ranker's top 2 (T 0.5 / 0.6 / 0.7 / 0.8) | 0.818 / 0.814 / 0.809 / 0.806 | 0.846 / 0.842 / 0.836 / 0.833 | 6–8 % |

Why (d) fails and where (c) should cut:

- When the rule class is the ranker's #2 and the two disagree (118 rows), the ranker is right 101 times and the
  rule 13. So "rule in the top 2" does not mark a real tie, and (d) throws away most of the gain.
- Disagreements by the ranker's top p:

  | ranker top p | rows | ranker right | rule right |
  |---|---|---|---|
  | < 0.6 | 25 | 12 | 10 |
  | 0.6–0.7 | 15 | 12 | 2 |
  | 0.7–0.8 | 16 | 14 | 2 |
  | ≥ 0.8 | 118 | 116 | 1 |

  Below 0.6 it is a coin flip; from 0.6 up the ranker is clearly better.
- Scoring every matched row instead of the largest (n = 790) gives the same ordering:
  (b) 0.928, (c) at 0.6 0.922, (a) 0.715.

**Adopted: (c) with T = 0.6** (`classify.RANKER_MIN_P`). It costs 2 of 710 labels against
ranker-only. On those coin-flip cases it keeps the hand-written, explainable class, which does
not change with retraining. `detail.cls_source` records which label was used.

A re-run of the 300 test years with the patched code confirms the numbers. The bench now
reports `label` = 0.939 (the shown class) next to the ranker's top-1 of 0.942 and top-3 of 0.999.
Detected rows are identical to `bench_current`.

Dataset 1. The rule and ranker columns are the same at both thresholds; the p values are from the server log:

| period | part | kWh | rule | ranker top 3 (p) | shown, T = 0.6 | shown, T = 0.7 |
|---|---|---|---|---|---|---|
| 23 Jun–16 Jul | iş saatları | 21 579 | CHILLER_DEGRADATION | CHILLER_FAULT 0.50, CHILLER_DEGRADATION 0.49, CHANGEOVER_OVERLAP 0.00 | CHILLER_DEGRADATION (rule) | CHILLER_DEGRADATION (rule) |
| 25 Aug–26 Sep | iş saatları | 19 116 | CHANGEOVER_OVERLAP | CHILLER_DEGRADATION 0.76, CHANGEOVER_OVERLAP 0.19, CHILLER_FAULT 0.03 | CHILLER_DEGRADATION (ranker) | CHILLER_DEGRADATION (ranker) |
| 1 Jan–31 Dec | qeyri-iş günü | 18 036 | NONWORK_SETBACK | NONWORK_SETBACK 0.96, BASELOAD_CREEP 0.01, HOLIDAY_NOT_SETBACK 0.01 | NONWORK_SETBACK | NONWORK_SETBACK |
| 7 Apr–2 May | iş saatları | 12 228 | CHANGEOVER_OVERLAP | CHANGEOVER_OVERLAP 0.96, CHILLER_FAULT 0.01, CHILLER_DEGRADATION 0.01 | CHANGEOVER_OVERLAP | CHANGEOVER_OVERLAP |
| 12–28 Nov | iş saatları | 8 489 | HEATING_OVERRUN | HEATING_OVERRUN 0.79, PLUG_HEATERS 0.17, CHANGEOVER_OVERLAP 0.01 | HEATING_OVERRUN | HEATING_OVERRUN |
| 21–31 Jan | iş saatları | 4 905 | PLUG_HEATERS | PLUG_HEATERS 0.96, HEATING_OVERRUN 0.02, CHILLER_FAULT 0.01 | PLUG_HEATERS | PLUG_HEATERS |
| 13–20 Aug | iş saatları | 4 384 | CHILLER_FAULT | CHILLER_DEGRADATION 0.58, CHILLER_FAULT 0.40, CHANGEOVER_OVERLAP 0.01 | CHILLER_FAULT (rule) | CHILLER_FAULT (rule) |
| 4–6 Nov | iş saatları | 1 135 | PLUG_HEATERS | PLUG_HEATERS 0.71, CHANGEOVER_OVERLAP 0.04, CHILLER_FAULT 0.03 | PLUG_HEATERS | PLUG_HEATERS |

At T = 0.6 only one dataset-1 label changes from production: 25 Aug–26 Sep goes from CHANGEOVER_OVERLAP to
CHILLER_DEGRADATION. The 13–20 Aug row (0.58) sits just under the threshold.

### Recommendation

The adoption rule: held-out recall and kWh-within-30 % must be ≥ current, and false rows must
not rise materially.

1. **Adopt the learned cause ranker.** Detection is identical: the same 1 920 rows (period,
   part, kWh) and 0 truths gained or lost. Cause top-1 rises from 0.746 to 0.942 (0.791 → 0.940 without
   the new class). Use the server model (`e360/models_server/cause_hgb.joblib`, sha256
   `af4ce6ef…`). It produced the test numbers. Use it with the label policy below (commit
   767851c): the ranker's cause becomes `cause_class` only at p ≥ 0.6; otherwise the rule
   class stays. `causes` always carries the ranker's top 3.
2. **Do not adopt the tuned thresholds** (neither `best_params_c` nor `tuned_constrained_v1`).
   - Recall is below current: 0.749 / 0.748 vs 0.759.
   - kWh-ok over all truths is below current: 0.610 / 0.606 vs 0.616.
   - They lose baseload creep, plug heaters and single days.
   - They do cut false rows by 1.07 per year, and they lead on our objective. If the jury turns
     out to penalise extra rows heavily, revisit `best_params_c`; the recall loss is not
     statistically significant (CI −2.9…+0.7 pt).
3. **Do not adopt per-file baseline selection.** Recall is −1 anomaly, kWh-ok is +3, but false rows
   rise by 0.76 per year (CI +0.52…+0.99) and each file costs about 3 s more. It changes nothing on dataset 1.

### Merging the cause ranker into the team repo

Merge exactly these pieces:

- `git cherry-pick 120cd4f eb5b628 767851c`. They bring these runtime files:
  - `e360/causes.py` (new)
  - `e360/classify.py`: rule class kept in `detail.rule_cls`, learned ranking, `BASELOAD_CREEP` class,
    label policy `RANKER_MIN_P = 0.6`
  - `e360/detect.py`: `Finding.causes`, and `DEFAULTS`/`params()` (the defaults equal the old hard-coded values)
  - `e360/run.py`: `params` and `use_model`
  - `backend/analysis.py`: `causes` in each episode
  - `backend/main.py`: model tag `cause-hgb1`
  - `requirements.txt`: `scikit-learn==1.9.1`, `joblib>=1.3`

  The commits also bring `ml/` and `e360/baselines.py`. Neither is used at runtime.
- Expected conflicts: `.gitignore` (keep both sides) and `requirements.txt` (keep
  `onnxruntime` and add the two lines). 767851c applies cleanly.
- Add `e360/models/cause_hgb.joblib`, copied from `e360/models_server/cause_hgb.joblib` (3.4 MB). It is not in git yet.
- A scratch clone of the team repo (main 96d998f) was tested this way. `analyze()` on
  dataset 1 gave 8 findings and 89 874 kWh, with the T = 0.6 labels above.

Not merged: `ml/data_server/best_params*.json`, `ml/params/*.json` as defaults, and wiring `baselines.select`
into `analyze()`.

### Weaknesses

- Every test anomaly comes from our own generator (`ml/synth.py`), injected into a cleaned
  copy of dataset 1 itself. The split is held out by seed, not by generator or by building.
- The cause labels are the generator's definitions. For example, night cooling vs night heating vs
  "left on" is decided by the generator's temperature rule. A top-1 of 0.94 says the ranker
  learned those definitions. Treat it as an upper bound for real buildings. The rule
  classifier is equally unvalidated on real labels.
- The clean year was made by removing what the engine itself finds, so whatever the engine
  cannot see stays in the "normal" year. That flatters recall.
- Dataset 1 has no ground truth. The only real-data check is that detection is unchanged.
- The ranker was trained on rows from the default thresholds. Retrain it if thresholds change.
- Sampling noise: with 935 truths, the 95 % interval on recall is about ±2.7 pt (binomial).
  The paired comparisons above are tighter but still include zero for the recall changes.
- The ranker needs scikit-learn 1.9.1. If it is missing or a different version fails to load the
  pickle, `causes._load` falls back to the rules without an error.

## Early-warning replay: honest (causal) vs the old replay (8 Dec 2026)

`GET /api/analyses/{id}/early-warning` answers "if Energy360 had been running, when would it have alarmed, and how
much waste could have been avoided?" The old replay leaked the future in two ways. Its residuals came from the
stored baseline, which is out-of-fold: the model for March was trained on the other 11 months, including the months
after March. Its CUSUM threshold `h` and sigma were chosen per file, against the final findings of the whole year.
Since 8 Dec, `backend/forecast.py::early_warning` replays the year so that nothing at hour *t* uses data after *t*.
`ml/early_warning.py` measures both replays on planted waste.

```bash
$PY -m ml.early_warning synth --tune --sub 80 --procs 2   # choose the settings on 80 synthetic train years (~5 min)
$PY -m ml.early_warning synth --procs 2                   # held-out synthetic years, both replays (~1 min with cached baselines)
$PY -m ml.early_warning bdg2 --test-only --k 3 --procs 2  # BDG2 held-out buildings, cold start and with 2016 history (~2 min)
$PY -m ml.early_warning org                               # the organizer's file, per finding
```

### What the causal replay does

- **Expectation:** the V2 design (per regime and hour intercepts, temperature, causal 24-h temperature, hinges at
  4–28 °C, occupancy). We add a temperature slope per (regime, hour) and a "first workday after a non-working day"
  shift (the building restarting after a weekend setback). It is refitted every midnight on past hours only (ridge).
  - We tried the engine's own design first. Fitted on winter only, its single temperature slope per regime is
    dominated by the big shoulder hours (07, 18, 19). Extrapolated into spring, it pushed predicted night load
    from 26 to 5 kWh.
  - Outside the temperatures already seen by an hour-of-day cell, the prediction is held at the edge of the seen
    range instead of extrapolated.
- **Self-cleaning:** hours above z = 3.5, and (day, regime) blocks with Σz/√n > 2.8 (detector_v2's rules), stay out
  of training. If a regime is flagged on 7 of its last 10 days, the quarantined hours are learned. Without this
  release, a first warm season that the model cannot know keeps it wrong for months. On train, no never-release setting got
  below 2.4 false alarms per year at any h up to 70 (the worst stayed at 25).
  - The cost: waste that runs for 10 days without being fixed becomes the new normal.
- **Sigma:** robust spread of the last 40 clean one-day-ahead errors of the same (regime, hour). It is honest
  out-of-sample error, from the past only.
- **Unseen weather:** an hour is judged only if ≥ 48 past training hours of its regime lie within ±2 °C. Otherwise
  it raises no alarm, and it is used for training without cleaning.
- **Warm-up:** 14 days with no alarm and no cleaning.
- **CUSUM:** one-sided, per regime, on judged hours, with k = 1 and h = 40.
- **Chronic non-working-day check:** a causal port of `find_nonwork_uplift`. At the end of each day, the
  non-working days of the last 21 days are compared with workday nights at the same weather, on daily means. The
  first version tested hourly values; their autocorrelation made it fire on a third of the train years.
- **How the settings were chosen:** on 80 synthetic train years. The objective was the largest avoidable-kWh
  share with ≤ 2 false alarms per year. Grid:
  - stage 1: release 5 / 7 / never × block z 2.8 / 5 × support 0 / 48, each with k ∈ {0.5, 1, 1.5} and 12 values of h;
  - stage 2: warm-up 14 / 21 / 28 × per-hour slope ridge 1 / 10.
- **Run time:** 0.33–0.44 s per request for a one-year file (route incl. DB load), so nothing is precomputed.

### Scoring (per planted anomaly; truth = injected kWh of every hour)

- **Alerted:** an alarm inside the anomaly's span, in one of its regimes. An alarm on its own hours wins. For
  non-working-day anomalies the chronic alarm also counts.
- **Lead:** alarm − first wasted hour.
- **Avoidable:** injected kWh from alarm + 24 h, over all injected kWh.
- **False alarm:** an alarm burst (alarms < 24 h apart are one burst) or a chronic alarm dated outside every planted
  anomaly ± 1 day, per year of monitoring (after the warm-up). On BDG2, alarms on the building's own clean-run
  findings are not counted.
- **Old replay:** its logic is reproduced verbatim (`ml/early_warning.py::leaky_alarms`), including its per-file h.

### Results (held-out data, never used to choose anything)

**Synthetic held-out split** (seed % 5 == 0: 300 years, 935 planted anomalies):

| | old replay (leaky) | causal, shipped (h = 40) | causal at the old false-alarm rate (h = 15)* |
|---|---|---|---|
| alerted at all | 82.7 % | **53.0 %** | 71.8 % |
| alerted within 1 / 3 / 7 days of onset | 55.4 / 62.1 / 68.1 % | **15.8 / 25.2 / 36.6 %** | 35.9 / 46.3 / 55.7 % |
| median lead (alarm − onset) | 0.2 days | **3.1 days** | 1.0 day |
| false alarms per year | 5.8 | **1.97** | 5.3 |
| avoidable kWh share (24 h reaction) | 83.8 % | **60.2 %** | 75.7 % |

\* The h = 15 column reads a frontier that was measured on the test years. It shows the cost at an equal
false-alarm rate; it was not used to choose h.

Paired bootstrap 95 % intervals (by year), causal − old:

| comparison | alerted | within 3 days | avoidable share | false alarms/yr |
|---|---|---|---|---|
| shipped (h = 40) | −32.6 to −26.5 pt | −39.9 to −33.8 pt | −26.8 to −20.7 pt | −4.6 to −3.1 |
| h = 15 | −13.9 to −7.8 pt | −18.9 to −12.9 pt | −10.1 to −6.1 pt | −1.3 to +0.2 |

**Real buildings, BDG2 held-out split** (65 buildings, 3 planted years each: 195 years, 585 anomalies). Settings
are unchanged from the synthetic train split. The cold-start replay judges each planted year on its own. The
history replay adds the building's untouched 2016 year before the planted 2017 year. Only 28 held-out buildings have
a usable 2016 year (≥ 97 % of hours, same filters as `ml/bdg2.py`).

| | old replay (leaky) | causal, cold start | causal, 2016 as history (28 bldg) |
|---|---|---|---|
| alerted at all | 88.4 % | **64.4 %** | 71.7 % (same 28: old 90.1 %, cold 64.0 %) |
| within 1 / 3 / 7 days | 62.4 / 70.8 / 77.9 % | **28.0 / 38.6 / 48.9 %** | 28.7 / 43.4 / 54.4 % |
| median lead | 0.1 days | **1.4 days** | 1.5 days |
| false alarms per year (own findings excluded) | 1.26 | **0.59** | 0.76 |
| avoidable kWh share | 90.9 % | **80.0 %** | 85.3 % (same 28: old 92.6 %, cold 80.1 %) |

Bootstrap by building, cold − old:
- alerted −27.8 to −19.7 pt;
- avoidable −15.7 to −7.9 pt;
- false alarms −0.94 to −0.41 per year.

History − cold on the 28 buildings: alerted +2.5 to +12.9 pt, avoidable −0.0 to +11.8 pt.

**Where the causal replay loses (synthetic, by type and onset month):**
- **Short events, almost nothing:** spikes 3 % alerted (old 52 %), single days 7 % (80 %). Their avoidable kWh
  is 0 for both replays: the event is over before alarm + 24 h.
- **Small schedule faults, little:** evening overrun 20 % (59 %), early start 15 % (23 %).
- **Big, long faults, most of it:**
  - all-day override 96 % (100 %);
  - chiller ramp 88 % (98 %);
  - weekend setback 86 % (95 %);
  - chiller fault 77 % (96 %).
- **Spring onsets cost the most:** March–April onsets have 33–34 % of kWh avoidable (old 73–80 %): this is the
  model meeting its first mild season. June–August onsets have 67–75 % (old 85–87 %).

### Dataset 1 (the organizer's file), per finding

| # | finding | period | kWh | old alarm (lead) | old avoidable | causal alarm (lead) | causal avoidable |
|---|---|---|---|---|---|---|---|
| 1 | chiller degradation | 23.06–16.07 | 21 579 | 23.06 13:00 (0.5 d) | 20 408 | 25.06 11:00 (2.5 d) | 18 809 |
| 2 | chiller degradation | 25.08–26.09 | 19 116 | 25.08 11:00 (0.5 d) | 18 256 | none (missed) | 0 |
| 3 | non-working days not set back | whole year | 18 036 | 25.01 00:00 (24 d) | 16 487 | 21.01 23:00 (21 d) | 16 628 |
| 4 | heating/cooling overlap | 07.04–02.05 | 12 228 | 08.04 16:00 (1.7 d) | 11 120 | none (missed; 45 % of its hours in unseen weather) | 0 |
| 5 | heating overrun | 12.11–28.11 | 8 489 | 12.11 09:00 (0.4 d) | 7 525 | 14.11 14:00 (2.6 d) | 5 742 |
| 6 | plug heaters | 21.01–31.01 | 4 905 | 21.01 11:00 (0.5 d) | 4 264 | 27.01 17:00 (6.7 d) | 1 673 |
| 7 | chiller fault | 13.08–20.08 | 4 384 | 13.08 14:00 (0.6 d) | 3 396 | none (missed) | 0 |
| 8 | plug heaters | 04.11–06.11 | 1 135 | 05.11 11:00 (1.5 d) | 362 | none (missed) | 0 |
| | **total** | | **89 874** | 8 of 8 alarmed | **81 818 (91 %)** | **4 of 8 alarmed** | **42 852 (48 %)** |

- **No false alarms on dataset 1:** the causal replay raises none outside the findings; the old replay raised 2.
- **Why the August chiller findings are missed:** the June–July chiller degradation ran for more than 10 days
  without being fixed, so it was learned as the new normal. A degraded chiller in August then looks normal.
  - In real use, the operator's answer to the June alarm ("waste" vs "not waste") should decide whether those
    hours are learned.
  - We did not simulate that: it would need labels the replay cannot know.

### Caveats

- **The synthetic years come from dataset 1:** they share its weather year (shifted ±3 °C), schedule shape and
  noise. The settings were therefore chosen on years that resemble the file being replayed: on its noise, not on its
  anomalies or findings. BDG2 is the independent check: the settings were never tuned there, and the causal replay
  holds up (64 % alerted, 80 % avoidable, 0.6 false alarms per year).
- **Every replayed year starts cold** (BDG2 history set-up aside). One year of history lifts BDG2 from 64 % to
  72 % alerted. A building monitored for a second year should look like that column, not the cold-start one.
- **The release rule trades misses for fewer false alarms:** waste left unfixed for ~10 days is learned. The
  avoidable figure assumes a reaction within 24 h of the alarm. It does not model a building that keeps wasting.
- **Planted waste is our generator's**, on both benches.
- **Tuning used 80 train years and a small grid**, run with 2 processes on a shared laptop.
- **The leaky replay's false-alarm rate here is against planted truth.** Against its own findings it was ≤ 2 per
  year by construction.

## Overlapping rows: tested, not shipped (8 Dec 2026)

On real buildings the engine sometimes writes rows that share hours: two "bütün gün" rows over the same weeks, an all-day
row over a working-hours or night run, or an all-day row on top of the year-long non-working-day uplift (seen in 301 of
322 BDG2 buildings). Three fixes were added to `e360/run.py::_resolve_overlaps`, each a switch in `detect.DEFAULTS`
(all **off**): `overlap_trim` (the smaller same-part row loses the shared days), `overlap_drop_contained` (drop a
part-of-day run that lies inside an all-day row), `allday_net_chronic` (an all-day row counts only what is above the
chronic non-working-day uplift).

Held-out results (`python -m ml.bdg2 run --test-only`, `python -m ml.bench --test-only`, 2 processes, cached baselines):

| setting | BDG2 recall | BDG2 kWh ±30 % | BDG2 false rows / yr | BDG2 objective | synthetic objective |
|---|---|---|---|---|---|
| current (all off) | **0.550** | **0.304** | 2.44 | 1.495 | 2.594 |
| trim | 0.542 | 0.305 | 2.48 | 1.461 | 2.594 |
| trim + drop contained | 0.488 | 0.286 | 1.68 | 1.473 | 2.603 |
| trim + net chronic | 0.541 | 0.304 | 2.50 | 1.452 | 2.593 |
| all three | 0.487 | 0.285 | 1.70 | 1.465 | 2.603 |
| drop contained only | 0.499 | 0.285 | 1.70 | **1.501** | 2.603 |

The overlap is mostly a hedge: when the engine is unsure whether waste is all-day or confined to a part of the day it
writes both, and one of them matches. Removing it cuts false rows by a third but loses 5–6 points of recall. Whether the
jury charges for wrong rows is not known, so recall wins and all switches stay off. The building total in the app counts
each hour once regardless (`backend/analysis.py`, `overlap_kwh`).

## Vasif's short-event detector (hybrid), benchmarked 9 Dec

His `e360/edges.py`, `ramps.py`, `hybrid.py` with `edges.cbm` / `ramp.cbm` (unpushed, from his local folder), ported to
the current engine in a separate copy and run on our held-out sets (current engine numbers match the tables above).

| | Synthetic 300 years: recall / kWh±30 % / false rows per year / jury | BDG2 65 buildings: recall / kWh±30 % / false rows per year / jury | Organizers' file |
|---|---|---|---|
| current engine | 0.778 / 0.633 / 3.26 / **2.59** | 0.550 / 0.304 / 2.44 / **1.50** | 8 rows, 89 874 kWh |
| hybrid as written | 0.675 / 0.243 / 11.8 / −0.47 | 0.662 / 0.275 / 1.95 / 1.91 | 25 rows, 48 733 kWh (drops 4 of our rows, splits the June chiller row into 12 one-day rows) |
| our rows + his events that overlap none, p ≥ 0.6 | 0.790 / 0.640 / 7.98 / 1.46 | 0.592 / 0.332 / 2.63 / 1.62 | unchanged |
| same, p ≥ 0.9, at most 1 added row | 0.783 / 0.636 / 3.95 / 2.44 | 0.579 / 0.330 / 2.44 / 1.62 | unchanged |

Decision: not adopted for the final. As written it loses holiday and slow-creep waste (it decides "working" from the
weekly profile, not the holiday calendar) and breaks long part-of-day rows (it keeps our findings only above 72
counted hours). The safe variant leaves the graded file unchanged. Two of our held-out buildings are in his
training data (Peacock_office_Effie, Wolf_office_Cary; removing them changes little), and `edges.regimes` fails on a
series that is not whole days. Worth revisiting after the final as the strict variant. Scripts and full output were
kept outside the repo.

## Short events: spikes, early starts, evening overruns (10 Dec 2026)

`ml/short_events.py` adds two detectors on top of the engine and scores the table with and without their rows
(300 held-out synthetic years, jury rules). Nothing in `analyze()` changes.

- **Spikes:** each hour against the same hour on the ±10 nearest days of the same kind (median, MAD), only hours
  no engine row explains, 1–3 isolated hours. Spike recall 0.18 → 0.35 at z ≥ 7, but +1.7 false rows per year.
- **Early start / evening overrun:** working days' 05–07 and 18–22 hours against the engine's expectation, unit z
  per day, runs of ≥ 5 working days. Early-start recall 0.55 → 0.70 at loose thresholds, again with more false rows.
- **Why not adopted:** most extra rows are false. Many recur on the same date in many synthetic years (1 Jul,
  1 Aug, 6 Jan, 12 May: joins left by the generator's working-hour shift, not real waste), but even without those,
  precision is 0.17 (spikes, z ≥ 9) and 0.07 (shoulders); every threshold lowers the objective.
- **On the organisers' dataset 1** both detectors add nothing at these thresholds.
- **Use instead:** a short candidate list for people to check (≈ 0.2–0.3 per year on synthetic years, 0 on dataset 1).

    python -m ml.short_events --n 300 --mode spike --z 9 --rel 0.35
    python -m ml.short_events --n 300 --mode shoulder --set sh_unit=2,sh_run=8
    python -m ml.short_events --org --set sh_unit=2,sh_run=8

## "Dövrü daralt" on the review page (10 Dec 2026)

`python -m ml.tighten_bench --n 300`: the review page's suggestion (the block of days around the peak that stays above
30 % of the peak day, offered when ≤ 70 % of the row's length) applied to every engine row it is offered for, on the
300 held-out synthetic years (offered on 663 rows):

| | found | kWh ±30 % | false rows / year | objective |
|---|---|---|---|---|
| engine table | 0.778 | 0.633 | 3.26 | 2.594 |
| tighten, kWh recomputed over the new block | 0.798 | 0.614 | 3.18 | 2.649 |
| **tighten, engine's kWh kept** (what the page does) | **0.798** | **0.642** | **3.18** | **2.692** |
| no tighten, kWh recomputed (actual − expected over the part's hours) | 0.778 | 0.613 | 3.26 | 2.562 |

So the page changes only the dates and keeps the engine's kWh; a plain sum over the part's hours is worse than the
engine's own excess and is offered only for rows added by hand. Not made automatic in `analyze()` the day before the
final (it would also change dataset 1's dates); FINAL-DAY.md tells reviewers to apply it when offered.


## Second pass: split, merge, relabel (e360/refine.py, 10 Dec)

What an engineer checks on each row's chart, as general rules (nothing building- or year-specific), each benched alone
on the 300 held-out years (jury rules; objective = found + 0.5·kWh-ok − 0.25·false rows per year):

| Variant | Found | kWh ±30 % | False rows/yr | Objective |
|---|---|---|---|---|
| engine before | 0.778 | 0.633 | 3.26 | 2.594 |
| + split a long row at a ≥ 10-day normal gap (all-day rows followed through their nights) | 0.785 | 0.641 | | 2.618 |
| + merge rows of the same part that overlap or touch (≤ 3 days) | 0.779 | 0.634 | | 2.603 |
| + all-day row → one part when only that part is consistently up (or carries ≥ 2× the excess per hour) | 0.778 | 0.634 | 3.26 | 2.596 |
| night + non-working-day split of an all-day row | 0.771 | 0.632 | 3.30 | 2.562 (loses baseload creeps) |
| promote shoulder candidates (z ≥ 15 / 25 / 40) | 0.778–0.789 | | 3.37–3.44 | 2.558–2.615 |
| **kept: split + merge + one-part relabel** | **0.788** | **0.643** | **3.29** | **2.637** |

Train years (1 200) move the same way: 2.255 → 2.263. The organisers' 2025 file is unchanged (8 rows, 89 874 kWh).

## Learned row check and kWh calibration (e360/rowcheck.py, ml/rowfilter.py, 10 Dec)

`python -m ml.rowfilter --bench ml/data/bench_rf_full_best.pkl --save --tau 0.01 --cal 1` trains, on the 1 200 train
years only, a gradient-boosted P(real row) on the engine's own row features (e360/causes.features) and a regressor of
log(true kWh / row kWh). In the engine (last step of `run.findings`): rows with P < 0.01 are dropped, kWh × the
learned factor (clipped to 0.5–2). The threshold is light on purpose: the brief scores found rows and the kWh bonus;
false rows only cost credibility, so the check drops only near-certain junk.

Then a night row + a non-working-day row over the same ≥ 21 days also get an all-day row (a baseload creep shows
first in the quiet hours; the bench showed creeps missed as "wrong part").

| Held-out years (300) | Found | kWh ±30 % | False rows/yr | found + ½·kWh | Objective |
|---|---|---|---|---|---|
| engine with second pass | 0.788 | 0.643 | 3.29 | 1.110 | 2.637 |
| + row check (τ 0.01) + kWh calibration | 0.788 | 0.682 | 1.26 | 1.129 | 3.205 |
| + quiet hours → all-day row (kept) | **0.795** | **0.687** | **1.28** | **1.139** | **3.226** |
| (row check τ 0.2, chosen by train CV for the objective) | 0.767 | 0.673 | 0.24 | 1.103 | 3.378 |

τ 0.01 drops 608 of 986 false rows and 4 of 812 real ones. The organisers' 2025 file: same 8 rows, kWh 89 874 → 90 402.
Shoulder promotion and the night + non-working-day split were re-benched with the row check on and still lose.

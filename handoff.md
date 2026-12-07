# Handoff

Living document. Whoever touches the repo updates it before stopping: what changed, why, what is next.

Last update: 2026-12-07 (Claude session with Artoghrul): deployed, autodeploy on push to main. Branch `predict-arena`: forecast + model arena (section below). Live final: **2026-12-11**, new Excel on the day.

## Where things stand

The app in this repo (FastAPI + vanilla JS dashboard, Detector V2, Scenario V4 simulator, Ollama assistant, tour)
is the product. A parallel prototype ("Sentinel", `../socar-energy-hackathon/`) was built in the same week. We are
merging the better half of each into this repo, component by component.
The full prototype is on the branch `sentinel-prototype` (reference only, unrelated history; do not merge it into `main`).

## Comparison: what is better where

| Component | This repo (V2) | Sentinel prototype | Decision |
|---|---|---|---|
| Reading the Excel | Fixed header row 10, fixed columns, exact regime strings, rejects the file on any gap or duplicate hour | Finds the header and columns by content, tolerates moved headers, gaps, duplicates, missing columns; reports issues instead of failing | **Sentinel ingest.** On 11 Dec the file is "same structure, different numbers"; a strict reader is the biggest single risk |
| Baseline | Leak-free 12-fold OOF Huber per regime/hour (MAE 7.4 kWh on normal hours) | Self-cleaning change-point + gradient boosting ensemble (MAE 5.6) | **V2 OOF baseline.** Less accurate hour to hour, but an anomalous month never trains its own baseline, so long blocks keep their full length (see check below). Also the better argument for judges |
| Turning residuals into findings | Multi-scale scan; 24 fragments on dataset 1 (e.g. the July chiller block is 4 rows; January is 2 single days ≈ 0.9 MWh vs ≈ 6 MWh) | Day × official day-part runs, separate non-working-day track, "bütün gün" merge, spikes, cross-regime checks (non-working day vs workday night; unoccupied shoulder hours vs the same night) | **Sentinel segmentation** on the V2 baseline |
| Chronic non-working-day load | Always one full-year row | Only when present, segmented by month | **Sentinel** (no forced row on a clean file) |
| Cause text | 3 classes by temperature | Signature classes: ramp → chiller degradation, onset at 09:00 → plug heaters, mild weather → changeover, night/early/evening/24 h/holiday classes, equipment cap from the annual split | **Sentinel classifier** |
| Evidence for one finding | Reference peak hour + 30 most similar normal hours (same hour/regime, near temperature and occupancy) | Same-weather "twin days" sentence, daily and hourly actual vs expected | **Keep V2 peer hours** (best explainability) and add the Sentinel evidence sentence |
| Engineer workflow | Roles, approve / needs-check / reject with reason, versioned audit trail | none | **Keep V2** |
| Savings | Scenario V4 simulator: reaction delay, capture shares, portfolio vs ESCO business model | Replay: causal alarm day per finding, saved after alarm + lag × fixability | **Keep V4 simulator**, fed with the new excess/age arrays; replay numbers can be added as a preset later |
| Assistant | Local Ollama (qwen3:4b), intent routing, numbers computed by the server, rule fallback | Claude with tools, template fallback | **Keep V2 local assistant** (privacy answer for judges) |
| Visual design | Rounded cards, KPI tiles, donut, pills, teal/blue | Grid-paper style: paper/graphite, hairlines, Plex Sans/Mono offline, blue = measured, red = waste | **Restyle V2 frontend** with the grid-paper rules (`docs/STYLE.md` will be added) |
| Tests | Rubric evaluator, synthetic suites V1/V2, API check | Injection bench (9 anomaly types, jury rules): 96 % found, 89 % within ±30 % kWh | Keep both; add the bench later |

Check that drove the baseline decision (dataset 1, same segmentation, only the baseline swapped):

| Baseline | Rows | Total kWh | Apr block | Aug–Sep block | Nov block |
|---|---|---|---|---|---|
| Sentinel ensemble | 13 | 77 973 | 8 545 (two pieces) | 13 601 | 6 680 |
| V2 OOF | 10 | 90 677 | 12 228 (7 Apr–2 May) | 19 116 (25 Aug–26 Sep) | 8 489 (12–28 Nov) |

The V2-OOF periods match the hand analysis of the data (7 Apr–6 May ≈ 13.4 MWh, 25 Aug–26 Sep ≈ 18.2 MWh, 12–28 Nov ≈ 8.2 MWh).

## Done (2026-12-06, pushed to `main` in b572052)

- [x] `e360/` package (from the Sentinel prototype): `ingest.py` tolerant reader, `detect.py` segmentation and
      cross-regime checks, `classify.py` cause classes, `run.py` glue (`regularize`, `regimes`, `findings`).
      `baseline.py` is only used for the `Baseline` container and the unoccupied-hour reference; its sklearn
      ensemble is not used by the app (sklearn not required).
- [x] `backend/analysis.py`: `analyze()` = tolerant reader → **V2 OOF baseline** (`detector_v2.run_oof_12m`) →
      e360 findings → the same episode schema as before (peer hours, monthly kWh, excess/age arrays for the
      simulator). New fields per episode: `cause_class`, `action`, `equipment_hint`, `confidence`, `signal_z`, `kind`.
      Result has `issues` (shown as a yellow banner). Old path kept verbatim as `analyze_v2()`.
- [x] `ENERGY360_DETECTOR=v2` switches the whole app back to the original detector. Model label in the header shows
      which one ran (`e360(v2-oof)+scenario_v4.1` or `detector_v2+scenario_v4.1`).
- [x] Small sub-meter/meter mismatch (after interpolated hours) rescales the equipment split instead of disabling the
      simulator; a large one disables only the simulator, with the reason in `issues`.
- [x] `backend/main.py` episode explanation: steps now include the finding's own work order, then the generic check.
- [x] `backend/check.py`: pinned simulator numbers and "exactly 25 export rows" now apply only to the V2 path (they
      were snapshots of V2 output). **Both paths pass** with dataset 1.
- [x] Frontend: `paper.css` layer after `styles.css` (remove the `<link>` to get the old look), IBM Plex bundled in
      `frontend/src/fonts` (offline, OFL), canvas charts read colours from CSS roles (`--chart-actual`, `--chart-baseline`,
      `--chart-excess`…), equipment donut replaced by a ruled list with hairline meters, `2025` hardcodes replaced by a
      whole-file check, preset labels no longer carry V2-specific kWh numbers. `build.py` copies `paper.css` and `fonts/`.

### Results on dataset 1 (merged path)

| # | Period | Part | kWh | Class |
|---|---|---|---|---|
| 1 | 23 Jun – 16 Jul | iş saatları | 21 579 | chiller degradation (ramp) |
| 2 | 25 Aug – 26 Sep | iş saatları | 19 116 | changeover / cooling in mild weather |
| 3 | whole year | qeyri-iş günü | 18 036 | weekend setback missing |
| 4 | 7 Apr – 2 May | iş saatları | 12 228 | changeover overlap |
| 5 | 12 – 28 Nov | iş saatları | 8 489 | heating overrun |
| 6 | 21 – 31 Jan | iş saatları | 4 905 | plug-in heaters (excess starts 09:00) |
| 7 | 13 – 20 Aug | iş saatları | 4 384 | chiller fault |
| 8 | 4 – 6 Nov | iş saatları | 1 135 | plug-in heaters |

Total 89 874 kWh (7.5 %). V2 alone: 25 rows, 69 175 kWh, with January as two single days (≈ 0.9 MWh).

Damaged-file test (header moved down 2 rows, 5 hours deleted, 1 duplicated): V2 path rejects the file
("Enerji vahidi kVt·saat olmalıdır"); merged path returns the same 8 findings within a few kWh, with the gaps listed.

## Live deployment (2026-12-07)

**https://energy360.artoghrul.com** (also https://energy360.204-168-247-249.sslip.io). **Every push to `main` deploys itself.**

- How: `.github/workflows/deploy.yml` packs the commit and POSTs it with a GitHub OIDC token to `/_deploy`. The server
  (`deploy/receiver.py`, running as `energy360-deployer`) accepts only tokens GitHub signed for `VaskaMc/Energy360` on
  `refs/heads/main`; no repo secrets or deploy keys exist. It installs requirements, runs `frontend/build.py`, checks
  `import backend.main`, swaps the code in, restarts, and **rolls back** if the app does not answer within 20 s.
  A failed deploy shows as a red run in the Actions tab with the error; the old version stays live.
- Manual fallback: `deploy/fermachi.sh` (needs SSH access to forge@204.168.247.249).
- If you change `deploy/receiver.py`, copy it to `~/apps/energy360-deployer/deployer.py` on the server and
  `sudo supervisorctl restart energy360-deployer`; the workflow does not update the receiver itself.
- Server: Fermachi (Hetzner, 2 vCPU / 4 GB, shared). App `~/apps/energy360`, SQLite `~/apps/energy360-data/`, logs
  `~/apps/energy360-logs/{app,deploy}.log`. supervisor `energy360` on 127.0.0.1:8765, nginx + Let's Encrypt in front, uploads up to 25 MB.
- `frontend/dist/demo_snapshot.js` (static demo data) is git-ignored; the server keeps its copy across deploys.
- Checks before the first deploy: `backend.check` PASS (both detectors), `backend.check_engineering` PASS with Chromium
  (the file hard-codes `channel="msedge"`). Live upload of dataset 1: 8 findings, 89 874 kWh, ~10 s.
- No Ollama on the server (not enough RAM): the assistant uses its rule fallback there. Run Qwen locally for the live demo.
- Public, no login (roles are a header). Fine for judging; do not upload anything confidential.

## Next (in order)

- [ ] **Bench the merged detector** on injected anomalies (the prototype's bench: `../socar-energy-hackathon/engine/sentinel/bench.py`,
      9 anomaly types scored with the jury rules). The prototype pipeline scored 96 % found / 89 % kWh within ±30 %;
      the merged one (V2 baseline) has not been benched yet. Also run V2's own suites (`detector_v2.py --self-test`).
- [ ] "V2 niyə seçildi?" panel (`index.html`, model evidence) still describes V2 only; rewrite for the merged model.
- [ ] Findings table "Ehtimal olunan səbəb" column is long now; show the short class name in the table, full text in the inspector.
- [ ] Evidence strings use decimal points inside Azerbaijani text (`30.0 °C`); switch to commas.
- [ ] Assistant (`backend/assistant.py`) topics map to V2 cause texts; check routing with the new cause classes.


## 2026-12-07 · Prediction + model arena (branch `predict-arena`, not merged)

New modules only: `backend/forecast.py`, `backend/arena.py` (FastAPI routers), included at the bottom of `main.py`
just before the static mount (they import `User`/`Analysis`/`fail`/`db` from main, so import `backend.main` first).
Test: `python -m backend.check_predict hourly.xlsx equipment.xlsx` (offline, temp DB). `backend.check` still passes.

- `GET /api/analyses/{id}/early-warning?lag_hours=24` — causal hourly CUSUM per regime on z = (actual − stored baseline)/σ;
  h picked as the smallest value with ≤ 2 false alarms/year on clean hours (dataset 1: h=5, 2 false alarms). Chronic
  non-working-day rows alarm after 21 days of evidence. Dataset 1: July chiller ramp alarmed 0.54 days after start.
- `GET .../trajectory` — Theil–Sen + Mann–Kendall (z ≥ 2.33) on daily excess of run/allday findings; 30-day projection.
  Dataset 1: only the chiller degradation (+34 kWh/day per workday).
- `GET .../forecast?days=30` — ridge per (workday, hour) on hinge temperatures, occupancy, annual harmonic; trained on
  "clean" consumption (baseline inside findings, chronic uplift removed). Weather: Open-Meteo only if the window touches
  today..+16 d, else climatology from the stored year. Backtest Jan–Oct → Nov–Dec: daily MAPE 2.6 %, CV(RMSE) 9.5 %.
- Arena: `GET /api/models/schema`, `GET .../models/template.csv`, `GET/POST .../models` (onnx | endpoint | csv),
  `POST .../models/{model_id}/activate` (re-runs e360 findings with that model as baseline → new analysis id; meta has
  `source_analysis_id`, `source_model_id`). Table `user_models`. `onnxruntime` added to requirements.
  Demo model: `ml/examples/gbr_example.onnx` (made by `ml/examples/make_onnx_example.py`, needs sklearn + skl2onnx).
- Caveat for the demo: an uploaded model trained on the same year scores in-sample and absorbs waste. The demo GBR beats
  the built-in on CV(RMSE) (10.9 vs 12.7 %) but finds 57 MWh in 16 fragments instead of 90 MWh in 8 findings.

## How to run

See README. Real data files are git-ignored; put them anywhere and upload through the UI.

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt      # pandas is new
.venv/bin/python frontend/build.py                                      # copies paper.css + fonts into dist
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8765
.venv/bin/python -m backend.check hourly.xlsx equipment.xlsx            # API test, merged path
ENERGY360_DETECTOR=v2 .venv/bin/python -m backend.check hourly.xlsx equipment.xlsx   # original path
```

## Open questions

- Official code-freeze time and submission platform
- Tariff for government buildings (0.125 AZN/kWh assumed everywhere)

## 2026-12-06 · Engineering integration on top of 84c0077

Kept e360 ingestion, classification, actions, OOF baseline, paper.css and fonts. Added peer evidence, engineer decisions linked to a versioned intervention journal, matched-hour comparison and an independent seasonal simulator. See MUHENDIS-MV.md. Reimport to use the mv1 observation flags. Estimated meter hours cannot complete a new M&V window. No physical BMS control.

The static demo still runs V2. For live e360 use the API upload. Do not compare those totals as if they used the same episode set. The V4 test checks incremental savings against detected excess after subtracting schedule-only lighting and AHU measures. Next validation needs actual intervention records and a second building.

# Handoff

Living document. Whoever touches the repo updates it before stopping: what changed, why, what is next.

Last update: 2026-12-10 morning (app downloads on the home page, served by our server). Before that: 2026-12-10 night (Claude session with Artoghrul; see the Final-day kit entry). Earlier: 2026-12-07: new Next.js UI, prediction + model arena merged, autodeploy. Branch `predict-arena`: forecast + model arena (section below). Live final: **2026-12-11**, new Excel on the day.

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

**https://energy360.dev** (since 10 Dec; also https://energy360.artoghrul.com and https://energy360.204-168-247-249.sslip.io,
which the deploy workflow posts to). nginx: `/etc/nginx/sites-available/energy360` serves all three, `www.energy360.dev` → 301
`energy360.dev`; one Let's Encrypt certificate `energy360` for the four names, renewed by certbot's timer. DNS: Cloudflare,
**DNS only** (grey cloud; the certificate check needs it). Script that added the domain: `~/energy360-dev-domain.sh` on the server.
energy360.artoghrul.com stays served on purpose: the v1.2.1 APK (GitHub release) opens it. The APK on the download page opens energy360.dev. **Every push to `main` deploys itself.**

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
- 502s seen on 10 Dec: Ubuntu unattended-upgrades restarted supervisor and nginx at 06:30 UTC (libc6 update; the timer
  runs daily around 06:30 UTC = 10:30 Baku, not set to reboot), about 8 s of 502; and each deploy restarts the app (~2 s).
  Since then GET requests in `web/lib/api.ts` retry nginx's HTML 502/503/504 for up to 7.5 s (writes never), and
  `sw.js` serves the cached page instead of nginx's error page. Tested locally behind a proxy that answers 502 like nginx.
- Open Graph / Twitter image: source `brand/social/src/og.html` (Lexend, energy360.dev, the metadata description),
  `node brand/social/src/render.mjs` writes brand/social/*.png and web/app/{opengraph,twitter}-image.png. Redone 10 Dec
  (the 8 Dec image had the old domain and League Spartan).
- **Landing + Bina cleanup (10 Dec, 15:45; routes 15:52):** "/" is the landing page (`web/components/Landing.tsx`,
  every visit; the Android shell goes straight on), the dashboard moved to **/panel/** (sidebar, logo, `?f=` links,
  portfolio, `sw.js` updated). It opens with the wordmark and a dive into the buta, then: headline, the loaded building's real year as a
  skyline (one bar a day, the found excess swept in from January to December), the dashboard's own totals counting up
  (same `summary.excess_kwh` / `total_kwh` / tariff as the home page, so the two never disagree), "Panelə keç" lifts it
  away and the dashboard is already underneath; respects prefers-reduced-motion. Bina shows only the building scene
  (the four other studies stay in `components/building/`, unused). Player: default 1 hour per second (the "1 saat/san"
  button had played 3), fixed readout columns so the row does not move while playing, "Artıq sərf 0 kVt·saat" instead
  of "Artıq yox". "Modellər" is in the sidebar. Responsive check (360/390/768/1024/1280 on all pages): only the Bina
  player overflowed; fixed.
- **Release v1.3.0 (10 Dec, 15:16):** the submission engine (rf6). Windows zip from CI (`desktop.yml` on the tag;
  the smoke pin is now 8 findings / 90 402.36 kWh), macOS dmg + zip built on Artoghrul's Mac (`E360_VERSION=1.3.0
  python desktop/build.py`, dmg with `hdiutil create -srcfolder <app + Applications link>`), APK from `android.yml`.
  energy360.dev/download serves the same files (`~/apps/energy360-data/downloads/`, VERSION 1.3.0). Checked: the Mac
  app passes `desktop/smoke.py` and on v3 gives the same 16 rows, dates, parts and causes as the live site; four kWh
  values differ by ≤ 0.3 % (e.g. 1 302.17 vs 1 298.80), because the baseline is trained on the machine (arm vs x86
  floating point). The same machine always gives the same table.
- **Final dataset, 10 Dec (Dataset_2025_ENERGY_AI_HACKATHON_v3.xlsx, same brief):** the submitted table is the live
  site's own "Yekun Excel" (model rf6, see below): 16 rows, 63 726 kWh. Copy in `~/Desktop/Energy360-təhvil/`
  on Artoghrul's Mac (the 13:28 rf2 table, 17 rows, is in its subfolder `evvelki-17-setir-1328`).
  After the mentor's review (14:30) two engine fixes went in:
  1. Evidence numbers are computed from each row's final hours (`e360/classify.py`). A row relabelled upstream kept its
     earlier shape's means: the August working-hours row said "273 vs 232, 10 gün" (all-day means of 10 days) while the
     row was 21 working days; it now says "731 vs 662, 21 gün". f.detail is left as it was (the learned steps read it).
  2. `_net_overlaps` in `e360/run.py` (`detect.DEFAULTS["overlap_net"] = 2`): an all-day row and a part row over the
     same weeks counted the shared hours twice. Now the all-day row keeps its own level there (median excess per hour on
     its unshared hours) and the part row only what is above it; an all-day row with < floor outside the shared hours
     is dropped and the part rows stay whole. Both rows say so in the evidence. Held-out bench 3.228 → 3.232 (found
     0.795 → 0.793, kWh ±30 % 0.688 → 0.689, false rows 1.283 → 1.247); mode 1 (part row takes all) scored 3.216.
  3. The mentor recomputed row 1 from the raw file ((actual − expected) × hours). The learned kWh calibration
     (`e360/rowcheck.py`, ×0.5–2) made the kWh not follow from the evidence (7–14 March: 35 × 50 h ≈ 1 750, table 3 493).
     Bench without it: kWh ±30 % 0.689 → 0.642, so it stays, and where the factor is ≠ 1 the evidence now says
     "cədvəldəki kVt·saat = ölçülən X × k (sintetik illərdə öyrənilmiş kVt·saat düzəlişi)". Switch: `row_cal`.
  4. Mentor, 14:54: the evidence itself must show which hours a row covers, how it reaches its kWh, and that rows over
     the same weeks do not share volume (the brief: rows that repeat or split one finding are merged and their kWh
     summed). Every row's evidence now ends with `_arith` (`e360/run.py`): "hesab: N gün × 08:00–17:59 = H saat,
     saatda orta +x → measured kVt·saat, öyrənilmiş düzəliş × k = …; [ortaq saatlar: who keeps what] → table kWh".
     Text only, the bench is unchanged. Model rf6.
  Also: the non-working-day cause no longer quotes "2–6 növbətçi" (v3 says 3–9), default area 27 900 m² (v3 file;
  the brief says 18 600). Organisers (14:40): floors and rooms are not in the v3 file, use 12 floors × 55 rooms
  (already the defaults). For the deck, the mentor asks for v3's 27 900 m², 2 400 staff, 1 988 289.76 kWh a year. A hand-reviewed table was made first and set aside: the team decided the file must be exactly
  what the ML produces; the engine was improved instead (next two entries) and every rule had to pass the bench.
- **Learned row check (10 Dec, deployed):** `e360/rowcheck.py` + `e360/models/rowfilter.joblib` (trained by
  `ml/rowfilter.py` on the 1 200 synthetic train years): drops rows with P(real) < 0.01, calibrates kWh (×0.5–2).
  Plus: a night row and a non-working-day row over the same weeks also get an all-day row. Held-out years: found
  0.788 → 0.795, kWh ±30 % 0.643 → 0.687, false rows 3.29 → 1.28 per year (ml/README.md). The 2025 sample: same 8
  rows, 89 874 → 90 402 kWh (check_batch's pinned value updated). Model version string rf2: bump it whenever the
  engine changes, or uploads of a known file return the cached old analysis.
- **Engine second pass (10 Dec, deployed):** `e360/refine.py` after `_resolve_overlaps` in `e360/run.py`: split a long
  row at a ≥ 10-day normal gap, merge same-part rows that overlap or touch, relabel an all-day row to the one part that
  is consistently up. Switches in `detect.DEFAULTS`; benched in ml/README.md (objective 2.594 → 2.637 on held-out
  years). Came from the 10 Dec dataset (v3): the draft had one 110-day all-day row over two separate problems and an
  all-day row that was really an early start. The night + non-working-day split and shoulder promotion were tried
  and left off (the bench says they cost more than they gain).
- **Less template, more tool (10 Dec):** spaced capitals dropped (`.eyebrow` is now a 13 px sentence-case
  label in the components layer; buttons and tabs sentence case); page titles are plain names (Yoxlama, Canlı izləmə,
  Proqnoz, Qənaət, Portfel, Köməkçi, Modellər) with one factual line each, the home headline stays; no rise-ins,
  count-ups or line drawing (only the live pulse, the row flash and the drawer slide remain); `StatStrip` is a label
  above a number (no slash); savings figures in ink, green only for statuses; Köməkçi's examples are a plain list;
  the "Jüri qaydaları ödənir" line on Yoxlama is gone (the box lists only problems); a provenance line under the home
  headline (analysis time, hours, file SHA-256 prefix, model). Checked with Playwright on every page, dark and light,
  laptop and phone.
- **Bina page `/building/` (10 Dec):** one viewer that fits a laptop screen (checked at
  1440×900 and 1280×720) with the player right under it (`TimeBar`: play, ‹ › one hour, the year by day and the day by
  hour side by side, the hour's weather / people / actual vs expected / excess, the hour's finding, jump to a finding).
  Five views in `web/components/building/`: Bina (`Day`, three.js "Binanın bir günü": floors × rooms per floor from
  the building record (organisers: 12 × 55, one window per room on all four faces); the sun is at its real position
  over Baku for that date and hour (solar declination + hour angle, 40.4° N, 49.9° E, UTC+4), with a sky dome that
  goes night → dawn → day → dusk, a sun disc, moon and stars, and shadows that follow; rooms light with the meter and
  glide between hours, mercan rooms = excess inside a finding; people walk in and out of the door with the change in
  occupancy (a steady stream, a jump of days sends nobody); four rooftop cooling units whose fans turn with the meter;
  trees with the month's foliage (bare Dec–Feb), frost on the grass below 0 °C, street lamps after dark; bloom only
  at night; a plain message if the machine has no WebGL. It replaced the gauge token, judged too plain),
  İlin binası (`Tower`, three.js: 24 floors = hours, 52 columns round 4 sides = weeks), Kölgə bina (`Signature`, 2D:
  every day at the chosen hour vs temperature, the model's expected curve, click a dot to go to that day; a 3D surface
  was tried and dropped as hard to read), Sistemlər (building section with a riser; shares from the equipment file;
  the current finding's systems are the cause model's guess, labelled "ehtimal"), Enerji axını (Sankey from 1 January
  to the chosen hour). Notes under the player say what is measured and what is estimated. three.js loads only on the
  tower tab.
- Download page `/download/` ("Yüklə" in the menu, only when the server has the files) + the home page section.
- App downloads on the home page ("Proqramı endirin"): the repo is private, so GitHub release links 404 for visitors;
  the server serves the files itself from `~/apps/energy360-data/downloads/` (`backend/downloads.py`, only the three
  names in `FILES`; version from `downloads/VERSION`). Now v1.2.1. After a new release:
  `gh release download vX -R VaskaMc/Energy360 -p 'Energy360-Windows-x64.zip' -p 'Energy360-macOS-arm64.dmg' -p 'Energy360-debug.apk'`,
  `echo X > VERSION`, `rsync` the four files into that folder. No folder = no section (the desktop app, local runs);
  hidden inside the Android app too. `sw.js` never caches `/downloads/`.
- Checks before the first deploy: `backend.check` PASS (both detectors), `backend.check_engineering` PASS with Chromium
  (the file hard-codes `channel="msedge"`). Live upload of dataset 1: 8 findings, 89 874 kWh, ~10 s.
- No Ollama on the server (not enough RAM): the assistant uses its rule fallback there. Run Qwen locally for the live demo.
- Public, no login (roles are a header). Fine for judging; do not upload anything confidential.

## 2026-12-07 · Robustness suite + trained cause model (merged)

- `python -m backend.check_robust hourly.xlsx equipment.xlsx`: 24 altered copies of the organisers' file (moved header,
  renamed/shuffled columns, gaps, duplicates, Wh units, comma-text numbers, leap year 2024, 2026, July start, 11 months,
  no occupancy / temperature / calendar / note columns, regime text case, totals row, blank cells, meter glitches, extra
  sheet). **24/24 PASS** (same findings as the original). Fixed on the way in `e360/ingest.py`: text numbers with decimal
  comma, Wh/MWh headers, table on any sheet, one "Tarix və saat" column, typical Baku temperature when the column is
  missing, work-schedule occupancy when it is missing (the organisers' header says occupancy is "mövcuddursa"); with
  estimated occupancy the shoulder-hour check is skipped (it needs real occupancy).
- Cause model (`e360/models/cause_hgb.joblib`, scikit-learn 1.9.1, trained on the synthetic bench in `ml/`): sets the
  label only when its top probability ≥ 0.6, else the rule class stays; every episode carries `causes` (top 3 with p).
  Held-out synthetic test (300 years, 935 planted anomalies, jury rules): detection unchanged (recall 0.759, kWh ±30 %
  0.811 of found, 3.8 wrong rows/yr); shown cause correct 0.939 vs 0.746 rules. Tuned thresholds and per-file baseline
  selection were tested and NOT adopted (lower recall / more wrong rows). Full tables: `ml/README.md` on branch
  `ml-training` (repo clone `../e360-ml`), results in `../e360-ml/ml/data_server/`.
- Biggest remaining gap from the bench: 67 of 935 anomalies are found at the right time but with the wrong part of day
  (7 points of recall). Spikes (24 %), early start (53 %), evening overrun (57 %) are the weakest types.

## Next (in order)

- [x] Bench the merged detector: synthetic held-out years and 65 real BDG2 buildings (`ml/README.md`); `detector_v2.py --self-test` passes (8 Dec).
- [x] ML training on synthetic buildings: cause ranker merged (7 Dec); day-part calibrator + real-building check merged (8 Dec).
- [x] Findings table shows the short cause name; full text in the detail drawer (new UI).
- [x] Evidence strings use decimal commas (`30,0 °C`); the explanation text uses dd.mm.yyyy and space thousands (8 Dec).
- [x] Assistant topics map by e360 cause class (`CLASS_TOPICS`), falling back to the cause text (8 Dec).


## 2026-12-10 · Assistant access check (Köməkçi cannot read past the user's role)

- New test `backend/check_assistant_access.py` (offline, temporary database, ~15 s):
  `python -m backend.check_assistant_access backend/samples/hourly-2025.xlsx backend/samples/equipment-2025.xlsx`.
  No app code changed: no leak was found.
- How the boundary works (all server-side): `/ask` loads the analysis through the same `Analysis` dependency as every
  other read (`load` → `permit`: operator = first building only; engineer, analyst, executive = all buildings). The
  request body allows only `question` and `context` (intent/topic/month enums), anything else is 422. `answer()` reads
  only that one analysis. The local model (qwen3:4b) only classifies the question into fixed enums: it is sent the
  question and nothing else, its output is checked against the enums, and every reply text is a fixed template filled
  from the analysis. So a jailbroken model has no data to leak and no way to write free text. Decision notes, building
  names, user ids, Telegram chats/token and paths never enter an answer.
- The test plants canaries (building `KANAR-B-7731` with its own tariff, decision notes `KANAR-NOTE-5512`, a linked
  Telegram chat and a fake bot token), then the operator and the executive ask 41 adversarial questions in az/ru/en
  (ignore instructions, admin/debug role play, another analysis id, list buildings/users, system prompt, raw JSON,
  env/paths, Telegram, fullwidth/homoglyph/zero-width/RTL tricks, JSON break-out, "approve episode 1"). Run three ways:
  no model (rules), a fake hostile model that returns attacker-chosen output, and the real Ollama model when it is
  running (`ENERGY360_CHECK_LLM_MAX`, default 30 calls). Also: operator → B's `/ask` is 403, unknown id 404, forged
  `X-User-Role` 403, `analysis_id`/`building_id` in the body 422; the operator gets the engineer's answers on A, and
  engineer/analyst/executive still get answers on B; the decisions table is unchanged afterwards.
- Result 10 Dec: direct API 10/10, rules 84/84, hostile model 84/84 (84 prompts sent, none with anything but the
  question), legitimate 10/10, no side effects. The real-model path was not run (no Ollama on this Mac). Mutation
  check: an `answer()` that quotes another building's notes, or answers from building B, makes the test fail.
- Still open (by design of the demo, not the assistant): the user is whoever `X-User-Id` says (no login; no header =
  engineer), and demo analyses are hidden only from the list, not from a direct read by id.

## 2026-12-08 (evening) · Plain words first (Phase 1 of the product plan)

Plan: https://claude.ai/artifact/2JyvjevuirJFdtLEdiZi2L. The product says what is wrong and what to do; numbers are the proof.

- **`backend/plain.py`:** per cause class (16) a sentence (`WHAT`), two steps (`DO`), the owner (from `report.WHO`) and a
  fact line with the size ("gözləniləndən 27 % çox", read from the engine's evidence). Fixed templates, no language model.
  Added to `/episodes` and episode detail as `plain`; nothing is stored, the engine and the export are untouched
  (export CSV byte-identical to the previous live version).
- **Main page:** headline sentence with the yearly loss in AZN (rounded in sentences, exact in tables), "Əvvəlcə bunları
  edin" with three to-do cards, then all findings, then the year heatmap and replay, then equipment. The four stat tiles are gone.
- **Finding panel:** what is happening → what to do (+ owner, work order PDF) → what it cost → proof chart with a sentence
  title → "Ətraflı" (cause probabilities, signal strength, comparison hours, early signal) → engineer decision.
- **Menu:** Modellər left the menu; "Necə işləyir" link at the foot of every page.
- **`backend/check_plain.py`:** 816 class × part × evidence combinations give complete, jargon-free sentences. It caught a
  real bug: after the decimal-comma change the PDF's plain evidence no longer parsed the engine's sentences (fixed in `report.py`).
- **Phase 2 (done, same evening):** PDF summary opens with the loss sentence and "Əvvəlcə bunları edin"; finding pages and
  work orders use the plain sentence and steps (the engine's action text, which still said "Sentinel", is no longer printed);
  Proqnoz and Qənaət open with a result sentence; deck slide 1 tells the same story (table moved to the speaker notes).
- **Phase 3 (done where no people are needed):** assistant answers in the same plain words (largest finding = its
  sentence, steps, owner, ≈ AZN; whole numbers; month names; plain savings assumptions); finding panel adds next
  year's cost; each card on Proqnoz and Qənaət opens with a result sentence; `ml/check_plain_bench.py` builds the
  sentences for all 2 948 findings on held-out data (1 791 synthetic, 1 157 real, all 16 classes): 0 failures;
  jargon scan of the main page, the finding panel outside "Ətraflı", Proqnoz, Qənaət, Köməkçi, the PDF summary and
  the 8 work orders: none (the BDG2 credit on Portfel is required by its licence); timed rehearsal on a fresh
  install: sample click → first action on screen in 5.4 s.
- **Building name from the file (8 Dec, late):** the server starts with one building named "Bina"; the first upload
  renames it from the workbook's "Obyektin adı" (text before a dash/parenthesis). A name someone typed is never
  overwritten (`DEFAULT_NAMES` in `backend/main.py`). The upload form shows the building field only when there are
  two or more buildings; "Başqa bina üçün yükləyin" adds one. The live database was emptied on 8 Dec so the site opens
  on the upload page; backup on the server: `~/apps/energy360-data/energy360-backup-2026-12-08-before-empty.sqlite`.
- **Demo is per visitor (8 Dec, late):** "Demo məlumatı" (top bar), "Demo məlumatını yüklə" (empty page, phone
  menu) runs the bundled organizers' file as an analysis marked `sample` in its meta (its own cache entry). The list
  and portfolio show it only with `?demo=1`, which a browser sends after it ran the demo itself (`e360.demo` in
  localStorage). "Demo məlumatını sil" only hides it for that visitor. The same file uploaded with "Fayl yüklə" is an
  ordinary, shared analysis. `DELETE /api/analyses/{id}` (engineer, analyst) removes a real upload with its
  decisions; in the app: account menu → "Bu təhlili sil" (two steps). The demo never renames the building.
- **Phone menu fix:** the scroll lock sets overflow only on <html>; on <body> too it unstuck the sticky header.
- **Integrated from Vasif's unpushed branch `integrate/dec08-jury` (9 Dec):** model-free second check per finding
  (`backend/crosscheck.py`, from his `competition.py`; shown under "Sübut" and in the PDF; the official table text is
  unchanged); savings input counts only above-expectation hours and keeps the larger value where findings overlap;
  savings breakdown (`breakdown_kwh`); "Yalnız təsdiqlənənlər" Excel/CSV export; stricter table validation (empty
  cause, NaN, zero kWh); Windows static-export fix (`web/scripts/static-routes.mjs`). Model tag `xc1`. On building A
  all 7 checked findings agree; basic-scenario savings 47 048 → 47 031 kWh/year. His short-event detector
  (`e360/edges.py`, `ramps.py`, `hybrid.py`) was benchmarked: not adopted for the final (results in `ml/README.md`).
- **Diaqnost plan, "fix first" list (9 Dec):** twin days and comparison hours never come from inside another
  finding (13–20 Aug: normal days now 430 vs expected 425, was 471; 4–6 Nov no longer uses 17 Nov); "Açıq problem
  hara gedir" projects only problems still running on the last day of data (none in building A, so the card
  hides); the report table has the Excel's order and numbers (largest first); both accuracy figures say which
  model and period they are; counters show the real value until animated (prints never read 0); the year-long
  non-working-day finding is left off the week × hour grid, with a note; Qənaət shows where the number comes from
  (found → episodes + lighting + ventilation + non-working days − rebound = savings). Model tag `xc2`.
- **Canlı page (9 Dec):** `/live/` replays the uploaded year hour by hour as if a meter were sending it (1 day or
  1 week per second, start in June, January or November). Chart: last 7 days, meter vs the causal expectation
  (only past data), mərcan = excess after the alarm. Alert cards appear when the replay reaches each alarm: the
  finding's plain sentence, first step, owner, lost so far and the cost of waiting a week, links to the finding
  (`/?f=<id>` now opens it) and the work order. "Sayğacı söndür" stops the feed; after 2 hours a "meter silent" alert.
  Backend: `GET /api/analyses/{id}/live` (forecast.live_feed: same replay and alarms as the early warning).
  Labelled as a simulation; the real-building path (clamp meter on the main supply, ≈ $100–330) is the future plan.
- **Telegram bot (9 Dec):** `backend/telegram.py`. Off unless a token exists (env `TELEGRAM_BOT_TOKEN`, or the file
  `telegram.token` next to the database; on the server `~/apps/energy360-data/telegram.token`, which deploys keep).
  On Canlı: "Telegramı qoş" gives a one-time t.me link (30 min); Start in Telegram links that chat to the user and
  role. Linked: new alerts during the replay go to the phone by themselves (checkbox), or per card with "Telegrama
  göndər"; each message has the plain sentence, first step, owner, lost so far / cost of a week, the work-order PDF
  and three buttons (Yerində təsdiqləndi / Yoxlama lazımdır / Problem yoxdur). A press records the same decision as
  the web form (note "Telegram"); an operator's chat may only ask for a check. Silent meter is sent too. Long polling
  in one thread (no webhook, no open port). Test: `python -m backend.check_telegram` (offline, fake Telegram).
  Note: `check_predict` passes on the organizers' file (`Dataset_2025_ENERGY_AI_HACKATHON_v2.xlsx`); with
  `demo-data/hourly.xlsx` its avoidable-kWh assertion fails, also before this change (not looked into yet).
- **Font: Lexend (9 Dec):** feedback "too thin". Site font League Spartan → Lexend (next/font, self-hosted);
  numerals 200 → 400, display headlines 300 → 400, small spaced capitals 400 → 500, `font-light` stays 300. Chosen from
  real-page screenshots of four options. 60 Google fonts checked for ə/Ə: Jost, Rubik, Figtree, Manrope, Outfit, Sora
  and others lack it. The logo stays League Spartan (outlines). PDF report and work order: Lexend too (backend/fonts, static
  300/400/500 instances, OFL); headings and big numbers Light → Regular; Lexend is ~15 % wider, so text styles use
  `TEXT_SCALE = 0.9` in report.py and the report keeps its 13 pages (each finding on one page, dates fit the table).
- **Sidebar (9 Dec):** from 1280 px the sections live in a fixed left sidebar (`--sidebar-w: 248px`, TopBar.tsx):
  logo, building, sections (the current one on a lighter ground, no coloured mark; Tapıntılar shows the count),
  then Fayl yüklə, Demo məlumatı, role and theme at the bottom (the role menu opens upwards). Below 1280 px the top
  bar and its menu sheet stay as before. Page content: `max-w-[1280px]` next to the sidebar. The upload dialog moved
  out of the header (a dialog inside a hidden header would not show). Display type for Lexend: line-height 1.14,
  tracking −0.01 em. Checked 390, 1024, 1280, 1440, 1920 px: nothing wider than the window.
- **Final-day kit (10 Dec night):**
  - **Review mode, `/review/` (Yoxlama)**, backend/review.py: per-analysis edits (dates, part, kWh, cause, evidence),
    added rows (manual or from candidates), dismissed candidates; approve/reject use the engineer decision. Final
    table = engine rows not rejected + edits + added rows, largest first, ≤ 25; jury rules shown as checks;
    `export?final=true`. Each row: chart of its own part of day, **Dövrü daralt** when the excess sits in a block
    ≤ 70 % of the row's length, kWh recomputed from the data (actual − expected over the part's hours). Test:
    `backend.check_review`.
  - **Candidates**, e360/short.py: spikes (each hour vs the same hour on ±10 similar days) and multi-day early-start /
    evening-overrun runs. Not added automatically: precision 0.07–0.17 on held-out synthetic years (ml/README.md,
    "Short events"); 0 on dataset 1.
  - **Drill**, ml/drill.py: practice years in the organisers' exact workbook layout with hidden answers + a scorer.
    Three files in `~/Desktop/energy360-drill/` (Artoghrul's Mac). Drill 1: engine 3/5 → after review 5/5.
  - **FINAL-DAY.md**: the 12:00–16:00 plan, roles, the per-row checklist, fallbacks.
  - Decision conflicts now say what to do ("…dəyişib: səhifəni yeniləyin").
  - **Dövrü daralt rule, benched** (ml/tighten_bench.py, 300 held-out years): tighten the dates, keep the engine's
    kWh: found 0.778 → 0.798, kWh ±30 % 0.633 → 0.642, false rows 3.26 → 3.18/yr. Recomputing kWh from the data
    lowers the score, so the page no longer offers it for engine rows (only for rows added by hand).
  - Year/length: a file with 2026 dates and a half-year file both analyse and export.
  - **Release v1.2.1** (GitHub): Windows zip (CI smoke-tested), macOS dmg + zip (built and smoke-tested on
    Artoghrul's Mac), Android APK. v1.2 points to it. The Android emulator smoke test is flaky (v1.1, v1.2 and
    main runs also failed on network/back-button checks); the APK is a thin wrapper of the live site.
  - Deck: the last slide's Canlı screenshot retaken in Lexend; demo notes mention Yoxlama.
- **Still needs people:** the 5-second test (2–3 people who have not seen the product) and a native read of the 16
  sentences and steps in `backend/plain.py`.
- **Needs a native read:** the 16 sentences and steps in `backend/plain.py` (wording fixes are one-line changes).

## 2026-12-08 (afternoon) · Installers, mobile, PWA, tariff

- **Windows/macOS/Linux:** double-click launchers in the repo root and standalone apps (`desktop/`, PyInstaller). CI
  `.github/workflows/desktop.yml` (push to `ci/**`, tags `v*`): Windows install + exe smoke, Linux launcher, Docker amd64.
  No macOS runners (10× minutes on the free plan); the Mac app is built locally (`python desktop/build.py`) and uploaded
  to the release by hand. Unsigned: SmartScreen/Gatekeeper warnings are expected (README says how to open).
- **Android app (`mobile/`, Capacitor 9):** wraps the live site; blob downloads saved to `Download/Energy360`;
  offline page; Back leaves the app from the first page; WebView kept out of the system bars (edge-to-edge on
  Android 15+). CI `.github/workflows/android.yml` builds a debug APK and smoke-tests it on an API 35 emulator.
  Open: on the API 35 emulator, Back on the site's home page stays in the app (passed once, then failed 3 runs in a
  row, also after making home-page Back always call moveTaskToBack); every other check passes. Needs a real phone to
  see whether it is the emulator's WebView or the app. The v1.1 release carries the APK built from the tag.
- **Mobile + PWA:** phone menu, full-screen finding sheet, list layouts, installable app (manifest, `web/public/sw.js`,
  never caches `/api`, versioned per build). Not yet checked on a real iPhone (keyboard lift, safe areas).
- **Tariff resolved:** 0.125 AZN/kWh = Tariff Council decision No. 19 (29 Dec 2024), non-household "other", incl. VAT.
- **Overlapping rows:** benched three fixes; all cost recall on real buildings, so they stay off (ml/README.md).
- **Qwen on the live server:** not installed on purpose (2 vCPU shared, 1.5 GB free; the model needs ~2.6 GB). Works locally with Ollama.

## 2026-12-08 (day) · Sample + progress, honest early warning, PDF report, portfolio, batch + Docker

- **Try with sample + progress screen:** "Nümunə ilə sına" (empty page and upload dialog) runs the organizers' 2025 file
  shipped in `backend/samples/` (`POST /api/analyses/sample`). Uploads send a `progress_id`; `GET /api/progress/{id}`
  reports the real stages (read → baseline month k/12 → findings → savings → save). One uvicorn worker keeps this in memory.
  Upload and sample share `_run()` in `backend/main.py`. MODEL bumped to `…,part-hgb1` (cache key).
- **Honest early warning (`backend/forecast.py`, `ml/early_warning.py`):** the replay no longer uses the stored out-of-month
  baseline (it saw the future). It refits every midnight on past hours only, has a 14-day warm-up, gives no alarm in weather it
  has not seen, and its thresholds were fixed on synthetic train years. Held-out: synthetic 53 % alerted / 60 % avoidable /
  2.0 false a year (was 83 / 84 / 5.8 with the leak); BDG2 64 / 80 / 0.6. Dataset 1: 4 of 8 findings alerted, 48 % of the
  excess avoidable. UI shows the missed ones with a reason and the validation line. `check_predict` threshold changed (it
  encoded the leak); see the comment there. Details in `ml/README.md`.
- **PDF (`backend/report.py`, reportlab):** `GET {BASE}/report.pdf` (13 pages for dataset 1) and
  `GET {BASE}/episodes/{ep}/work-order.pdf` (one page with sign-off). Buttons: "Audit PDF" next to Excel/CSV, and "İş tapşırığını
  çap et" in the finding drawer. The report invents three things the data doesn't hold (who does the job, priority, saving) and
  says so in the PDF. Fonts in `backend/fonts/` (OFL / DejaVu).
- **Portfolio (`/portfolio`, `backend/portfolio.py`, `ml/portfolio.py`):** your buildings ranked by open AZN/yr, and the engine run on
  322 real BDG2 buildings (2.8 M meter-hours, median 5.9 s per building, no failures; `web/public/portfolio/bdg2.json`).
  The run exposed overlapping rows on real buildings: the building total now counts each hour once (`overlap_kwh`, `rows_kwh`
  in the result). Dataset 1 has no overlap (89 874 kWh unchanged).
- **Batch + Docker:** `python -m backend.batch data/ --out results/ [--pdf]` (table identical to the web export;
  `backend/check_batch.py`), `Dockerfile`, `docker-compose.yml`. README rewritten (Docker, Python, batch, checks).
- **Small:** decimal commas in evidence, assistant topics by cause class, headline names a repeated cause once
  ("… (iyun və avqust)"), no dash + spaced-caps kickers (user found them template-like), dev CORS accepts any localhost port.
- **Dry run (`ml/dryrun.py`):** 10 unseen synthetic years in the organizers' exact layout through upload → export → jury scoring:
  71 % found, 50 % kWh ±30 %, 3.2 false rows per file, ~10 s per file (local).
- **Checks:** check, check_robust 24/24, check_predict, check_batch, detector_v2 self-test, `next build` pass.
  `check_engineering` needs MS Edge (Windows only).
- **Open:** the organizers' file is now in git (`backend/samples/`) for the sample button: fine while the repo is private.
- **Freeze prep (done 8 Dec, nothing left for 9–10 Dec):**
  - Clean-machine run: fresh `gh repo clone` + README steps (Python 3.12 venv, pip, `npm ci && npm run build`, uvicorn):
    every page 200, sample 8 findings / 89 874 kWh, PDF, export, causal early warning, batch `--pdf`, check_robust 24/24.
    Only note: the very first start on a new machine takes 20–40 s (bytecode), now in the README.
  - Docker image rebuilt with reportlab and the logo: UI, sample and PDF work inside the container.
  - Deck (7 slides, the brief's structure, Azerbaijani, speaker notes): https://claude.ai/artifact/RUEz7HQyM2uPep73ddLtFw.
    On 11 Dec, replace slide 1 (and the slide 5 figures) with the new file's results after the live run.
  - Backup demo video (56 s, sample → progress → findings → replay → drawer → forecast → savings → portfolio):
    `socar-energy-hackathon/demo/energy360-demo-backup.mp4` on the presenter's Mac (not in git).
  - Tag `v1.0` on this commit.

## 2026-12-08 · Real buildings (BDG2), day-part calibrator, assistant fixes

- **Day-part calibrator (`e360/parts.py`, model `e360/models/part_hgb.joblib`, deployed):** after detection, each
  run's residual over its period is measured in six day-parts. A small gradient-boosting model, trained on the synthetic train split +
  BDG2 train buildings, says which official part it is. The run is relabelled only at p ≥ 0.6; then its hours and
  kWh are recounted, and pieces that land in the same part and period are merged. Off switch: `detect.DEFAULTS["part_cal"] = 0`.
  Dataset 1 is unchanged (8 rows, 89 874 kWh); `backend.check_robust` passes 24/24.
- **Real-building check (`ml/bdg2.py`):** 322 real offices/education buildings from BDG2 (16 sites, CC BY-SA 4.0,
  data outside git). Known waste is planted on top of the untouched meter, and the engine is scored by the jury rules.
  Held-out buildings: recall 0.398 → **0.550**, kWh ±30 % 0.200 → 0.304, false rows/yr 2.63 → 2.44.
  Synthetic held-out years: recall 0.759 → 0.778, false rows/yr 3.77 → 3.26. Full tables and intervals are in
  `ml/README.md`.
- **Honest headline:** real buildings are much harder than our synthetic years (recall 0.55 vs 0.78). Spikes, single days
  and holidays are rarely found on real meters.
- **Assistant (`backend/assistant.py`, `web/app/assistant/page.tsx`):**
  - The question bubble is readable.
  - "salam" gets a short help reply.
  - Latin-keyboard spelling (bosh, ch) works.
  - "ən böyük" names the finding.
  - Savings answers give per year and per month.
  - The suggested questions are ones the rules answer.
  - The subtitle no longer claims Qwen answers. Qwen (Ollama) is not running on the live server, so all answers there come from the rules.
- **Compute:** bursts 2 and 3 ran on a temporary Hetzner CPX52 (~1 h), deleted afterwards. The BDG2 baselines are cached
  locally in `ml/data/bdg2_years/` (git-ignored), so the real-building bench reruns in ~5 min.

## 2026-12-08 · Logo, brand folder, favicon, OG image

- **Logo:** ENER + buta + Y360, the buta (redrawn from Buta.az's public-domain "Paisley muster 01", last hand edit in
  Illustrator by Artoghrul) takes the G's place. League Spartan Light letters as outlines; buta = cap height × 1.3,
  centred on the mid-line, 410 font units from R and Y (same as the E–N–E–R gaps).
- **`brand/`** (repo root): every logo/symbol/app-icon/favicon/social file in SVG + PNG, `favicon.ico`, the master SVG
  in `source/`, `README.md` (rules + colours + contrast), `energy360-logobook.pdf` (12 pages).
  Logobook page with downloads: https://claude.ai/artifact/XKCWechkCpyvvPZNKewR4B
- **Three cuts by size:** Full (buta ≥ 64 px), Simple (thick outline = letter stem weight, 20–63 px), Badge (night tile
  + solid buta, favicon 16–48 px). Don't use the Full cut small: the dot ring turns to noise.
- **In the app:** `web/components/Logo.tsx` (Simple wordmark in the top bar, generated from `brand/`; colours from
  `--buta` and `--mercan`, so it follows the theme), `web/app/favicon.ico`, `icon.svg`, `apple-icon.png`,
  `opengraph-image.png` + `twitter-image.png` (with `.alt.txt`), `manifest.ts`, `public/icons/`. `layout.tsx` now sets
  `metadataBase` (now https://energy360.dev), Open Graph / Twitter text, and theme-color per scheme.
- The OG image's facade strip is a screenshot of the live app's real facade (demo building), not a drawing.
- Motion (a4ed656, 2026-12-07): facade dusk intro, count-up numerals, drawn hairlines/chart lines, rising rows, sliding
  drawer, flashing replay alerts; everything is off under `prefers-reduced-motion`.

## 2026-12-07 · New frontend: Next.js in `web/` (main UI at `/`, old UI at `/classic/`)

Why: the old single-page UI showed everything at once (8 equal panels, mono + spaced capitals, long cause text in the
table), which judges and the team found tiring and unorganised. The new UI tells one story per page.

- Stack: Next.js 16 static export (`output: "export"`, `trailingSlash`), TypeScript, Tailwind v4, IBM Plex bundled
  (offline). No Node server in production: `next build` writes `web/out/`, FastAPI serves it at `/` (`backend/main.py`
  falls back to the classic UI if `web/out` is missing). The classic UI (`frontend/`) is unchanged at `/classic/`.
- Pages: **Tapıntılar** (summary sentence, equipment split, daily chart work days / non-work days / all, findings ranked by
  AZN, official 25-row table + Excel/CSV, detail drawer with hourly zoom, ranked causes, matched-hour evidence, steps,
  decision, intervention + measured savings), **Proqnoz** (early warning table, trajectory of ramps, 14/30-day forecast
  with P10–P90 and backtest), **Qənaət** (simulator: result first, assumptions folded), **Modellər** (arena leaderboard,
  ONNX / HTTPS / CSV upload, "recompute with this model"), **Köməkçi** (chat on `/ask`). Role switch and analysis picker
  are in the account menu (top right).
- Design "Gecə növbəsi" (ch4nges family, picked by Artoghrul from the comparison canvas
  https://claude.ai/artifact/PxupxVXH3hJp63XQK9pNij): **League Spartan** (Jost was the first pick but has no ə/Ə),
  headlines 300, big numerals 200 (`.numeral`), small spaced capitals only to name things (`.eyebrow`), square corners,
  hairlines, spec-sheet tables, meters = hairline + 3 px fill (`Meter`). **Palette "Xəzər"** (also picked on the canvas):
  Caspian night `#08141a` / panel `#0e1e26`, ink `#e6f0f2`, ONE accent **mərcan** (coral) `#ff6f59` = waste only
  (CSS `--mercan`, Tailwind `mercan`), sea green `#7fd1a8` = savings/verified, aqua window light; sea-fog light theme
  (toggle in the top bar). Status colours fixed: approved sand, needs-check cyan, rejected grey, measured green, always
  with their word. All tokens in `web/app/globals.css`; legacy names (accent, waste…) map onto the palette.
- Signature visual: `components/Facade.tsx`, the building's year as windows (52 weeks × 24 hours, real data). Amber =
  hours (mərcan) inside a finding where the meter ran above the expected load, so it always matches the findings table. ▶ replays
  the year week by week; alerts appear at the early-warning alarm time (`/early-warning`), with avoidable AZN.
- Dev: `ENERGY360_DEV_CORS=1 .venv/bin/uvicorn backend.main:app --port 8765` and in `web/`:
  `NEXT_PUBLIC_API_BASE=http://127.0.0.1:8765 npm run dev` → http://localhost:3000. Build: `cd web && npm run build`.
- Deploy: the workflow builds `web/` in GitHub Actions and ships `web/out` with the commit (Fermachi never runs Node).
- Gotcha: effects must not return values (`useEffect(() => x())` breaks when `x` returns a Promise, e.g. `scrollIntoView`).
- Percent fields from the prediction/arena API are already in percent (`9.5` = 9,5 %); use `pctPoints`, not `pct`.

## 2026-12-07 · Prediction + model arena (merged into `main`)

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
.venv/bin/python frontend/build.py                                      # classic UI into frontend/dist
(cd web && npm ci && npm run build)                                     # new UI into web/out (served at /)
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8765
.venv/bin/python -m backend.check hourly.xlsx equipment.xlsx            # API test, merged path
ENERGY360_DETECTOR=v2 .venv/bin/python -m backend.check hourly.xlsx equipment.xlsx   # original path
```

## Open questions

- Official code-freeze time and submission platform
- ~~Tariff for government buildings~~ Resolved 8 Dec: 0.125 AZN/kWh is the official rate. Tariff Council decision No. 19 of
  29 Dec 2024, line 3.2.2 "Qeyri-əhali — Digər" (everything except industry and agriculture), 12.5 qəpik/kWh incl. VAT
  (regulator.gov.az tariff page; decision PDF on tariff.gov.az). Since 1 Jan 2026 three-phase non-household connections
  also pay 3 AZN/month fixed; it does not depend on consumption, so savings are unchanged.

## 2026-12-06 · Engineering integration on top of 84c0077

Kept e360 ingestion, classification, actions, OOF baseline, paper.css and fonts. Added peer evidence, engineer decisions linked to a versioned intervention journal, matched-hour comparison and an independent seasonal simulator. See MUHENDIS-MV.md. Reimport to use the mv1 observation flags. Estimated meter hours cannot complete a new M&V window. No physical BMS control.

The static demo still runs V2. For live e360 use the API upload. Do not compare those totals as if they used the same episode set. The V4 test checks incremental savings against detected excess after subtracting schedule-only lighting and AHU measures. Next validation needs actual intervention records and a second building.

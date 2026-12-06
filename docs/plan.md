# Energy360 Sentinel — build plan

Hackathon: SOCAR Energy AI Hackathon, live final **2026-12-11**. Internal code freeze **2026-12-09**.
On the day we get a *new* Excel file (same schema, different anomalies) and must produce the findings
table + savings live, in ~10 minutes. Everything below serves that moment.

Team-facing strategy doc: https://claude.ai/artifact/7Tt8Ugs3GBJSW4siCDWBU1

## Architecture

```
engine/sentinel/      Python package — all analytics, no web code
  ingest.py           find header row, normalise columns, validate (8760 h, gaps, dups, totals)
  baseline.py         "shadow building": change-point regression + gradient-boosting ensemble,
                      iteratively refit on clean days (the AI baseline)
  detect.py           day × day-part residuals, cross-regime checks, run segmentation
  classify.py         waste-signature rules → cause, equipment, action (Azerbaijani text)
  savings.py          time-machine replay (causal) → prevented kWh, low/base/high, AZN
  export.py           official findings .xlsx (≤25 rows) + evidence sheet
  inject.py / bench.py  synthetic anomaly injection + judge-rule scorer
  cli.py              `python -m sentinel analyze file.xlsx -o out/`
api/                  FastAPI: /api/analyze, /api/runs/{id}, /api/export/{id}, /api/ask (LLM)
                      serves the built web app → one command on a Windows laptop
web/                  React 19 + Vite + TS SPA: upload, KPIs, heatmap, findings, evidence card,
                      replay/savings, AI analyst chat
```

Runtime target: < 60 s for 8760 rows, fully offline (LLM optional, falls back to templates).

## Where the "AI" is (say this on slide 3)

1. **Learned shadow building** — per-building ML baseline (HistGradientBoosting on hour, day type,
   temperature, occupancy, season direction) ensembled with an interpretable change-point model,
   trained only on hours the system itself judges clean (iterative self-cleaning / robust learning).
   No per-building tuning: balance points and schedules are learned.
2. **Waste-signature classifier** — features of each detected run (shape, ramp/step, onset hour,
   temperature regime, day type, abrupt end) → waste class → cause + equipment + action.
3. **AI energy analyst (LLM agent)** — Claude with tool use over the run results: answers the
   operator / judge in Azerbaijani ("Niyə bunu israf sayırsınız?"), drafts work orders, writes the
   energy-manager monthly report. Only aggregated findings leave the machine, never raw meter data;
   provider is pluggable (local model for production). Offline fallback = deterministic templates.

## Day-by-day

| Day | Deliverable | Done when |
|---|---|---|
| Dec 6 | engine: ingest, baseline, detect, export + CLI | CLI on dataset 1 reproduces the 9 preliminary findings |
| Dec 6–7 | classify + savings replay; bench (inject + score) | bench recall ≥ 80 %, kWh within ±30 % on ≥ 70 % |
| Dec 7 | FastAPI + React UI (upload → table → evidence card → savings) | full flow in browser |
| Dec 8 | LLM analyst + report; polish; Windows run script | runs from README on clean machine |
| Dec 9 | **freeze**; teammate dry-run on 2nd laptop offline | |
| Dec 10 | rehearsal, backup video, deck | |

## Acceptance tests (mirror the judging rules)

- Same file twice → identical output.
- Injected anomaly: period overlaps truth, ≤ 2× length, correct day-part, kWh within ±30 %.
- Each type tested: night AC on, 05:00 early start, evening overrun, missing weekend setback,
  ramp (degradation), step block, single-day spike, holiday not set back, short spike hours.
- Missing hours / duplicated hours / different header position don't crash ingest.

## Official day-part vocabulary (exact strings)

gecə (23:00–04:59) · səhər tezdən (05:00–07:59) · iş saatları (08:00–17:59) ·
axşam (18:00–22:59) · bütün gün · qeyri-iş günü

# Final day: 11 December, 12:00–16:00

> **CORRECTION, 10 Dec (organisers via mentor Nurlan):** the data stage ends **10 Dec 16:00 Baku**, no changes after that.
> Deliver by **email to konul.ali@minenergy.gov.az: results xlsx/csv + GitHub link** (repo is private: grant access or make it
> public first). **11 Dec** is only the presentation at BANM: registration 09:00, talks 10:50–16:10, Azerbaijani,
> 7 slides, 10 min + 10 min Q&A. The 11 Dec 12:00–16:00 plan below is outdated; the table rules (section 4) still apply.

The organisers hand out a new hourly file at 12:00. We return the findings table by 16:00.
Everything below uses https://energy360.dev (or the desktop app if there is no internet).

## What we hand in (from the brief, section 4)

- **Findings table, Excel or CSV, at most 25 rows**, columns exactly:
  `№ | Başlanğıc tarixi | Son tarix | Günün hissəsi | Artıq istehlak, kVt·saat | Ehtimal olunan səbəb | Sübut (qısa)`.
  The app's **Yoxlama → Yekun Excel / CSV** writes exactly this.
- **Günün hissəsi** only: gecə (23:00–04:59), səhər tezdən (05:00–07:59), iş saatları (08:00–17:59), axşam (18:00–22:59), bütün gün, qeyri-iş günü.
- **How a row is graded:** its period overlaps the real waste period, it is **at most 2× as long**, and the part of day is
  **exactly** right. kWh within **±30 %** of the real excess earns extra points. **A row without evidence is ignored.**
  Rows that repeat or split one problem count as one, with their kWh added up.
- **How to deliver:** email to konul.ali@minenergy.gov.az, xlsx/csv + GitHub link, by **10 Dec 16:00** (see correction above).

## Before 12:00

- [ ] **No pushes to `main` from 12:00 to 16:00.** Every push deploys, and a deploy restarts the app for a few
      seconds (an upload in progress would be lost). Pages now ride out a restart (they retry), but do not test it on the day.

- [ ] Laptops charged; two laptops on the site, logged in as **Baş mühəndis** (role menu, bottom left).
- [ ] The desktop app **v1.2.1** installed on one laptop as a backup (GitHub release v1.2.1: Windows zip, macOS dmg).
- [ ] A USB stick.
- [ ] Optional, 20 minutes: one rehearsal on a practice file (see "Rehearsal" below).

## 12:00 – 12:05 · Load and save a first table

1. **Fayl yüklə** → choose the hourly file (and the equipment file if they give one). About 10–20 seconds.
2. Open **Yoxlama** (left menu).
3. Press **Yekun Excel** right away and keep the file as `Energy360_12-05.xlsx`. If anything goes wrong later,
   this file can be handed in as it is.

All four of us can open the same site: everyone sees the same analysis. If a laptop still shows an older analysis,
choose the new one in the role menu (bottom left) → **Təhlil** (each entry shows its upload time). Edits are saved at once; press F5 to see
another person's changes. If a decision button says the row changed meanwhile, refresh and press again.

## 12:05 – 14:30 · Review (split the work)

| Who | What |
|---|---|
| Person A | Rows 1 to half way |
| Person B | The other rows |
| Person C | **Namizədlər** (candidates) at the bottom of Yoxlama |
| Person D | kWh and evidence of every row, duplicates, the 25-row limit; then the final export |

**For every row (look at its chart: white = meter, dashed = expected, coral = excess in the row's part of day):**

1. **Is it real?** Coral clearly above the dashed line, on most days of the period → keep. Flat or noisy → **Rədd et**.
2. **Period.** If the row offers **Dövrü daralt**, press it and save, unless the chart clearly shows the whole period
   raised. A row more than twice as long as the real problem scores nothing. Tested on 300 practice years: applying
   it everywhere it was offered found more problems (79.8 % vs 77.8 %) and gave fewer false rows.
3. **Part of day.** Look at the hours the excess is in: only nights → gecə; 05–07 → səhər tezdən; 08–17 → iş saatları;
   18–22 → axşam; all 24 hours → bütün gün; only non-working days → qeyri-iş günü. Wrong part = no points.
4. **kWh.** Keep the engine's kWh, also after **Dövrü daralt** (tested: it is closer to the truth than a plain sum
   over the new dates). Only for a row you add by hand, press **Götür** next to *Datadan: …* in the form.
5. **Səbəb / Sübut.** Must not be empty. Short and concrete (the engine's text is usually fine).
6. **Təsdiqlə** when done.

**Duplicates:** two rows with the same part of day and overlapping dates count as one problem and their kWh are
added (the summary at the top warns). If they are the same problem, reject the smaller one.

**Candidates (Person C):** short events the engine does not put in the table. In testing most were false, so add
one only when the chart is clear:
- *Qısa pik* (1–3 hours, one day): a sharp jump well above the neighbouring days' same hours, the hours around it normal → **Cədvələ əlavə et**.
- *Səhər tez başlama / Axşam uzanma* (many working days): the excess must show on most days in those hours, and not
  be part of a row already in the table → add; otherwise **Rədd et**.
- In the rehearsal, one clear spike candidate was the problem the engine missed.

**Adding a row by hand:** **Sətir əlavə et** → dates, part, then **Götür** for the kWh from the data, cause, evidence.

## 14:30 – 15:30 · Final table

- [ ] The **Yekun cədvəl** box at the top of Yoxlama shows a green dot ("Jüri qaydaları ödənir"), no coral dot.
- [ ] At most 25 rows.
- [ ] **Yekun Excel** and **CSV** → open the Excel once: 7 columns, dates as 2025-MM-DD, one of the six part words.
- [ ] **Tapıntılar → Audit PDF** as backup evidence (charts and numbers for every row).
- [ ] Copy all files to the USB stick.

## 15:45 · Hand in

Deliver the Excel (and CSV) the way the organisers said. Keep the USB copy.

## If something goes wrong

| Problem | What to do |
|---|---|
| No internet / site does not answer | Desktop app v1.2.1 on the laptop: same pages, including Yoxlama; it needs no internet. |
| The file does not load | The message names the problem (column, unit, rows). The app already reads shifted headers, Wh, comma decimals, missing hours, files without temperature or occupancy. If it still fails, save the sheet as a plain .xlsx with the same column names and try again. |
| No equipment file | Upload the hourly file alone: findings work; only the per-equipment savings split is missing. |
| More than 25 rows | Reject the smallest rows in Yoxlama until the box shows ≤ 25. |
| A decision button fails ("…dəyişib: səhifəni yeniləyin") | Someone else changed the row: F5, then press again. |
| Lost track of changes | **Sıfırla** in Yoxlama returns to the engine's table (decisions stay). |

## Rehearsal (practice files with hidden answers)

Three practice years in the organisers' exact format are in `~/Desktop/energy360-drill/` on Artoghrul's Mac
(make them anywhere with `.venv/bin/python -m ml.drill make --out <folder>`).

1. Upload `drill-1_Dataset.xlsx` (+ `drill-1_Avadanliqlar.xlsx`), review in Yoxlama, **Yekun Excel**.
2. Score: `.venv/bin/python -m ml.drill score ~/Desktop/energy360-drill/answers/drill-1.json Energy360-yekun.xlsx`
   (do not open `answers/` before).

Our run on drill 1: the engine alone found 3 of 5 problems; after review (one **Dövrü daralt**, one spike candidate
added, two candidates rejected) 5 of 5, kWh within ±30 % on 4.

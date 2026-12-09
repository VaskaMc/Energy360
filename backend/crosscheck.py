"""A second, model-free estimate of each finding's kWh (adapted from Vasif's backend/competition.py, 8 Dec).

For every hour of a finding: the median of the most similar normal hours of the same meter (same hour of day and
work/non-work, ±2 °C, occupancy within ±15 % or 5 people), taken only from hours that belong to no finding.
Summed over the hours that have at least 3 such matches, this gives an excess that uses no fitted model.
Both estimates come from the same meter, so agreement is a consistency check, not physical confirmation.
It changes nothing in the official table: it is shown as extra evidence and used for the "supported" savings.
"""
from __future__ import annotations

import numpy as np

AGREE = 0.30  # the two estimates differ by at most 30 % of the model's
COVER = 0.80  # at least 80 % of the finding's hours have matches


def crosscheck(df, found) -> list[dict | None]:
    y = df["kwh"].to_numpy(float)
    t = df["temp"].to_numpy(float)
    o = df["occ"].to_numpy(float)
    h = df["h"].to_numpy()
    work = df["work"].to_numpy(bool)
    observed = df["meter_observed"].fillna(False).to_numpy(bool)
    clean = observed.copy()
    for f in found:
        clean[np.asarray(f.hours, int)] = False
    out: list[dict | None] = []
    for f in found:
        idx = np.asarray(f.hours, int)
        ex = np.asarray(f.excess_by_hour, float)
        if f.kind == "nonwork_uplift" or not len(idx):  # compared against working-day nights: a separate method
            out.append(None)
            continue
        gaps, matched, refs = [], [], set()
        for pos, i in enumerate(idx):
            tol = max(5.0, o[i] * 0.15)
            pool = np.flatnonzero(clean & (h == h[i]) & (work == work[i]) & (abs(t - t[i]) <= 2) & (abs(o - o[i]) <= tol))
            if len(pool) < 3:
                continue
            dist = abs(t[pool] - t[i]) / 2 + abs(o[pool] - o[i]) / tol
            sel = pool[np.argsort(dist, kind="stable")[:15]]
            gaps.append(y[i] - float(np.median(y[sel])))
            matched.append(pos)
            refs.update(sel.tolist())
        n = len(idx)
        model = float(ex[matched].sum()) if matched else 0.0
        other = float(sum(gaps))
        cover = len(matched) / n
        agree = bool(matched) and other > 0 and abs(other - model) <= AGREE * abs(model) and cover >= COVER
        out.append(dict(
            kwh=round(other, 1),               # model-free excess over the matched hours
            model_kwh=round(model, 1),          # the finding's own excess over the same hours
            matched=len(matched), hours=n, refs=len(refs),
            cover=round(cover, 3),
            agree=agree,
            supported_kwh=round(max(0.0, min(model, other, float(f.kwh))), 1),
            reason=None if agree else ("coverage" if cover < COVER else "differ"),
            unobserved=bool(not observed[idx].all()),  # some hours were filled in, not measured
        ))
    return out

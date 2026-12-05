"""Experimental retrospective consolidation of sustained, low-amplitude loads."""

import numpy as np
from detector_v2 import er


def consolidate(times, residual, sigma, calendar, clusters, adaptive=True, guard=True):
    """Grow weak V2 detections across regime boundaries. Never use injection labels."""
    z = residual / sigma
    good = (z >= 1.25) & (residual >= 3)
    # Permit one noisy observation inside a sustained load, never at either end.
    mask = good.copy()
    mask[1:-1] |= good[:-2] & good[2:] & (z[1:-1] > -0.5)
    if adaptive:
        # Require evidence on both sides of noisy working hours.
        good = (residual >= 3) & (z >= 0.55)
        mask = good.copy()
        bounds = np.flatnonzero(good)
        for a, b in zip(bounds, bounds[1:]):
            if 1 < b - a <= 5 and np.min(z[a + 1 : b]) >= -1.0:
                mask[a:b] = True
    edges = np.flatnonzero(np.diff(np.r_[False, mask, False]))
    result = list(clusters)
    for start, stop in edges.reshape(-1, 2):
        size = stop - start
        if not 9 <= size <= 30 or good[start:stop].mean() < (0.65 if adaptive else 0.8):
            continue
        values = residual[start:stop]
        level = np.median(values)
        if adaptive:
            reliable = sigma[start:stop] <= 5
            if reliable.sum() < 5:
                continue
            level = np.median(values[reliable])
            if level < 4 or np.max(values[reliable]) > 2.5 * level:
                continue
        if level > 20 or (not adaptive and np.max(values) > 2.5 * level):
            continue
        hits = [c for c in result if c["s"] < stop and c["e"] > start]
        if not hits or any(c["s"] < start or c["e"] > stop for c in hits):
            continue
        if sum(ep.hours for c in hits for ep in c["sub_eps"]) < 3:
            continue
        if guard:
            anchor = [v for c in hits for ep in c["sub_eps"] for v in ep.weights]
            if size < 11 or level > 13 or np.median(anchor) > 13:
                continue
        weights = (float(level),) * size if adaptive else tuple(np.maximum(values, 0))
        ep = er.HourlyEpisode(
            times[start],
            times[stop - 1] + er.ONE_HOUR,
            float(sum(weights)),
            weights=weights,
        )
        sd, ed, pod = er.episode_to_table_fields(ep, calendar)
        result = [c for c in result if c not in hits]
        result.append(
            dict(
                s=int(start),
                e=int(stop),
                sd=sd,
                ed=ed,
                pod=pod,
                ekwh=ep.excess_kwh,
                sz=float(np.linalg.norm([c["sz"] for c in hits])),
                sub_eps=[ep],
            )
        )
    return sorted(result, key=lambda c: c["s"])

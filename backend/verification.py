"""Whole-building, pre-intervention matched-hour measurement and verification."""

from datetime import datetime, timedelta, timezone
from typing import Literal
from statistics import median
from collections import defaultdict
from pydantic import BaseModel, Field, ConfigDict, model_validator
import math

BAKU = timezone(timedelta(hours=4))


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    version: int = Field(ge=0)
    decision_version: int = Field(ge=1)
    route: Literal["bms", "site"]
    equipment: Literal["cooling", "air", "heat", "lighting", "plug", "other"]
    notice: datetime
    diagnosis: datetime
    completion: datetime | None = None
    action: str = Field(min_length=4, max_length=600)
    checks: list[str] = Field(min_length=4, max_length=4)
    protected: bool
    days: Literal[7, 14, 28] = 7
    post_id: str | None = None

    @model_validator(mode="after")
    def validate_times(self):
        for key in ("notice", "diagnosis", "completion"):
            t = getattr(self, key)
            if not t:
                continue
            if t.tzinfo is None:
                t = t.replace(tzinfo=BAKU)
            t = t.astimezone(BAKU)
            if t > datetime.now(BAKU):
                raise ValueError("Gələcək tarix qəbul edilmir")
            setattr(self, key, t)
        if self.notice > self.diagnosis or (
            self.completion and self.completion < self.diagnosis
        ):
            raise ValueError("Bildiriş, diaqnostika və düzəliş ardıcıllığını yoxlayın")
        if not self.protected or any(len(x) < 2 or len(x) > 500 for x in self.checks):
            raise ValueError("Qorunan yükləri və dörd yoxlama qeydini təsdiqləyin")
        return self


def measure(pre, post, p):
    result = dict(
        status="diagnosed",
        savings_kwh=None,
        net_azn=None,
        diagnosis_hours=round((p.diagnosis - p.notice).total_seconds() / 3600, 2),
    )
    if not p.completion:
        return result
    start = p.completion.replace(minute=0, second=0, microsecond=0)
    if p.completion > start:
        start += timedelta(hours=1)
    end = start + timedelta(days=p.days)
    result.update(
        status="pending",
        start=start.isoformat(),
        end_exclusive=end.isoformat(),
        intervention_hours=round((p.completion - p.notice).total_seconds() / 3600, 2),
    )
    # No historical OOF predictions: those can contain post-treatment information.
    prior = defaultdict(list)
    after = {}
    cutoff = p.notice - timedelta(days=365)
    for row in pre["series"]:
        if not row.get("meter_observed", True):
            continue
        t = datetime.fromisoformat(row["timestamp"])
        if cutoff <= t < p.notice.replace(minute=0, second=0, microsecond=0):
            prior[t.hour, row["regime"]].append(row)
    for row in post["series"]:
        if not row.get("meter_observed", True):
            continue
        t = datetime.fromisoformat(row["timestamp"])
        if start <= t < end:
            after[t] = row
    result.update(expected_hours=p.days * 24, available_hours=len(after))
    if end > datetime.now(BAKU) or len(after) != p.days * 24:
        return result
    actual = baseline = spread = 0
    count = 0
    for t, h in after.items():
        candidates = []
        for r in prior[t.hour, h["regime"]]:
            dt = abs(h["temperature"] - r["temperature"])
            do = abs(h["occupancy"] - r["occupancy"])
            tolerance = max(5, h["occupancy"] * 0.20)
            if dt <= 4 and do <= tolerance:
                candidates.append((dt / 4 + do / tolerance, r["actual"]))
        if len(candidates) < 3:
            continue
        values = [v for _, v in sorted(candidates, key=lambda pair: pair[0])[:15]]
        normal = median(values)
        actual += h["actual"]
        baseline += normal
        spread += median(abs(v - normal) for v in values)
        count += 1
    result.update(
        matched_hours=count,
        coverage=round(count / (24 * p.days), 4),
        period_actual=round(math.fsum(r["actual"] for r in after.values()), 2),
    )
    if count < p.days * 24 * 0.8:
        return dict(result, status="insufficient")
    delta = baseline - actual
    return dict(
        result,
        status="measured",
        baseline_kwh=round(baseline, 2),
        actual_kwh=round(actual, 2),
        savings_kwh=round(delta, 2),
        net_azn=round(delta * pre["building"]["tariff"], 2),
        mean_mad=round(spread / count, 2),
        weak_signal=abs(delta) <= spread,
    )

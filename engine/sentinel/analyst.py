"""AI energy analyst: Claude with tools over one analysis run.

The model never sees the raw meter file. It sees only what its tools return: the
findings, daily aggregates and single-day profiles that the operator could see on
screen anyway. Every number in its answer comes from a tool call.

Without credentials or network the analyst degrades to deterministic templates, so
the product still works fully offline (privacy mode / demo without internet).
"""
from __future__ import annotations

import json
import os
from typing import Any

import numpy as np
import pandas as pd

MODEL = os.environ.get("SENTINEL_MODEL", "claude-opus-5-5")

SYSTEM = """Sən "Energy360 Sentinel" sisteminin süni intellekt enerji analitikisən.
İstifadəçi binanın enerji meneceri, istismar mühəndisi və ya hakatonun münsifidir.

Qaydalar:
- Cavabı istifadəçinin dilində ver (standart: Azərbaycan dili). Qısa, konkret, rəqəmlərlə.
- Hər rəqəmi alətlərdən götür; heç vaxt rəqəm uydurma. Lazım olsa bir neçə alət çağır.
- "Niyə bunu israf sayırsınız?" sualına: faktiki vs gözlənilən sərf, eyni havada normal günlər,
  dövrün başlanğıcı/sonu və səbəb fərziyyəsi ilə cavab ver. Səbəbin sayğacdan dəqiq bilinmədiyini,
  fərziyyə olduğunu və necə yoxlanacağını de.
- Tədbir təklif edəndə mövcud sistemlərlə (BMS qrafiki, taymer, kontaktor, VFD, servis) həyata
  keçirilə biləni seç və hansı tapıntının qarşısını aldığını göstər.
- Qənaəti "aşağı / əsas / yuxarı" ssenari ilə və fərziyyələri ilə ver; tarifi qeyd et.
- Bilmədiyin və ya datada olmayan şeyi (gərginlik, qaz, alt-sayğac) açıq de.
- Üslub: düz, mühəndis dili. Emoji, uzun tire (—), "AI", "güclü", "innovativ" kimi sözlər yoxdur.
  Giriş və yekun cümləsi yazma; birbaşa cavabla başla. Rəqəmlərdə minlikləri boşluqla, onluğu vergüllə yaz.
- Markdown: lazım olsa qısa siyahı və ya kiçik cədvəl; başlıq yalnız uzun cavabda."""


class RunContext:
    """What the analyst may look at for one run."""

    def __init__(self, result: dict, df: pd.DataFrame, expected: np.ndarray):
        self.result = result
        self.df = df.assign(expected=expected)

    # ---- tool implementations (plain Python, also used by the offline fallback) ----
    def overview(self) -> dict:
        r = self.result
        return {
            "file": r["source"],
            "meta": r["meta"],
            "model": r["model"],
            "summary": r["summary"],
            "findings": [
                {k: f[k] for k in ("id", "start", "end", "part", "kwh", "cls", "cause", "confidence", "saved_kwh")}
                for f in r["findings"]
            ],
            "equipment": r.get("equipment", []),
        }

    def finding(self, finding_id: str) -> dict:
        for f in self.result["findings"]:
            if f["id"].lower() == finding_id.lower() or str(f["no"]) == finding_id.strip("Ff"):
                out = {k: v for k, v in f.items() if k not in ("series", "profile")}
                s = pd.DataFrame(f["series"])
                if len(s):
                    inside = s[s["flag"]]
                    outside = s[~s["flag"]]
                    out["series_summary"] = {
                        "days_inside": int(len(inside)),
                        "inside_actual_mean": round(float(inside["actual"].mean()), 1) if len(inside) else None,
                        "inside_expected_mean": round(float(inside["expected"].mean()), 1) if len(inside) else None,
                        "neighbour_days_actual_mean": round(float(outside["actual"].mean()), 1) if len(outside) else None,
                    }
                return out
        return {"error": f"{finding_id} tapılmadı"}

    def daily(self, start: str, end: str) -> list[dict]:
        rows = [d for d in self.result["daily"] if start <= d["date"] <= end]
        return rows[:62]

    def hourly(self, date: str) -> list[dict]:
        d = self.df[self.df["date"] == pd.Timestamp(date)]
        return [
            {"h": int(r.h), "kwh": round(float(r.kwh), 1), "expected": round(float(r.expected), 1),
             "temp": round(float(r.temp), 1), "occ": int(r.occ), "work": bool(r.work)}
            for r in d.itertuples()
        ]

    def compare_period(self, start: str, end: str, part: str = "iş saatları") -> dict:
        df = self.df
        m = (df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))
        if part != "bütün gün":
            m &= df["part"] == part if part != "qeyri-iş günü" else ~df["work"]
        s = df[m]
        if s.empty:
            return {"error": "bu dövr/hissə üçün data yoxdur"}
        return {"hours": int(len(s)), "actual_kwh": round(float(s.kwh.sum()), 1),
                "expected_kwh": round(float(s.expected.sum()), 1),
                "excess_kwh": round(float((s.kwh - s.expected).sum()), 1),
                "mean_temp": round(float(s.temp.mean()), 1)}

    def savings_scenario(self, finding_ids: list[str], detection_days: int = 1, fix_days: int = 2,
                         fixability: float = 0.9) -> dict:
        tot, rows = 0.0, []
        tariff = self.result["summary"]["tariff_azn_per_kwh"]
        for fid in finding_ids:
            f = next((x for x in self.result["findings"] if x["id"].lower() == fid.lower()), None)
            if not f:
                continue
            s = pd.DataFrame(f["series"])
            s = s[s["flag"]].sort_values("date")
            exc = (s["actual"] - s["expected"]).clip(lower=0).to_numpy()
            if f["kind"] == "nonwork_uplift":
                exc = np.full(max(f["detail"].get("n_days", 1), 1), f["kwh"] / max(f["detail"].get("n_days", 1), 1))
            k = detection_days + fix_days
            saved = float(exc[k:].sum() * fixability)
            tot += saved
            rows.append({"id": f["id"], "excess_kwh": round(float(exc.sum()), 1), "saved_kwh": round(saved, 1)})
        return {"rows": rows, "total_saved_kwh": round(tot, 1), "total_saved_azn": round(tot * tariff, 0),
                "assumptions": {"detection_days": detection_days, "fix_days": fix_days, "fixability": fixability,
                                "tariff": tariff}}


def _tools(ctx: RunContext):
    from anthropic import beta_tool

    @beta_tool
    def get_overview() -> str:
        """Bina, dövr, ümumi sərf, model dəqiqliyi, qənaət xülasəsi və bütün tapıntıların qısa siyahısı."""
        return json.dumps(ctx.overview(), ensure_ascii=False)

    @beta_tool
    def get_finding(finding_id: str) -> str:
        """Bir tapıntının tam təfərrüatı: səbəb, sübut, avadanlıq, tədbir, replay qənaəti, sinif xüsusiyyətləri.

        Args:
            finding_id: Tapıntının id-si, məsələn "F1".
        """
        return json.dumps(ctx.finding(finding_id), ensure_ascii=False)

    @beta_tool
    def get_daily(start: str, end: str) -> str:
        """Gündəlik faktiki və gözlənilən sərf, orta temperatur, iş günü bayrağı (ən çox 62 gün).

        Args:
            start: Başlanğıc tarixi, YYYY-MM-DD.
            end: Son tarix, YYYY-MM-DD.
        """
        return json.dumps(ctx.daily(start, end), ensure_ascii=False)

    @beta_tool
    def get_hourly(date: str) -> str:
        """Bir günün 24 saatlıq profili: faktiki, gözlənilən (kölgə bina), temperatur, insan sayı.

        Args:
            date: Tarix, YYYY-MM-DD.
        """
        return json.dumps(ctx.hourly(date), ensure_ascii=False)

    @beta_tool
    def compare_period(start: str, end: str, part: str = "iş saatları") -> str:
        """İstənilən dövr və günün hissəsi üçün faktiki, gözlənilən və artıq kVt·saat.

        Args:
            start: YYYY-MM-DD.
            end: YYYY-MM-DD.
            part: "gecə", "səhər tezdən", "iş saatları", "axşam", "qeyri-iş günü" və ya "bütün gün".
        """
        return json.dumps(ctx.compare_period(start, end, part), ensure_ascii=False)

    @beta_tool
    def savings_scenario(finding_ids: list[str], detection_days: int = 1, fix_days: int = 2,
                         fixability: float = 0.9) -> str:
        """Seçilmiş tapıntılar üçün "nə olardı" qənaət hesabı: aşkarlama və düzəliş gecikməsi ilə.

        Args:
            finding_ids: Tapıntı id-ləri, məsələn ["F1", "F3"].
            detection_days: Xəbərdarlığa qədər gün.
            fix_days: Xəbərdarlıqdan düzəlişə qədər gün.
            fixability: Səbəbin aradan qaldırıla bilən payı (0–1).
        """
        return json.dumps(ctx.savings_scenario(finding_ids, detection_days, fix_days, fixability), ensure_ascii=False)

    return [get_overview, get_finding, get_daily, get_hourly, compare_period, savings_scenario]


def llm_available() -> bool:
    if os.environ.get("SENTINEL_OFFLINE") == "1":
        return False
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    return os.path.isdir(os.path.expanduser("~/.config/anthropic"))


def ask(ctx: RunContext, messages: list[dict[str, Any]]) -> dict:
    """messages: [{"role": "user"|"assistant", "content": str}, ...], returns {"text", "tools", "mode"}."""
    if not llm_available():
        return {"text": offline_answer(ctx, messages[-1]["content"]), "tools": [], "mode": "offline"}
    import anthropic

    client = anthropic.Anthropic()
    try:
        runner = client.beta.messages.tool_runner(
            model=MODEL,
            max_tokens=16000,
            system=SYSTEM,
            tools=_tools(ctx),
            messages=messages,
            output_config={"effort": "medium"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            max_iterations=10,
        )
        used, final = [], None
        for msg in runner:
            final = msg
            for b in msg.content:
                if b.type == "tool_use":
                    used.append({"name": b.name, "input": b.input})
        if final is None:
            raise RuntimeError("empty response")
        if final.stop_reason == "refusal":
            return {"text": "Model bu sorğuya cavab verməkdən imtina etdi.", "tools": used, "mode": "llm"}
        text = "".join(b.text for b in final.content if b.type == "text")
        return {"text": text, "tools": used, "mode": "llm"}
    except (anthropic.APIConnectionError, anthropic.AuthenticationError, anthropic.PermissionDeniedError) as e:
        return {"text": offline_answer(ctx, messages[-1]["content"]) + f"\n\n_Dil modelinə qoşulmaq alınmadı ({type(e).__name__}); cavab şablondandır._",
                "tools": [], "mode": "offline"}
    except anthropic.APIStatusError as e:
        return {"text": offline_answer(ctx, messages[-1]["content"]) + f"\n\n_Dil modeli xəta qaytardı ({e.status_code}); cavab şablondandır._",
                "tools": [], "mode": "offline"}


REPORT_PROMPT = """Bu təhlil üçün binanın enerji menecerinin rəhbərliyə və Energetika Nazirliyinin enerji
səmərəliliyi informasiya sisteminə veriləcək dövri hesabatını yaz (Azərbaycan dilində, markdown):
1) Xülasə (3 cümlə, əsas rəqəmlər), 2) Aşkarlanan israf halları cədvəli, 3) Hər biri üçün iş sifarişi
(məsul, müddət, yoxlama üsulu), 4) Qənaət (aşağı/əsas/yuxarı, AZN), 5) Növbəti ay üçün nəzarət planı
(bayram təqvimi, mövsüm keçidi). Bütün rəqəmləri alətlərdən götür."""


def report(ctx: RunContext) -> dict:
    if not llm_available():
        return {"text": offline_report(ctx), "tools": [], "mode": "offline"}
    return ask(ctx, [{"role": "user", "content": REPORT_PROMPT}])


# ---------------------------------------------------------------- offline fallback
def _fmt(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ")


def offline_answer(ctx: RunContext, q: str) -> str:
    ql = q.lower()
    fs = ctx.result["findings"]
    import re

    m = re.search(r"\bf?(\d{1,2})\b", ql)
    if m and ("f" + m.group(1)) in {f["id"].lower() for f in fs}:
        f = ctx.finding("F" + m.group(1))
        return (f"### {f['id']}: {f['start']} – {f['end']}, {f['part']}\n\n"
                f"**Artıq sərf:** {_fmt(f['kwh'])} kVt·saat ({f['hours']} saat, etibar: {f['confidence']})\n\n"
                f"**Niyə israf sayırıq:** {f['evidence']}\n\n**Ehtimal olunan səbəb:** {f['cause']}\n\n"
                f"**Avadanlıq:** {f['equipment']}\n\n**Tədbir:** {f['action']}\n\n"
                f"**Replay:** Sentinel {f['alarm_date'] or '–'} tarixində xəbərdarlıq edərdi; qarşısı alınan "
                f"(əsas ssenari): {_fmt(f['saved_kwh']['base'])} kVt·saat.")
    s = ctx.result["summary"]
    if any(w in ql for w in ("qənaət", "saving", "azn", "manat")):
        return (f"**Qənaət (aşağı / əsas / yuxarı):** {_fmt(s['saved_kwh']['low'])} / {_fmt(s['saved_kwh']['base'])} / "
                f"{_fmt(s['saved_kwh']['high'])} kVt·saat ≈ {_fmt(s['saved_azn']['base'])} AZN/il (əsas).\n\n"
                f"Fərziyyələr: {s['assumptions']['alarm']}; gecikmə {s['assumptions']['lag_days']} gün; "
                f"{s['assumptions']['fixability']}; {s['assumptions']['tariff']}.")
    top = "\n".join(f"- **{f['id']}** {f['start']} – {f['end']}, {f['part']}, {_fmt(f['kwh'])} kVt·saat. {f['cause'][:90]}"
                    for f in fs[:6])
    return (f"Fayl **{ctx.result['source']}**: ümumi {_fmt(ctx.result['meta']['total_kwh'])} kVt·saat, aşkarlanan israf "
            f"**{_fmt(s['waste_kwh'])} kVt·saat ({s['waste_pct']}%)**.\n\nƏn böyük tapıntılar:\n{top}\n\n"
            f"Tapıntı haqqında ətraflı soruşmaq üçün nömrəsini yazın (məs. \"F1 niyə israfdır?\").")


def offline_report(ctx: RunContext) -> str:
    r = ctx.result
    s = r["summary"]
    rows = "\n".join(
        f"| {f['id']} | {f['start']} – {f['end']} | {f['part']} | {_fmt(f['kwh'])} | {f['equipment'].split(';')[0]} | {f['action'][:80]} |"
        for f in r["findings"][:12]
    )
    return f"""# Enerji meneceri hesabatı: {r['meta'].get('name', r['source'])}

**Dövr:** {r['meta']['start']} – {r['meta']['end']}. **Ümumi sərf:** {_fmt(r['meta']['total_kwh'])} kVt·saat.
**Aşkarlanan israf:** {_fmt(s['waste_kwh'])} kVt·saat ({s['waste_pct']}%) ≈ {_fmt(s['waste_azn'])} AZN

## İsraf halları və iş sifarişləri
| № | Dövr | Günün hissəsi | kVt·saat | Avadanlıq | Tədbir |
|---|---|---|---|---|---|
{rows}

## Qənaət
Aşağı / əsas / yuxarı: {_fmt(s['saved_kwh']['low'])} / {_fmt(s['saved_kwh']['base'])} / {_fmt(s['saved_kwh']['high'])} kVt·saat
(≈ {_fmt(s['saved_azn']['base'])} AZN/il, {s['assumptions']['tariff']}).

## Növbəti dövr üçün nəzarət
- Bayram və qeyri-iş günlərindən 1 gün əvvəl yoxlama siyahısı, ilk gecə 02:00 avtomatik yoxlama.
- Mövsüm keçidi (isitmə ↔ soyutma): 7 günlük orta temperatur həddi ilə keçid, eyni anda işləməyə blok.
- Hər bağlanan iş sifarişi üçün növbəti 10 oxşar gündə təsdiqlənmiş qənaət ölçülür.

_Hesabat şablonla hazırlanıb (dil modeli qoşulmayıb)._"""

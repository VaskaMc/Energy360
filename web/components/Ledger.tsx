"use client";

import { useMemo } from "react";
import { CountUp } from "./Motion";
import { causeTitle, statusOf } from "@/lib/causes";
import { approx, azn, kwh, num, pct } from "@/lib/format";
import { exposureKwh, recurrence, RECURRENCE_LABEL } from "@/lib/recurrence";
import { useApp } from "@/lib/store";
import type { Intervention } from "@/lib/types";
import { Card, cx } from "./ui";

type Rec = Intervention & { measurement?: { status?: string; savings_kwh?: number } };

/** Found → approved → fixed → measured, in kWh and AZN. Built only from real decisions and M&V records. */
export function SavingsLedger() {
  const { summary, episodes } = useApp();
  const data = useMemo(() => {
    if (!summary) return null;
    const tariff = summary.building.tariff;
    const latest = new Map<number, Rec>();
    for (const r of (summary.interventions ?? []) as Rec[]) {
      const cur = latest.get(r.ep_id);
      if (!cur || r.version > cur.version) latest.set(r.ep_id, r);
    }
    const live = episodes.filter((e) => statusOf(e) !== "rejected");
    const approved = live.filter((e) => statusOf(e) === "approved");
    const fixed = approved.filter((e) => latest.get(e.ep_id)?.completion);
    const measured = fixed
      .map((e) => latest.get(e.ep_id)!)
      .filter((r) => r.measurement?.status === "measured")
      .reduce((s, r) => s + (r.measurement?.savings_kwh ?? 0), 0);
    const sum = (xs: typeof episodes) => xs.reduce((s, e) => s + e.excess_kwh, 0);
    return {
      tariff,
      stages: [
        { key: "found", label: "Tapılıb", hint: `${live.length} tapıntı`, kwh: sum(live) },
        { key: "approved", label: "Təsdiqlənib", hint: `${approved.length} tapıntı`, kwh: sum(approved) },
        { key: "fixed", label: "Düzəldilib", hint: `${fixed.length} müdaxilə`, kwh: sum(fixed) },
        { key: "measured", label: "Ölçülüb", hint: "düzəlişdən sonra sayğacla", kwh: measured },
      ],
      exposure: live
        .map((e) => ({ e, r: recurrence(e), next: exposureKwh(e) }))
        .sort((a, b) => b.next - a.next),
    };
  }, [summary, episodes]);

  if (!data) return null;
  const max = Math.max(data.stages[0].kwh, 1);
  const totalNext = data.exposure.reduce((s, x) => s + x.next, 0);

  return (
    <div className="grid items-start gap-6 lg:grid-cols-[1.25fr_1fr]">
      <Card className="p-5 sm:p-7">
        <h2 className="text-[24px] font-light sm:text-[26px]">Qənaət yolu</h2>
        <p className="mt-2 text-[16px] leading-relaxed text-ink-2">
          {data.stages[1].kwh > 0
            ? `Tapılan ${approx(data.stages[0].kwh * data.tariff)} AZN-dən ${approx(data.stages[1].kwh * data.tariff)} AZN-lik itki təsdiqlənib, ${approx(data.stages[2].kwh * data.tariff)} AZN-lik düzəldilib.`
            : `Tapılan ${approx(data.stages[0].kwh * data.tariff)} AZN-lik itkinin heç biri hələ təsdiqlənməyib: mühəndis hər tapıntını açıb qərar verməlidir.`}
        </p>
        <p className="mt-1 text-[13.5px] text-ink-3">Yalnız real qərar və ölçü qeydlərindən.</p>
        <div className="mt-6 space-y-4">
          {data.stages.map((s, i) => (
            <div key={s.key} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-2 sm:grid-cols-[120px_minmax(0,1fr)_150px]">
              <div>
                <p className="text-[14px] font-medium">{s.label}</p>
                <p className="text-[12.5px] text-ink-3">{s.hint}</p>
              </div>
              <div className="order-last col-span-2 h-7 bg-sunken sm:order-none sm:col-span-1">
                <div
                  className={cx("h-7 transition-[width] duration-500", i === 0 ? "bg-waste/80" : i === 3 ? "bg-ok" : "bg-accent/70")}
                  style={{ width: `${Math.max((s.kwh / max) * 100, s.kwh > 0 ? 1.5 : 0)}%` }}
                />
              </div>
              <div className="text-right">
                <p className="numeral text-[22px]">{azn(s.kwh * data.tariff)}</p>
                <p className="num text-[12.5px] text-ink-3">{kwh(s.kwh)}</p>
              </div>
            </div>
          ))}
        </div>
        <p className="mt-5 text-[12.5px] text-ink-3">
          Növbəti addım: tapıntını açın, təsdiqləyin və müdaxiləni qeyd edin. Düzəlişdən sonrakı sayğac məlumatı yüklənəndə qənaət avtomatik ölçülür.
        </p>
      </Card>

      <Card className="p-5 sm:p-7">
        <h2 className="text-[24px] font-light sm:text-[26px]">Düzəldilməsə gələn il</h2>
        <p className="mt-2 text-[16px] leading-relaxed text-ink-2">Səbəb düzəldilməsə, itki gələn il təkrarlanacaq: qrafik və köhnəlmə öz-özünə keçmir, mövsümi problemlər qayıdır.</p>
        <p className="numeral mt-4 text-[40px] text-waste sm:text-[48px]">≈ <CountUp value={totalNext * data.tariff} suffix=" AZN" /></p>
        <p className="mt-1.5 text-[13px] text-ink-3">
          {kwh(totalNext)} · bu ilki itkinin {pct(totalNext / Math.max(data.stages[0].kwh, 1), 0)}-i
        </p>
        <ul className="mt-5 divide-y divide-line">
          {data.exposure.map(({ e, r, next }) => (
            <li key={e.ep_id} className="flex items-center justify-between gap-3 py-2.5 text-[13.5px]">
              <span className="min-w-0">
                <span className="block truncate text-ink">{causeTitle(e.cause_class)}</span>
                <span className="block text-[12px] text-ink-3" title={RECURRENCE_LABEL[r].why}>
                  risk: {RECURRENCE_LABEL[r].label}
                </span>
              </span>
              <span className={cx("num shrink-0 font-medium", next > 0 ? "text-ink" : "text-ink-4")}>{next > 0 ? azn(next * data.tariff) : "–"}</span>
            </li>
          ))}
        </ul>
        <p className="mt-3 text-[12px] text-ink-4">
          Qayda: qrafik/ayar və köhnəlmə 100 %, mövsümi nasazlıq 60 %, birdəfəlik hadisə 0 %. {num(data.exposure.length)} tapıntı.
        </p>
      </Card>
    </div>
  );
}

"use client";

import { useEffect, useMemo, useState } from "react";
import { CountUp } from "@/components/Motion";
import { get } from "@/lib/api";
import { causeTitle } from "@/lib/causes";
import { alarmDay, approx, azn, day, ewReason, kwh, num, pctPoints, period } from "@/lib/format";
import { useApp } from "@/lib/store";
import type { EarlyWarning, Forecast, Trajectory } from "@/lib/types";
import { Legend, LineChart, CHART } from "@/components/charts";
import { Card, Empty, Notice, PageHeader, Segmented, Skeleton } from "@/components/ui";

export default function ForecastPage() {
  const { analysisId, summary, episodes } = useApp();
  const [days, setDays] = useState<"14" | "30">("30");
  const [fc, setFc] = useState<Forecast | null>(null);
  const [ew, setEw] = useState<EarlyWarning | null>(null);
  const [tr, setTr] = useState<Trajectory | null>(null);
  const [missing, setMissing] = useState(false);

  useEffect(() => {
    if (!analysisId) return;
    let alive = true;
    setFc(null);
    get<Forecast>(`/api/analyses/${analysisId}/forecast?days=${days}`)
      .then((r) => alive && setFc(r))
      .catch(() => alive && setMissing(true));
    return () => {
      alive = false;
    };
  }, [analysisId, days]);

  useEffect(() => {
    if (!analysisId) return;
    get<EarlyWarning>(`/api/analyses/${analysisId}/early-warning`).then(setEw).catch(() => setEw(null));
    get<Trajectory>(`/api/analyses/${analysisId}/trajectory`).then(setTr).catch(() => setTr(null));
  }, [analysisId]);

  const byId = useMemo(() => new Map(episodes.map((e) => [e.ep_id, e])), [episodes]);
  const rank = useMemo(() => new Map([...episodes].sort((a, b) => b.excess_kwh - a.excess_kwh).map((e, i) => [e.ep_id, i + 1])), [episodes]);

  if (!summary) return <Empty title="Əvvəlcə fayl yükləyin" body="Proqnoz binanın öyrənilmiş modelinə əsaslanır." />;

  // alerted findings first (largest avoidable first), then those the live replay would have missed
  const ewItems = [...(ew?.items ?? [])].sort((a, b) => Number(b.lead_days != null) - Number(a.lead_days != null) || b.avoidable_kwh - a.avoidable_kwh);
  const ewAlerted = ewItems.filter((i) => i.lead_days != null);
  const ewSaved = ewAlerted.reduce((s, i) => s + i.avoidable_azn, 0);
  const vs = ew?.validation?.synthetic;
  const vb = ew?.validation?.bdg2;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Əvvəlcədən xəbər verin."
        sub={
          ew && ewItems.length > 0
            ? `Energy360 ilin əvvəlindən bu binada işləsəydi, ${ewItems.length} itkidən ${ewAlerted.length} dənəsi barədə vaxtında xəbər verərdi və təxminən ${approx(ewSaved)} AZN qənaət olunardı.`
            : "İtkini nə qədər tez tutmaq olardı, açıq problem hara gedir, gələn ay nə qədər enerji və pul lazım olacaq."
        }
      />

      {missing && <Notice tone="info">Proqnoz xidməti bu serverdə hələ aktiv deyil.</Notice>}

      <Card className="p-5 sm:p-7">
        <div className="mb-1 flex flex-wrap items-start justify-between gap-4">
          <div>
            <h2 className="text-[24px] font-light sm:text-[26px]">Erkən xəbərdarlıq</h2>
            <p className="mt-2 max-w-[720px] text-[16px] leading-relaxed text-ink-2">
              {ewItems.length > 0
                ? `${ewItems.length} itkidən ${ewAlerted.length} dənəsi üçün siqnal vaxtında çıxardı.`
                : "Siqnal hesablanır."}{" "}
              <span className="text-ink-3">Model hər gün yalnız keçmiş günləri görür, sanki Energy360 yanvardan bu binada işləyirdi.</span>
            </p>
          </div>
          {ewAlerted.length > 0 && (
            <div className="sm:text-right">
              <p className="text-[12.5px] text-ink-3">Vaxtında reaksiya ilə qənaət</p>
              <p className="numeral text-[40px] text-ok"><CountUp value={ewSaved} suffix=" AZN" /></p>
              <p className="mt-1 text-[12.5px] text-ink-3">
                {ew?.avoidable_share != null && <>tapılan itkinin {num(ew.avoidable_share * 100)} %-i · </>}
                {ewAlerted.length} / {ewItems.length} tapıntıda siqnal
              </p>
            </div>
          )}
        </div>
        {ew ? (
          <div className="mt-5">
            {/* Phones: one block per finding */}
            <ol className="border-t border-line md:hidden">
              {ewItems.map((i) => {
                const e = byId.get(i.ep_id);
                return (
                  <li key={i.ep_id} className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 gap-y-1 border-b border-line py-3.5 text-[14px] last:border-0">
                    <span className="flex min-w-0 items-start gap-2">
                      <span className="mt-px inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-waste-weak text-[11px] font-semibold text-waste">{rank.get(i.ep_id)}</span>
                      <span className="text-ink">{e ? causeTitle(e.cause_class) : `#${i.ep_id}`}</span>
                    </span>
                    <span className="num text-right">
                      {i.lead_days != null ? <span className="font-medium">{azn(i.avoidable_azn)}</span> : <span className="text-ink-4">–</span>}
                    </span>
                    <span className="col-span-2 pl-7 text-[13px] text-ink-3">
                      {period(i.start, i.end)} · {num(i.duration_days)} gün ·{" "}
                      {i.lead_days != null ? <span className="text-accent">siqnal {alarmDay(i.lead_days)}</span> : ewReason(i.status)}
                      {i.lead_days != null && <span className="num"> · {kwh(i.avoidable_kwh)}</span>}
                    </span>
                  </li>
                );
              })}
            </ol>
            <div className="hidden overflow-x-auto md:block">
            <table className="w-full min-w-[720px] text-left text-[13.5px]">
              <thead className="text-[12.5px] text-ink-3">
                <tr className="border-b border-line">
                  <th className="py-2 pr-3 font-medium">Tapıntı</th>
                  <th className="px-3 py-2 font-medium">Dövr</th>
                  <th className="px-3 py-2 text-right font-medium">Siqnal</th>
                  <th className="px-3 py-2 text-right font-medium">Davam etdi</th>
                  <th className="py-2 pl-3 text-right font-medium">Qarşısı alınardı</th>
                </tr>
              </thead>
              <tbody>
                {ewItems.map((i) => {
                  const e = byId.get(i.ep_id);
                  return (
                    <tr key={i.ep_id} className="border-b border-line last:border-0">
                      <td className="py-3 pr-3">
                        <span className="mr-2 inline-flex h-5 w-5 items-center justify-center rounded-full bg-waste-weak text-[11px] font-semibold text-waste">{rank.get(i.ep_id)}</span>
                        {e ? causeTitle(e.cause_class) : `#${i.ep_id}`}
                      </td>
                      <td className="px-3 py-3 text-ink-2">{period(i.start, i.end)}</td>
                      {i.lead_days != null ? (
                        <td className="num px-3 py-3 text-right font-medium text-accent">{alarmDay(i.lead_days)}</td>
                      ) : (
                        <td className="px-3 py-3 text-right text-ink-4">{ewReason(i.status)}</td>
                      )}
                      <td className="num px-3 py-3 text-right text-ink-2">{num(i.duration_days)} gün</td>
                      <td className="num py-3 pl-3 text-right">
                        {i.lead_days != null ? (
                          <>
                            <span className="font-medium">{azn(i.avoidable_azn)}</span> <span className="text-ink-3">· {kwh(i.avoidable_kwh)}</span>
                          </>
                        ) : (
                          <span className="text-ink-4">–</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            </div>
            {vs && (
              <div className="mt-5 border-t border-line pt-4 text-[13.5px] text-ink-2">
                <p>
                  <span className="text-ink">Əvvəlcədən yoxlanılıb, modelin görmədiyi məlumatda.</span> {num(vs.years)} sintetik ildə ({num(vs.anomalies)} əkilmiş itki):
                  itkilərin {num(vs.honest.alerted * 100)} %-i siqnallanıb (median {num(vs.honest.median_lead_days, 1)} gün), enerjinin{" "}
                  {num(vs.honest.avoidable_share * 100)} %-nin qarşısı alına bilərdi, ildə {num(vs.honest.false_alarms_per_year, 1)} yalançı siqnal.
                  {vb && (
                    <>
                      {" "}
                      {num(vb.buildings)} real binada (açıq tədqiqat məlumatı): {num(vb.honest.alerted * 100)} % siqnal, {num(vb.honest.avoidable_share * 100)} % qarşısı alına bilən enerji, ildə{" "}
                      {num(vb.honest.false_alarms_per_year, 1)} yalançı siqnal.
                    </>
                  )}{" "}
                  Qısa sıçrayışlar və tək günlər adətən tutulmur.
                </p>
              </div>
            )}
            <details className="mt-3 text-[12.5px] text-ink-3">
              <summary className="cursor-pointer py-3">Necə hesablanır</summary>
              <p className="mt-2">{ew.method}</p>
            </details>
          </div>
        ) : (
          !missing && <Skeleton className="mt-5 h-40 w-full" />
        )}
      </Card>

      {tr && tr.items.length > 0 && (
        <Card className="p-5 sm:p-7">
          <h2 className="text-[24px] font-light sm:text-[26px]">Açıq problem hara gedir</h2>
          <p className="mt-2 max-w-[720px] text-[16px] leading-relaxed text-ink-2">
            {tr.items.length} problem gündən-günə böyüyür: düzəldilməsə, növbəti 30 gündə təxminən{" "}
            <span className="num text-waste">{approx(tr.items.reduce((s, t) => s + t.next_30d_azn, 0))} AZN</span> əlavə itəcək.
          </p>
          <div className="mt-5 grid gap-6 md:grid-cols-2">
            {tr.items.map((t) => {
              const e = byId.get(t.ep_id);
              return (
                <div key={t.ep_id} className="border border-line p-4 sm:p-5">
                  <p className="font-medium">
                    {rank.get(t.ep_id)}. {e ? causeTitle(e.cause_class) : `#${t.ep_id}`}
                  </p>
                  <p className="mt-1 text-[13.5px] text-ink-2">
                    İtki hər gün təxminən <span className="num font-medium text-ink">{num(t.slope_kwh_per_day, 1)} kVt·s</span> artır
                    {t.days_to_threshold === 0 && <>; artıq gözləniləndən 30 %-dən çox yuxarıdır</>}
                    {t.days_to_threshold != null && t.days_to_threshold > 0 && (
                      <>
                        ; <span className="num font-medium text-ink">{num(t.days_to_threshold)} gün</span> sonra gözləniləndən 30 % yuxarı olar
                      </>
                    )}
                    . Növbəti 30 gündə <span className="num font-medium text-waste">{azn(t.next_30d_azn)}</span> ({kwh(t.next_30d_kwh)}).
                  </p>
                  <div className="mt-3">
                    <LineChart
                      height={140}
                      labels={t.projection.map((p) => p.date)}
                      lines={[{ name: "Gündəlik itki", values: t.projection.map((p) => p.excess_kwh), color: CHART.waste }]}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </Card>
      )}

      <Card className="p-5 sm:p-7">
        <div className="mb-4 flex flex-wrap items-start justify-between gap-4">
          <div>
            <h2 className="text-[24px] font-light sm:text-[26px]">Gələn {days} gün</h2>
            {fc && (
              <p className="mt-2 max-w-[720px] text-[16px] leading-relaxed text-ink-2">
                Bina təxminən {approx(fc.total.expected_azn)} AZN-lik elektrik işlədəcək; problemlər düzəldilməsə, üstəlik {approx(fc.total.unfixed_extra_azn)} AZN.
              </p>
            )}
            <p className="mt-1 text-[13.5px] text-ink-3">
              {fc ? `${day(fc.from, true)} – ${day(fc.to, true)} · hava: ${fc.weather_source === "open-meteo" ? "Open-Meteo proqnozu" : "bu günlərin tipik havası"}` : "Gözlənilən gündəlik sərfiyyat və ehtimal aralığı"}
            </p>
          </div>
          <Segmented
            value={days}
            onChange={setDays}
            options={[
              { value: "14", label: "14 gün" },
              { value: "30", label: "30 gün" },
            ]}
          />
        </div>
        {fc ? (
          <>
            <div className="mb-5 grid gap-6 sm:grid-cols-3">
              <div>
                <p className="text-[12.5px] text-ink-3">Gözlənilən sərfiyyat</p>
                <p className="numeral text-[30px] sm:text-[34px]">{kwh(fc.total.expected_kwh)}</p>
                <p className="num text-[13px] text-ink-3">{azn(fc.total.expected_azn)}</p>
              </div>
              <div>
                <p className="text-[12.5px] text-ink-3">Problemlər düzəldilməsə əlavə</p>
                <p className="numeral text-[30px] sm:text-[34px] text-waste">+{kwh(fc.total.unfixed_extra_kwh)}</p>
                <p className="num text-[13px] text-ink-3">{azn(fc.total.unfixed_extra_azn)}</p>
              </div>
              <div>
                <p className="text-[12.5px] text-ink-3">Proqnoz modelinin dəqiqliyi</p>
                <p className="numeral text-[30px] sm:text-[34px]">±{pctPoints(fc.backtest.mape_daily, 1)}</p>
                <p className="text-[13px] text-ink-3">
                  gündəlik xəta · saatlıq CV(RMSE) {pctPoints(fc.backtest.cv_rmse_hourly, 1)}, {fc.backtest.window.test} üzrə
                </p>
              </div>
            </div>
            <Legend
              items={[
                { label: "Gözlənilən", color: CHART.actual },
                { label: "Düzəldilməsə", color: CHART.waste, dash: true },
                { label: "Ehtimal aralığı (P10–P90)", color: "var(--band)", fill: true },
              ]}
            />
            <div className="mt-2">
              <LineChart
                labels={fc.daily.map((d) => d.date)}
                band={{ lo: fc.daily.map((d) => d.p10), hi: fc.daily.map((d) => d.p90), name: "P10–P90" }}
                lines={[
                  { name: "Gözlənilən", values: fc.daily.map((d) => d.expected_kwh), color: CHART.actual, width: 2 },
                  { name: "Düzəldilməsə", values: fc.daily.map((d) => d.if_unfixed_kwh), color: CHART.waste, dash: true },
                ]}
              />
            </div>
            <details className="mt-3 text-[12.5px] text-ink-3">
              <summary className="cursor-pointer py-2">Dəqiqlik necə yoxlanılıb</summary>
              <p className="mt-1">
                Model {fc.backtest.window.train} üzərində öyrədilib, {fc.backtest.window.test} ({fc.backtest.window.test_days} gün) üzərində yoxlanılıb: həmin ayları görməyib. ASHRAE Guideline 14 həddi saatlıq CV(RMSE) üçün 30 %-dir.
              </p>
            </details>
          </>
        ) : (
          !missing && <Skeleton className="h-[260px] w-full" />
        )}
      </Card>
    </div>
  );
}

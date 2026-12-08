"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { ApiError, get } from "@/lib/api";
import { causeTitle } from "@/lib/causes";
import { azn, dateTime, kwh, num, pct, pctPoints, period } from "@/lib/format";
import { useApp } from "@/lib/store";
import { CountUp } from "@/components/Motion";
import { Button, Meter, Notice, PageHeader, Skeleton, cx } from "@/components/ui";
import { PARTS, type Portfolio, type PortfolioAnalysed, type PortfolioEmpty } from "./data";
import { ScaleTest } from "./Scale";

// № | building | first job | findings | part of day | kWh | AZN/yr (mobile: № | building + first job | AZN/yr)
const GRID =
  "grid grid-cols-[28px_minmax(0,1fr)_auto] gap-x-4 gap-y-2 md:grid-cols-[40px_minmax(0,1.25fr)_minmax(0,1.5fr)_84px_minmax(0,0.9fr)_112px_168px] md:gap-x-5";

export default function PortfolioPage() {
  const { me, buildings, analysisId, setBuilding, setAnalysis, setUploadOpen } = useApp();
  const router = useRouter();
  const [data, setData] = useState<Portfolio | null>(null);
  const [state, setState] = useState<"loading" | "ok" | "missing" | "error">("loading");
  const [err, setErr] = useState("");

  useEffect(() => {
    if (!me) return;
    let alive = true;
    get<Portfolio>("/api/portfolio")
      .then((r) => {
        if (!alive) return;
        setData(r);
        setState("ok");
      })
      .catch((e) => {
        if (!alive) return;
        if (e instanceof ApiError && e.status === 404) setState("missing");
        else {
          setErr(e instanceof Error ? e.message : String(e));
          setState("error");
        }
      });
    return () => {
      alive = false;
    };
  }, [me, buildings.length, analysisId]);

  const canUpload = me?.role === "engineer" || me?.role === "analyst";
  const openBuilding = (x: PortfolioAnalysed) => {
    // the store keeps the chosen analysis when it loads the building's list, so the findings page opens on it
    setAnalysis(x.analysis_id);
    setBuilding(x.building_id);
    router.push("/");
  };
  const uploadFor = (x: PortfolioEmpty) => {
    setBuilding(x.building_id);
    setUploadOpen(true);
  };

  const done = (data?.items.filter((x) => x.status === "analysed") ?? []) as PortfolioAnalysed[];
  const empty = (data?.items.filter((x) => x.status === "no_analysis") ?? []) as PortfolioEmpty[];
  const max = Math.max(...done.map((x) => x.open.azn_year), 1);
  const t = data?.totals;
  const anyOverlap = done.some((x) => x.overlapping_rows > 0);
  const anyScaled = done.some((x) => x.annualised);

  return (
    <div>
      <PageHeader
        kicker="Bütün binalar bir sırada"
        title="Mühəndis əvvəlcə hara getsin?"
        sub="Hər binanın son təhlili bir sətirdə, hələ həll olunmamış itkinin illik dəyərinə görə sıralanıb. Sətrə klikləyin: həmin binanın tapıntıları açılır."
      />

      {state === "missing" && <Notice tone="info">Portfel xidməti bu serverdə hələ aktiv deyil.</Notice>}
      {state === "error" && <Notice tone="error">Portfel yüklənmədi: {err}</Notice>}
      {state === "loading" && (
        <div className="space-y-4">
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-full" />
        </div>
      )}

      {data && t && (
        <section aria-labelledby="mine-title">
          <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
            <div>
              <h2 id="mine-title" className="text-[30px] font-light">
                Sizin binalar
              </h2>
              <p className="mt-1 text-[13.5px] text-ink-3">
                {num(t.analysed)} / {num(t.buildings)} bina təhlil olunub · {num(t.hours)} saat · rədd edilən və düzəldilən tapıntılar sıradan çıxılır
              </p>
            </div>
          </div>

          <div className="grid grid-cols-2 border-y border-line md:grid-cols-4" aria-label="Portfel rəqəmləri">
            {[
              { node: <CountUp value={t.open_azn_year} />, label: ["AZN / il", "açıq itki"], waste: true },
              { node: <CountUp value={t.excess_kwh} />, label: ["kVt·saat", "artıq"] },
              { node: <CountUp value={t.open_findings} />, label: ["tapıntı", `${num(t.findings)}-dən açıq`] },
              { node: t.excess_pct != null ? <CountUp value={t.excess_pct} digits={1} suffix=" %" /> : "–", label: ["sərfiyyatın", "artıq payı"] },
            ].map((s, i) => (
              <div key={i} className={cx("motion-rise flex items-center gap-3.5 py-7 pr-4", i > 0 && "md:border-l md:border-line md:pl-6")} style={{ animationDelay: `${200 + i * 90}ms` }}>
                <span className={cx("numeral text-[40px] md:text-[50px]", s.waste ? "text-mercan" : "text-ink")}>{s.node}</span>
                <span className="text-[28px] font-extralight text-mercan" aria-hidden>
                  /
                </span>
                <span className="eyebrow text-[10.5px] text-ink-3">
                  {s.label[0]}
                  <br />
                  {s.label[1]}
                </span>
              </div>
            ))}
          </div>

          <div className={cx(GRID, "mt-8 hidden border-b border-line-strong pb-3 text-ink-4 md:grid")} aria-hidden>
            <span className="eyebrow text-[10.5px]">№</span>
            <span className="eyebrow text-[10.5px]">Bina</span>
            <span className="eyebrow text-[10.5px]">Birinci iş</span>
            <span className="eyebrow text-right text-[10.5px]">Açıq / cəmi</span>
            <span className="eyebrow text-[10.5px]">Günün hissəsi</span>
            <span className="eyebrow text-right text-[10.5px]">kVt·saat</span>
            <span className="eyebrow text-right text-[10.5px]">AZN / il, açıq</span>
          </div>

          <ol className="mt-4 md:mt-0" aria-label="Binalar, birinci iş yuxarıda">
            {done.map((x, i) => (
              <li key={x.building_id} className="motion-rise" style={{ animationDelay: `${300 + i * 60}ms` }}>
                <button
                  onClick={() => openBuilding(x)}
                  className={cx(GRID, "row-hover w-full items-center border-b border-line py-5 text-left transition-colors hover:bg-sunken")}
                  aria-label={`${x.name}: tapıntıları aç`}
                >
                  <span className="num self-start pt-0.5 text-ink-4 md:self-center md:pt-0">{String(x.rank).padStart(2, "0")}</span>
                  <span className="min-w-0">
                    <span className="block truncate text-[17px] text-ink">{x.name}</span>
                    <span className="block truncate text-[12.5px] text-ink-4">
                      {period(x.period.start, x.period.end)} · {num(x.hours)} saat · {dateTime(x.created_at)}
                    </span>
                  </span>
                  <FirstJob x={x} />
                  <span className="hidden text-right md:block">
                    <span className="num block text-[15px] text-ink-2">
                      {num(x.open.findings)} <span className="text-ink-4">/ {num(x.findings)}</span>
                    </span>
                    {x.decisions.approved + x.decisions.fixed > 0 && (
                      <span className="block text-[12px] text-ink-4">
                        {num(x.decisions.approved)} təsdiq · {num(x.decisions.fixed)} düzəliş
                      </span>
                    )}
                  </span>
                  <PartCell parts={x.parts} />
                  <span className="hidden text-right md:block">
                    <span className="num block text-[15px] text-ink-2">
                      {num(x.excess_kwh)}
                      {x.overlapping_rows > 0 && (
                        <span className="text-ink-4" title={`${x.overlapping_rows} sətir vaxtca üst-üstə düşür: cəm bəzi saatları iki dəfə sayır`}>
                          *
                        </span>
                      )}
                    </span>
                    {x.excess_pct != null && <span className="num block text-[12px] text-ink-4">{pctPoints(x.excess_pct, 1)} sərfiyyatın</span>}
                  </span>
                  <span className="col-start-3 row-start-1 min-w-[96px] text-right md:col-start-auto md:row-start-auto">
                    <span className="num block text-[17px] text-mercan" title={x.annualised ? "Fayl bir il deyil: dəyər ilə miqyaslanıb" : undefined}>
                      {x.open.azn_year > 0 ? `${x.annualised ? "≈ " : ""}${num(x.open.azn_year)}` : "–"}
                    </span>
                    <span className="mt-2 block">
                      <Meter value={x.open.azn_year / max} />
                    </span>
                    {x.open.azn_year === 0 && x.findings > 0 && <span className="mt-1 block text-[12px] text-ink-4">hamısına baxılıb</span>}
                  </span>
                </button>
              </li>
            ))}
            {empty.map((x) => (
              <li key={x.building_id} className={cx(GRID, "items-center border-b border-line py-5")}>
                <span className="text-ink-4">–</span>
                <span className="min-w-0">
                  <span className="block truncate text-[17px] text-ink-2">{x.name}</span>
                  <span className="block text-[12.5px] text-ink-4">Təhlil yoxdur</span>
                </span>
                <span className="col-span-2 col-start-2 text-[13.5px] text-ink-3 md:col-span-4 md:col-start-auto">Sayğac faylı yüklənəndə bu bina sıraya qoşulur.</span>
                <span className="col-start-3 row-start-1 text-right md:col-start-auto md:row-start-auto">
                  {canUpload && (
                    <Button size="sm" onClick={() => uploadFor(x)}>
                      Fayl yüklə
                    </Button>
                  )}
                </span>
              </li>
            ))}
          </ol>

          <p className="mt-4 text-[12.5px] leading-[1.6] text-ink-4">
            AZN hər binanın öz tarifi ilə (cəmi {azn(t.azn_year)} / il, o cümlədən baxılmış tapıntılar).
            {anyScaled && " ≈: fayl bir il deyil, dəyər ilə miqyaslanıb."}
            {anyOverlap && " *: bu binanın cədvəlində bəzi sətirlər vaxtca üst-üstə düşür, cəm bəzi saatları iki dəfə sayır."}
            {done.length === 1 && canUpload && " Başqa binanı əlavə etmək üçün: Fayl yüklə → Yeni bina."}
          </p>
        </section>
      )}

      <ScaleTest />
    </div>
  );
}

/** The largest open finding: what the engineer checks first in this building. */
function FirstJob({ x }: { x: PortfolioAnalysed }) {
  const f = x.first_finding;
  return (
    <span className="col-span-2 col-start-2 min-w-0 md:col-span-1 md:col-start-auto">
      {f ? (
        <>
          <span className="block truncate text-[15px] text-ink-2">{causeTitle(f.cause_class)}</span>
          <span className="block truncate text-[12.5px] text-ink-4">
            {period(f.start_date, f.end_date)} · {f.part_of_day} · {kwh(f.excess_kwh)}
          </span>
        </>
      ) : (
        <span className="text-[14px] text-ink-4">Açıq tapıntı yoxdur</span>
      )}
    </span>
  );
}

/** Where the waste sits in the day: the largest part and its share; all parts on hover. */
function PartCell({ parts }: { parts: Record<string, number> }) {
  const total = Object.values(parts).reduce((s, v) => s + v, 0);
  const top = Object.entries(parts).sort((a, b) => b[1] - a[1])[0];
  const title = PARTS.filter((p) => parts[p] > 0)
    .map((p) => `${p}: ${pct(parts[p] / total, 0)}`)
    .join(" · ");
  return (
    <span className="hidden min-w-0 md:block" title={title}>
      {top && total > 0 ? (
        <>
          <span className="block truncate text-[14.5px] text-ink-2">{top[0]}</span>
          <span className="num block text-[12px] text-ink-4">{pct(top[1] / total, 0)} artığın</span>
        </>
      ) : (
        <span className="text-ink-4">–</span>
      )}
    </span>
  );
}

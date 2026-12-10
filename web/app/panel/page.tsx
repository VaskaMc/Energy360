"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { download, get } from "@/lib/api";
import { causeTitle, statusOf, type StatusKey } from "@/lib/causes";
import { approx, dateTime, num, pct, period } from "@/lib/format";
import { useApp } from "@/lib/store";
import type { EarlyWarning, Episode } from "@/lib/types";
import { FindingDrawer } from "@/components/Finding";
import { Downloads } from "@/components/Downloads";
import { Button, Empty, Meter, Notice, Segmented, Skeleton, StatusText, cx } from "@/components/ui";

type Filter = "all" | StatusKey;

const LINK = "inline text-ink underline decoration-line-strong decoration-1 underline-offset-[6px] hover:decoration-mercan";

export default function FindingsPage() {
  const { summary, episodes, loading, error, analysisId, analyses, removeAnalysis, setUploadOpen, openUpload, me } = useApp();
  const [removing, setRemoving] = useState(false);
  const [open, setOpen] = useState<number | null>(null);
  // /?f=<finding id> opens that finding (links from the Canlı page)
  useEffect(() => {
    const f = Number(new URLSearchParams(window.location.search).get("f"));
    if (f) queueMicrotask(() => setOpen(f));
  }, []);
  const [filter, setFilter] = useState<Filter>("all");
  const [view, setView] = useState<"list" | "table">("list");
  const [withRejected, setWithRejected] = useState(false);
  const [approvedOnly, setApprovedOnly] = useState(false);
  const [ew, setEw] = useState<EarlyWarning | null>(null);
  const tableRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!analysisId) return;
    let alive = true;
    get<EarlyWarning>(`/api/analyses/${analysisId}/early-warning`)
      .then((r) => {
        if (alive) setEw(r);
      })
      .catch(() => {
        if (alive) setEw(null);
      });
    return () => {
      alive = false;
    };
  }, [analysisId, episodes.length]);

  const sorted = useMemo(() => [...episodes].sort((a, b) => b.excess_kwh - a.excess_kwh), [episodes]);
  const rank = useMemo(() => new Map(sorted.map((e, i) => [e.ep_id, i + 1])), [sorted]);
  const ewMap = useMemo(() => new Map((ew?.items ?? []).map((i) => [i.ep_id, i])), [ew]);
  const visible = sorted.filter((e) => filter === "all" || statusOf(e) === filter);

  if (loading && !summary) return <LoadingState />;
  if (error && !summary) return <Notice tone="error">Server ilə əlaqə alınmadı: {error}</Notice>;
  if (!summary)
    return (
      <>
        <Empty
          title="Hələ təhlil yoxdur"
          body="Binanın saatlıq sayğac faylını yükləyin. Energy360 kölgə binanı qurur, artıq sərfiyyatı tapır, səbəbini və dəyərini göstərir."
          action={
            me && (me.role === "engineer" || me.role === "analyst") ? (
              <div className="flex flex-wrap gap-3">
                <Button variant="primary" onClick={() => setUploadOpen(true)}>
                  Fayl yüklə
                </Button>
                <Button onClick={() => openUpload("sample")}>Demo məlumatını yüklə</Button>
              </div>
            ) : undefined
          }
        />
        <Downloads />
      </>
    );

  const tariff = summary.building.tariff;
  const share = summary.excess_kwh / summary.total_kwh;
  const top3 = sorted.slice(0, 3).reduce((s, e) => s + e.excess_kwh, 0);
  const year = summary.series[0]?.timestamp.slice(0, 4);
  const counts = {
    all: sorted.length,
    pending: sorted.filter((e) => statusOf(e) === "pending").length,
    approved: sorted.filter((e) => statusOf(e) === "approved").length,
    needs_check: sorted.filter((e) => statusOf(e) === "needs_check").length,
    rejected: sorted.filter((e) => statusOf(e) === "rejected").length,
  };
  const opened = sorted.find((e) => e.ep_id === open) ?? null;
  const meta = analyses.find((a) => a.analysis_id === analysisId);

  return (
    <div>
      {summary.issues.length > 0 && (
        <div className="mb-10">
          <Notice tone="warn">
            <span className="eyebrow mr-3 text-info">Fayl düzəlişlərlə oxundu</span>
            {summary.issues.join(" · ")}
          </Notice>
        </div>
      )}

      <section>
        <h1 className="display motion-rise max-w-[1100px] text-[34px] sm:text-[44px] md:text-[60px]" style={{ animationDelay: "120ms" }}>
          {sorted.length ? (
            <>
              Bu bina {year}-ci ildə təxminən <span className="whitespace-nowrap text-mercan">{approx(summary.excess_kwh * tariff)} AZN-lik</span> elektrik enerjisini boşa sərf edib.
            </>
          ) : (
            <>Bu faylda artıq sərf tapılmadı.</>
          )}
        </h1>
        {sorted.length > 0 && (
          <p className="motion-rise mt-5 max-w-[920px] text-[17px] font-light leading-[1.5] text-ink-2 sm:text-[19px]" style={{ animationDelay: "320ms" }}>
            Bu, illik sərfin {pct(share)}-i deməkdir ({num(summary.excess_kwh)} kVt·saat). {sorted.length} tapıntı var
            {sorted.length > 3 && <>; ən böyük üçü itkinin {pct(top3 / summary.excess_kwh, 0)}-ni verir</>}.
          </p>
        )}
        {meta && (
          <p className="mt-4 text-[13px] text-ink-4">
            Təhlil: {dateTime(meta.created_at)} · {num(summary.series.length)} saat
          </p>
        )}
        {meta?.sample && (me?.role === "engineer" || me?.role === "analyst") && (
          <p className="mt-4 text-[15px] text-ink-3">
            Bu, demo məlumatıdır: təşkilatçıların 2025 faylı.{" "}
            <button
              type="button"
              disabled={removing}
              className="hit text-ink underline decoration-line-strong underline-offset-4 hover:decoration-mercan disabled:opacity-50"
              onClick={async () => {
                setRemoving(true);
                try {
                  if (analysisId) await removeAnalysis(analysisId);
                } finally {
                  setRemoving(false);
                }
              }}
            >
              {removing ? "Silinir…" : "Demo məlumatını sil"}
            </button>
          </p>
        )}
      </section>

      {sorted.length > 0 && (
        <section className="mt-12 md:mt-14" aria-labelledby="todo-title">
          <h2 id="todo-title" className="text-[28px] font-light sm:text-[30px]">
            Əvvəlcə bunları edin
          </h2>
          <p className="mt-2 max-w-[820px] text-[14.5px] text-ink-3">
            Ən baha üç itki. Səbəblər sayğac məlumatından çıxarılan ehtimaldır: hər birini yerində yoxlayın.
          </p>
          <ol className="mt-6 grid gap-5 lg:grid-cols-3">
            {sorted.slice(0, 3).map((e, i) => (
              <li key={e.ep_id} className="motion-rise flex flex-col border border-line bg-surface p-6" style={{ animationDelay: `${420 + i * 110}ms` }}>
                <p className="text-[19px] leading-snug text-ink">
                  <span className="num mr-2 text-mercan">{i + 1}.</span>
                  {e.plain?.what ?? causeTitle(e.cause_class)}.
                </p>
                <p className="mt-3 text-[14px] leading-relaxed text-ink-3">{e.plain?.fact ?? `${period(e.start_date, e.end_date)} · ${e.part_of_day}`}.</p>
                <p className="mt-5 text-[13px] font-medium text-ink-3">Nə etməli</p>
                <p className="mt-1 text-[15.5px] leading-relaxed text-ink-2">{e.plain?.steps[0] ?? e.action}</p>
                {e.plain && <p className="mt-2 text-[13.5px] text-ink-3">İcraçı: {e.plain.who}</p>}
                <p className="mt-5 text-[15.5px] text-ink">
                  İtki: təxminən <span className="num text-mercan">{approx(e.excess_kwh * tariff)} AZN</span>
                </p>
                <div className="mt-auto flex flex-wrap gap-x-6 gap-y-1 pt-5">
                  <button className={`${LINK} hit text-[14px]`} onClick={() => setOpen(e.ep_id)}>
                    Sübuta bax
                  </button>
                  <button
                    className={`${LINK} hit text-[14px]`}
                    onClick={() => download(`/api/analyses/${analysisId}/episodes/${e.ep_id}/work-order.pdf`, `Energy360-is-tapsirigi-${e.ep_id}.pdf`)}
                  >
                    İş tapşırığı (PDF)
                  </button>
                </div>
              </li>
            ))}
          </ol>
        </section>
      )}

      <section ref={tableRef} className="mt-16 scroll-mt-28 md:mt-20">
        <div className="mb-5 flex flex-wrap items-end justify-between gap-5">
          <div className="flex flex-wrap items-center gap-8">
            <h2 className="text-[28px] font-light sm:text-[30px]">Bütün tapıntılar</h2>
            <Segmented
              value={view}
              onChange={setView}
              options={[
                { value: "list", label: "Siyahı" },
                { value: "table", label: "Hesabat cədvəli" },
              ]}
            />
          </div>
          <div className="flex flex-wrap items-center gap-3">
            {view === "list" ? (
              <select className="select" value={filter} onChange={(e) => setFilter(e.target.value as Filter)} aria-label="Status">
                <option value="all">Hamısı ({counts.all})</option>
                <option value="pending">Baxılmayıb ({counts.pending})</option>
                <option value="approved">Təsdiqlənib ({counts.approved})</option>
                <option value="needs_check">Yoxlama lazımdır ({counts.needs_check})</option>
                <option value="rejected">Rədd edilib ({counts.rejected})</option>
              </select>
            ) : (
              <>
                <label className="mr-2 flex min-h-11 items-center gap-2 text-[14px] text-ink-3">
                  <input type="checkbox" checked={withRejected && !approvedOnly} disabled={approvedOnly} onChange={(e) => setWithRejected(e.target.checked)} /> Rədd edilənlər də
                </label>
                <label className={cx("mr-2 flex min-h-11 items-center gap-2 text-[14px]", counts.approved ? "text-ink-3" : "text-ink-4")} title={counts.approved ? undefined : "Hələ təsdiqlənmiş tapıntı yoxdur"}>
                  <input type="checkbox" checked={approvedOnly} disabled={!counts.approved} onChange={(e) => setApprovedOnly(e.target.checked)} /> Yalnız təsdiqlənənlər
                </label>
              </>
            )}
            <Button size="sm" onClick={() => download(`/api/analyses/${analysisId}/report.pdf`, "Energy360-audit.pdf")} title="Tapıntılar, sübut, iş tapşırıqları və qənaət: çap üçün">
              Audit PDF
            </Button>
            <Button size="sm" onClick={() => download(`/api/analyses/${analysisId}/export?format=xlsx&include_rejected=${withRejected}&approved_only=${approvedOnly && counts.approved > 0}`, "Energy360.xlsx")}>
              Excel
            </Button>
            <Button size="sm" onClick={() => download(`/api/analyses/${analysisId}/export?format=csv&include_rejected=${withRejected}&approved_only=${approvedOnly && counts.approved > 0}`, "Energy360.csv")}>
              CSV
            </Button>
          </div>
        </div>
        {view === "list" ? (
          <FindingsTable rows={visible} rank={rank} tariff={tariff} max={sorted[0]?.excess_kwh ?? 1} onOpen={setOpen} />
        ) : (
          <ReportTable rows={sorted.filter((e) => (approvedOnly && counts.approved ? statusOf(e) === "approved" : withRejected || statusOf(e) !== "rejected"))} onOpen={setOpen} />
        )}
      </section>

      <FindingDrawer e={opened} rank={opened ? rank.get(opened.ep_id)! : 0} ew={opened ? ewMap.get(opened.ep_id) : undefined} onClose={() => setOpen(null)} />
    </div>
  );
}

function FindingsTable({
  rows,
  rank,
  tariff,
  max,
  onOpen,
}: {
  rows: Episode[];
  rank: Map<number, number>;
  tariff: number;
  max: number;
  onOpen: (id: number) => void;
}) {
  if (!rows.length) return <p className="border-y border-line py-10 text-center text-ink-3">Bu statusda tapıntı yoxdur.</p>;
  return (
    <>
      {/* Phones and tablets: one row per finding, the AZN always in view. */}
      <ol className="border-t border-line-strong lg:hidden">
        {rows.map((e, idx) => {
          return (
            <li key={e.ep_id} className="motion-rise" style={{ animationDelay: `${idx * 50}ms` }}>
              <button
                data-finding-row
                onClick={() => onOpen(e.ep_id)}
                className="grid w-full grid-cols-[30px_minmax(0,1fr)_auto] items-start gap-x-3 border-b border-line py-4 text-left transition-colors hover:bg-sunken active:bg-sunken sm:grid-cols-[44px_minmax(0,1fr)_auto] sm:gap-x-5"
              >
                <span className="num pt-[3px] text-ink-4">{rank.get(e.ep_id)}</span>
                <span className="min-w-0">
                  <span className="block text-[17px] leading-snug text-ink">{causeTitle(e.cause_class)}</span>
                  <span className="mt-1 block text-[13.5px] text-ink-3">{e.plain?.fact ?? `${period(e.start_date, e.end_date)} · ${e.part_of_day}`}</span>
                  <span className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1">
                    <StatusText status={statusOf(e)} />
                  </span>
                </span>
                <span className="text-right">
                  <span className="num block text-[17px] text-mercan">{num(e.excess_kwh * tariff)}</span>
                  <span className="eyebrow block text-ink-4">AZN</span>
                  <span className="num mt-1 block text-[12.5px] text-ink-4">{num(e.excess_kwh)} kVt·s</span>
                </span>
                <span className="col-span-2 col-start-2 mt-3 block">
                  <Meter value={e.excess_kwh / max} />
                </span>
              </button>
            </li>
          );
        })}
      </ol>
    <div className="hidden overflow-x-auto lg:block">
      <table className="w-full min-w-[960px] text-left">
        <thead>
          <tr className="border-b border-line-strong text-ink-4">
            <th className="eyebrow w-[56px] py-3 font-normal">№</th>
            <th className="eyebrow py-3 font-normal">Səbəb</th>
            <th className="eyebrow py-3 font-normal">Dövr</th>
            <th className="eyebrow py-3 font-normal">Günün hissəsi</th>
            <th className="eyebrow py-3 font-normal">Status</th>
            <th className="eyebrow py-3 text-right font-normal">kVt·saat</th>
            <th className="eyebrow w-[170px] py-3 text-right font-normal">AZN</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((e, idx) => {
            return (
              <tr
                key={e.ep_id}
                className="row-hover motion-rise cursor-pointer border-b border-line align-middle transition-colors hover:bg-sunken"
                style={{ animationDelay: `${idx * 60}ms` }}
                onClick={() => onOpen(e.ep_id)}
              >
                <td className="num py-5 text-ink-4">{rank.get(e.ep_id)}</td>
                <td className="py-5 pr-4 text-[17px]">
                  {causeTitle(e.cause_class)}
                  {e.plain?.pct != null && <span className="mt-1 block text-[13.5px] text-ink-3">gözləniləndən {e.plain.pct} % çox</span>}
                </td>
                <td className="py-5 pr-4 text-ink-2">{period(e.start_date, e.end_date)}</td>
                <td className="py-5 pr-4 text-ink-3">{e.part_of_day}</td>
                <td className="py-5 pr-4">
                  <StatusText status={statusOf(e)} />
                </td>
                <td className="num py-5 text-right text-ink-2">{num(e.excess_kwh)}</td>
                <td className="py-5 pl-6">
                  <p className="num text-right text-[17px] text-mercan">{num(e.excess_kwh * tariff)}</p>
                  <div className="mt-2">
                    <Meter value={e.excess_kwh / max} />
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
    </>
  );
}

function ReportTable({ rows, onOpen }: { rows: Episode[]; onOpen: (id: number) => void }) {
  // The same rows, order and numbers as the exported Excel: largest first, numbered after filtering.
  const ordered = [...rows].sort((a, b) => b.excess_kwh - a.excess_kwh).slice(0, 25);
  return (
    <>
    <div className="overflow-x-auto overscroll-x-contain">
      <table className="w-full min-w-[980px] text-left text-[15px]">
        <thead>
          <tr className="border-b border-line-strong text-ink-4">
            <th className="eyebrow sticky-col py-3 pr-3 font-normal">№</th>
            <th className="eyebrow py-3 font-normal">Başlanğıc tarixi</th>
            <th className="eyebrow py-3 font-normal">Son tarix</th>
            <th className="eyebrow py-3 font-normal">Günün hissəsi</th>
            <th className="eyebrow py-3 text-right font-normal">Artıq istehlak kVt·saat</th>
            <th className="eyebrow py-3 pl-6 font-normal">Ehtimal olunan səbəb</th>
            <th className="eyebrow py-3 font-normal">Sübut (qısa)</th>
          </tr>
        </thead>
        <tbody>
          {ordered.map((e, i) => (
            <tr key={e.ep_id} className="cursor-pointer border-b border-line align-top hover:bg-sunken" onClick={() => onOpen(e.ep_id)}>
              <td className="num sticky-col py-4 pr-3 text-ink-4">{i + 1}</td>
              <td className="num whitespace-nowrap py-4 pr-4">{e.start_date}</td>
              <td className="num whitespace-nowrap py-4 pr-4">{e.end_date}</td>
              <td className="whitespace-nowrap py-4 pr-4 text-ink-2">{e.part_of_day}</td>
              <td className="num py-4 text-right text-mercan">{num(e.excess_kwh, 1)}</td>
              <td className="py-4 pl-6 pr-4">{causeTitle(e.cause_class)}</td>
              <td className="max-w-[380px] py-4 text-[14px] text-ink-3">{e.evidence}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
      <p className="mt-4 text-[13px] text-ink-4">
        {ordered.length} sətir · {period(ordered[0]?.start_date ?? "", ordered.at(-1)?.end_date ?? "")} · Excel faylında tam səbəb mətni və sübut yazılır
      </p>
    </>
  );
}

function LoadingState() {
  return (
    <div className="space-y-6">
      <Skeleton className="h-4 w-64" />
      <Skeleton className="h-20 w-[70%]" />
      <Skeleton className="h-6 w-[55%]" />
      <Skeleton className="mt-10 h-[340px] w-full" />
    </div>
  );
}


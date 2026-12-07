"use client";

import { useEffect, useMemo, useState } from "react";
import { download, get } from "@/lib/api";
import { causeTitle, statusOf, type StatusKey } from "@/lib/causes";
import { azn, kwh, num, pct, period } from "@/lib/format";
import { isChronic, toDays } from "@/lib/series";
import { useApp } from "@/lib/store";
import type { EarlyWarning } from "@/lib/types";
import { Legend, YearChart, CHART } from "@/components/charts";
import { FindingDrawer, FindingRow } from "@/components/Finding";
import { Button, Card, Empty, Notice, Segmented, Skeleton } from "@/components/ui";

type Filter = "all" | StatusKey;

export default function FindingsPage() {
  const { summary, episodes, loading, error, analysisId, setUploadOpen, me } = useApp();
  const [open, setOpen] = useState<number | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const [view, setView] = useState<"cards" | "table">("cards");
  const [show, setShow] = useState<"work" | "off" | "all">("work");
  const [withRejected, setWithRejected] = useState(false);
  const [ew, setEw] = useState<EarlyWarning | null>(null);

  useEffect(() => {
    if (!analysisId) return;
    let alive = true;
    get<EarlyWarning>(`/api/analyses/${analysisId}/early-warning`)
      .then((r) => alive && setEw(r))
      .catch(() => alive && setEw(null));
    return () => {
      alive = false;
    };
  }, [analysisId, episodes.length]);

  const days = useMemo(() => (summary ? toDays(summary.series) : []), [summary]);
  const sorted = useMemo(() => [...episodes].sort((a, b) => b.excess_kwh - a.excess_kwh), [episodes]);
  const rank = useMemo(() => new Map(sorted.map((e, i) => [e.ep_id, i + 1])), [sorted]);
  const ewMap = useMemo(() => new Map((ew?.items ?? []).map((i) => [i.ep_id, i])), [ew]);
  const visible = sorted.filter((e) => filter === "all" || statusOf(e) === filter);

  if (loading && !summary) return <LoadingState />;
  if (error && !summary) return <Notice tone="error">Server ilə əlaqə alınmadı: {error}</Notice>;
  if (!summary)
    return (
      <Empty
        title="Hələ təhlil yoxdur"
        body="Binanın saatlıq sayğac faylını yükləyin. Energy360 gözlənilən sərfiyyatı qurur, artıq sərfiyyatı tapır, səbəbini və dəyərini göstərir."
        action={
          me && (me.role === "engineer" || me.role === "analyst") ? (
            <Button variant="primary" onClick={() => setUploadOpen(true)}>
              Fayl yüklə
            </Button>
          ) : undefined
        }
      />
    );

  const tariff = summary.building.tariff;
  const share = summary.excess_kwh / summary.total_kwh;
  const top3 = sorted.slice(0, 3).reduce((s, e) => s + e.excess_kwh, 0);
  const year = summary.series[0]?.timestamp.slice(0, 4);
  const chronic = sorted.find(isChronic);
  const counts = {
    all: sorted.length,
    pending: sorted.filter((e) => statusOf(e) === "pending").length,
    approved: sorted.filter((e) => statusOf(e) === "approved").length,
    needs_check: sorted.filter((e) => statusOf(e) === "needs_check").length,
    rejected: sorted.filter((e) => statusOf(e) === "rejected").length,
  };
  const opened = sorted.find((e) => e.ep_id === open) ?? null;
  const eqTotal = summary.equipment.reduce((s, x) => s + x.kwh, 0);

  return (
    <div className="space-y-6">
      {summary.issues.length > 0 && (
        <Notice tone="warn">
          <b>Fayl düzəlişlərlə oxundu.</b> {summary.issues.join(" · ")}
        </Notice>
      )}

      <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
        <Card className="p-7">
          <p className="text-[13px] font-medium text-ink-3">
            {summary.building.name} · {year} · {num(summary.series.length)} saat
          </p>
          <h1 className="mt-2 max-w-[760px] text-[24px] font-semibold leading-[1.3] tracking-[-0.01em] text-ink">
            Bu bina {year}-ci ildə <span className="num text-waste">{kwh(summary.excess_kwh)}</span> artıq enerji sərf edib, təxminən{" "}
            <span className="num">{azn(summary.excess_kwh * tariff)}</span>.
          </h1>
          <p className="mt-3 max-w-[720px] text-[15px] text-ink-2">
            Bu, illik sərfiyyatın <span className="num font-medium text-ink">{pct(share)}</span>-idir. {sorted.length} tapıntıdan ən böyük üçü itkinin{" "}
            <span className="num font-medium text-ink">{pct(top3 / summary.excess_kwh, 0)}</span>-ni izah edir:{" "}
            {sorted.slice(0, 3).map((e, i, arr) => (
              <span key={e.ep_id} className="whitespace-nowrap">
                <button className="inline font-medium text-ink underline decoration-line-strong underline-offset-4 hover:decoration-ink" onClick={() => setOpen(e.ep_id)}>
                  {causeTitle(e.cause_class).toLowerCase()}
                </button>
                {i < arr.length - 2 ? ", " : i === arr.length - 2 ? " və " : "."}
              </span>
            ))}
          </p>
          <div className="mt-6 flex flex-wrap gap-x-10 gap-y-4 border-t border-line pt-5">
            <Stat label="İllik sərfiyyat" value={kwh(summary.total_kwh)} />
            <Stat label="Artıq sərfiyyat" value={kwh(summary.excess_kwh)} tone="waste" />
            <Stat label="Tarif" value={`${num(tariff, 3)} AZN/kVt·s`} />
            <Stat label="Baxılmayıb" value={`${counts.pending} / ${counts.all}`} />
          </div>
        </Card>

        <Card className="p-6">
          <h2 className="text-[15px] font-semibold">Enerji haraya gedir</h2>
          <p className="mt-0.5 text-[13px] text-ink-3">Avadanlıq üzrə illik pay</p>
          {summary.equipment.length ? (
            <ul className="mt-4 space-y-3">
              {[...summary.equipment]
                .sort((a, b) => b.kwh - a.kwh)
                .map((x) => (
                  <li key={x.name}>
                    <div className="flex items-baseline justify-between gap-3 text-[13.5px]">
                      <span className="truncate text-ink-2" title={x.name}>
                        {x.name}
                      </span>
                      <span className="num shrink-0 text-ink-3">{pct(x.kwh / eqTotal, 0)}</span>
                    </div>
                    <div className="mt-1 h-1.5 rounded-full bg-sunken">
                      <div className="h-1.5 rounded-full bg-ink-4" style={{ width: `${(x.kwh / eqTotal) * 100}%` }} />
                    </div>
                  </li>
                ))}
            </ul>
          ) : (
            <p className="mt-4 text-[13.5px] text-ink-3">Avadanlıq faylı yüklənməyib.</p>
          )}
        </Card>
      </div>

      <Card className="p-6">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-[17px] font-semibold">Gündəlik sərfiyyat</h2>
            <p className="text-[13px] text-ink-3">Gündəlik cəm, kVt·saat. Nömrəyə klikləyin: tapıntı açılır</p>
          </div>
          <Segmented
            value={show}
            onChange={setShow}
            options={[
              { value: "work", label: "İş günləri" },
              { value: "off", label: "Qeyri-iş günləri" },
              { value: "all", label: "Hamısı" },
            ]}
          />
        </div>
        <div className="mb-1">
          <Legend
            items={[
              { label: "Faktiki", color: CHART.actual },
              { label: "Gözlənilən (kölgə bina)", color: CHART.expected, dash: true },
              { label: "Artıq sərfiyyat", color: CHART.wasteFill, fill: true },
            ]}
          />
        </div>
        <YearChart days={days} episodes={sorted} rank={rank} onPick={setOpen} selected={open} show={show} />
        {chronic && show !== "work" && (
          <p className="mt-2 text-[13px] text-ink-3">
            Tapıntı {rank.get(chronic.ep_id)} ({causeTitle(chronic.cause_class).toLowerCase()}) bütün il boyu qeyri-iş günlərinə aiddir: boz xətdən yuxarı olan
            hər qeyri-iş günü.
          </p>
        )}
      </Card>

      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-4">
          <div className="flex items-center gap-4">
            <h2 className="text-[17px] font-semibold">Tapıntılar</h2>
            <Segmented
              value={view}
              onChange={setView}
              options={[
                { value: "cards", label: "Siyahı" },
                { value: "table", label: "Hesabat cədvəli" },
              ]}
            />
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {view === "cards" ? (
              <select className="select" value={filter} onChange={(e) => setFilter(e.target.value as Filter)} aria-label="Status">
                <option value="all">Hamısı ({counts.all})</option>
                <option value="pending">Baxılmayıb ({counts.pending})</option>
                <option value="approved">Təsdiqlənib ({counts.approved})</option>
                <option value="needs_check">Yoxlama lazımdır ({counts.needs_check})</option>
                <option value="rejected">Rədd edilib ({counts.rejected})</option>
              </select>
            ) : (
              <label className="mr-1 flex items-center gap-2 text-[13.5px] text-ink-2">
                <input type="checkbox" checked={withRejected} onChange={(e) => setWithRejected(e.target.checked)} /> Rədd edilənlər də
              </label>
            )}
            <Button size="sm" onClick={() => download(`/api/analyses/${analysisId}/export?format=xlsx&include_rejected=${withRejected}`, "Energy360.xlsx")}>
              Excel
            </Button>
            <Button size="sm" onClick={() => download(`/api/analyses/${analysisId}/export?format=csv&include_rejected=${withRejected}`, "Energy360.csv")}>
              CSV
            </Button>
          </div>
        </div>
        {view === "cards" ? (
          <div>
            {visible.length === 0 && <p className="px-5 py-8 text-center text-ink-3">Bu statusda tapıntı yoxdur.</p>}
            {visible.map((e) => (
              <FindingRow
                key={e.ep_id}
                e={e}
                rank={rank.get(e.ep_id)!}
                tariff={tariff}
                series={summary.series}
                ew={ewMap.get(e.ep_id)}
                active={open === e.ep_id}
                onOpen={() => setOpen(e.ep_id)}
              />
            ))}
          </div>
        ) : (
          <ReportTable rows={sorted.filter((e) => withRejected || statusOf(e) !== "rejected")} onOpen={setOpen} />
        )}
      </Card>

      <FindingDrawer e={opened} rank={opened ? rank.get(opened.ep_id)! : 0} ew={opened ? ewMap.get(opened.ep_id) : undefined} onClose={() => setOpen(null)} />
    </div>
  );
}

function Stat({ label, value, tone }: { label: string; value: string; tone?: "waste" }) {
  return (
    <div>
      <p className="text-[12.5px] text-ink-3">{label}</p>
      <p className={`num mt-0.5 text-[16px] font-semibold ${tone === "waste" ? "text-waste" : "text-ink"}`}>{value}</p>
    </div>
  );
}

function ReportTable({ rows, onOpen }: { rows: ReturnType<typeof useApp>["episodes"]; onOpen: (id: number) => void }) {
  // The official deliverable: ≤ 25 rows, columns as the organisers defined them, chronological.
  const ordered = [...rows].sort((a, b) => a.start_date.localeCompare(b.start_date)).slice(0, 25);
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[900px] text-left text-[13.5px]">
        <thead className="bg-sunken text-[12.5px] text-ink-3">
          <tr>
            <th className="px-5 py-2.5 font-medium">№</th>
            <th className="px-3 py-2.5 font-medium">Başlanğıc tarixi</th>
            <th className="px-3 py-2.5 font-medium">Son tarix</th>
            <th className="px-3 py-2.5 font-medium">Günün hissəsi</th>
            <th className="px-3 py-2.5 text-right font-medium">Artıq istehlak kVt·saat</th>
            <th className="px-3 py-2.5 font-medium">Ehtimal olunan səbəb</th>
            <th className="px-5 py-2.5 font-medium">Sübut (qısa)</th>
          </tr>
        </thead>
        <tbody>
          {ordered.map((e, i) => (
            <tr key={e.ep_id} className="cursor-pointer border-t border-line align-top hover:bg-sunken" onClick={() => onOpen(e.ep_id)}>
              <td className="num px-5 py-3 text-ink-3">{i + 1}</td>
              <td className="num whitespace-nowrap px-3 py-3">{e.start_date}</td>
              <td className="num whitespace-nowrap px-3 py-3">{e.end_date}</td>
              <td className="whitespace-nowrap px-3 py-3">{e.part_of_day}</td>
              <td className="num px-3 py-3 text-right font-medium">{num(e.excess_kwh, 1)}</td>
              <td className="px-3 py-3">
                <span className="font-medium">{causeTitle(e.cause_class)}</span>
              </td>
              <td className="max-w-[360px] px-5 py-3 text-ink-2">{e.evidence}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="px-5 py-3 text-[12.5px] text-ink-3">
        {ordered.length} sətir · {period(ordered[0]?.start_date ?? "", ordered.at(-1)?.end_date ?? "")} · faylda tam səbəb mətni və sübut yazılır
      </p>
    </div>
  );
}

function LoadingState() {
  return (
    <div className="space-y-6">
      <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
        <Card className="space-y-4 p-7">
          <Skeleton className="h-4 w-48" />
          <Skeleton className="h-8 w-[80%]" />
          <Skeleton className="h-4 w-[60%]" />
        </Card>
        <Card className="space-y-3 p-6">
          <Skeleton className="h-4 w-32" />
          <Skeleton className="h-3 w-full" />
          <Skeleton className="h-3 w-full" />
        </Card>
      </div>
      <Card className="p-6">
        <Skeleton className="h-[300px] w-full" />
      </Card>
    </div>
  );
}

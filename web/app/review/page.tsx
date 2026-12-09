"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { ApiError, del, download, get, post, put } from "@/lib/api";
import { day, num, period } from "@/lib/format";
import { inPart } from "@/lib/series";
import { useApp } from "@/lib/store";
import type { Hour } from "@/lib/types";
import { DetailChart } from "@/components/charts";
import { Button, Empty, Notice, PageHeader, Skeleton, cx } from "@/components/ui";

/** GET /api/analyses/{id}/review (backend/review.py) */
interface Fields {
  start_date: string;
  end_date: string;
  part_of_day: string;
  excess_kwh: number;
  cause: string;
  evidence: string;
}
interface Row extends Fields {
  no: number;
  origin: "engine" | "added";
  ep_id?: number;
  rid?: string;
  source?: string;
  status: string | null;
  edited: boolean;
}
interface Cand extends Fields {
  cid: string;
  kind: "spike" | "shoulder";
  z: number;
  hours: number;
  days: number;
  first_hour: number | null;
  dismissed: boolean;
  added: boolean;
}
interface Review {
  rows: Row[];
  rejected: (Fields & { ep_id: number })[];
  candidates: Cand[];
  checks: { level: "error" | "warn"; no?: number; text: string }[];
  total_kwh: number;
  max_rows: number;
  original: Record<string, Fields>;
}

const PARTS = ["gecə", "səhər tezdən", "iş saatları", "axşam", "bütün gün", "qeyri-iş günü"];
const PART_HINT: Record<string, string> = {
  gecə: "23:00–04:59",
  "səhər tezdən": "05:00–07:59",
  "iş saatları": "08:00–17:59",
  axşam: "18:00–22:59",
  "bütün gün": "24 saat",
  "qeyri-iş günü": "qeyri-iş günləri",
};

const shift = (d: string, k: number) => {
  const t = new Date(d + "T00:00:00Z");
  t.setUTCDate(t.getUTCDate() + k);
  return t.toISOString().slice(0, 10);
};
const days = (a: string, b: string) => Math.round((Date.parse(b) - Date.parse(a)) / 86400000) + 1;

/** The hours a chart shows: the period with a few days either side. */
function windowOf(series: Hour[], start: string, end: string) {
  const pad = Math.min(7, Math.max(2, Math.round(days(start, end) / 4)));
  const a = shift(start, -pad);
  const b = shift(end, pad);
  return series.filter((h) => {
    const d = h.timestamp.slice(0, 10);
    return d >= a && d <= b;
  });
}

/** Excess (actual − expected) of the period's own part-of-day hours: what the row's kWh should be. */
function excessOf(series: Hour[], start: string, end: string, part: string) {
  let s = 0;
  for (const h of series) {
    const d = h.timestamp.slice(0, 10);
    if (d < start || d > end || !inPart(part, h)) continue;
    s += h.actual - h.baseline;
  }
  return Math.max(0, s);
}

/** Where most of a long row's excess sits: the block of days around the peak that stays above 30 % of the peak day.
 *  Offered when it is clearly shorter: the jury does not count a row more than 2× as long as the real problem.
 *  Only the dates change: on 300 held-out years (ml/tighten_bench.py) tightening with the engine's kWh found 79.8 %
 *  of problems vs 77.8 %, with kWh ±30 % on 64.2 % vs 63.3 %; recomputing the kWh from the data made it worse. */
function tighten(series: Hour[], r: Fields) {
  if (days(r.start_date, r.end_date) < 6) return null;
  const by = new Map<string, number>();
  for (const h of series) {
    const d = h.timestamp.slice(0, 10);
    if (d < r.start_date || d > r.end_date || !inPart(r.part_of_day, h)) continue;
    by.set(d, (by.get(d) ?? 0) + (h.actual - h.baseline));
  }
  const list = [...by.entries()].sort((a, b) => (a[0] < b[0] ? -1 : 1));
  if (list.length < 4) return null;
  // 3-day running median against single noisy days
  const v = list.map((_, i) => {
    const w = list.slice(Math.max(0, i - 1), i + 2).map((x) => x[1]).sort((a, b) => a - b);
    return w[Math.floor(w.length / 2)];
  });
  const peak = v.indexOf(Math.max(...v));
  if (v[peak] <= 0) return null;
  const thr = 0.3 * v[peak];
  let lo = peak;
  let hi = peak;
  while (lo > 0 && (v[lo - 1] >= thr || (lo > 1 && v[lo - 2] >= thr))) lo--;
  while (hi < v.length - 1 && (v[hi + 1] >= thr || (hi < v.length - 2 && v[hi + 2] >= thr))) hi++;
  const start = list[lo][0];
  const end = list[hi][0];
  if (days(start, end) > 0.7 * days(r.start_date, r.end_date)) return null;
  return { start_date: start, end_date: end };
}

const err = (e: unknown) => (e instanceof ApiError || e instanceof Error ? e.message : String(e));

export default function ReviewPage() {
  const { analysisId, summary, episodes, loading, me, reloadEpisodes } = useApp();
  const [rv, setRv] = useState<Review | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const canEdit = me?.role === "engineer" || me?.role === "analyst";
  const series = useMemo(() => summary?.series ?? [], [summary]);
  const base = `/api/analyses/${analysisId}`;

  const load = useCallback(async () => {
    if (!analysisId) return;
    try {
      setRv(await get<Review>(`/api/analyses/${analysisId}/review`));
      setError(null);
    } catch (e) {
      setError(err(e));
    }
  }, [analysisId]);
  useEffect(() => {
    load();
  }, [load]);

  const act = async (f: () => Promise<unknown>, alsoEpisodes = false) => {
    try {
      await f();
      if (alsoEpisodes) await reloadEpisodes();
      await load();
    } catch (e) {
      setError(err(e));
    }
  };

  if (loading) return <Skeleton className="h-[480px] w-full" />;
  if (!summary || !analysisId)
    return <Empty title="Yoxlama üçün təhlil lazımdır" body="Əvvəlcə sayğac faylını yükləyin və ya demo məlumatını açın." />;

  const errors = rv?.checks.filter((c) => c.level === "error") ?? [];
  const warns = rv?.checks.filter((c) => c.level === "warn") ?? [];
  const open = rv?.candidates.filter((c) => !c.dismissed && !c.added) ?? [];
  const decided = (epId?: number) => episodes.find((e) => e.ep_id === epId);

  const decide = (epId: number, status: "approved" | "rejected" | "needs_check") =>
    act(
      () =>
        post(`${base}/episodes/${epId}/decision`, {
          status,
          reason: status === "approved" ? "Səbəb yerində təsdiqləndi" : status === "rejected" ? "Qəbul edilən istismar rejimi" : "Yerində yoxlama lazımdır",
          note: "Yoxlama səhifəsi",
          version: decided(epId)?.decision?.version ?? 0,
        }),
      true,
    );

  return (
    <div>
      <PageHeader
        title="Yoxlama."
        sub="Təhvildən əvvəl cədvəli yoxlayın: hər sətrin qrafikinə baxın, lazım olsa dövrü, günün hissəsini və kVt·saatı düzəldin, namizədləri əlavə edin. Yekun Excel bu səhifədəki cədvəldir."
      />

      {error && (
        <div className="mb-6">
          <Notice tone="error">{error}</Notice>
        </div>
      )}
      {!canEdit && (
        <div className="mb-6">
          <Notice tone="info">Bu rolda cədvələ yalnız baxmaq olar. Dəyişmək üçün rolu «Baş mühəndis» və ya «Analitik» edin.</Notice>
        </div>
      )}

      {!rv ? (
        <Skeleton className="h-[320px] w-full" />
      ) : (
        <>
          {/* the final table at a glance, its checks and the export */}
          <section className="border-y border-line py-6" aria-labelledby="final-title">
            <div className="flex flex-wrap items-end justify-between gap-6">
              <div>
                <h2 id="final-title" className="eyebrow text-ink-3">
                  Yekun cədvəl
                </h2>
                <p className="mt-3 text-[28px] font-light leading-tight text-ink">
                  <span className="num">{rv.rows.length}</span> sətir <span className="text-ink-4">/ ən çox {rv.max_rows}</span>
                  <span className="mx-3 text-ink-4">·</span>
                  <span className="num">{num(rv.total_kwh)}</span> kVt·saat
                </p>
              </div>
              <div className="flex flex-wrap gap-3">
                <Button
                  variant="primary"
                  disabled={errors.length > 0 || rv.rows.length === 0}
                  onClick={() => act(() => download(`${base}/export?format=xlsx&final=true`, "Energy360-yekun.xlsx"))}
                >
                  Yekun Excel
                </Button>
                <Button disabled={errors.length > 0 || rv.rows.length === 0} onClick={() => act(() => download(`${base}/export?format=csv&final=true`, "Energy360-yekun.csv"))}>
                  CSV
                </Button>
                {canEdit && (
                  <Button variant="ghost" onClick={() => act(() => del(`${base}/review`))}>
                    Sıfırla
                  </Button>
                )}
              </div>
            </div>
            <ul className="mt-5 space-y-2 text-[15px]">
              {errors.map((c, i) => (
                <li key={`e${i}`} className="flex gap-3 text-ink">
                  <span className="mt-[7px] h-[7px] w-[7px] shrink-0 rounded-full bg-mercan" aria-hidden />
                  {c.text}
                </li>
              ))}
              {warns.map((c, i) => (
                <li key={`w${i}`} className="flex gap-3 text-ink-2">
                  <span className="mt-[7px] h-[7px] w-[7px] shrink-0 rounded-full border border-ink-3" aria-hidden />
                  {c.text}
                </li>
              ))}
              {!errors.length && !warns.length && (
                <li className="flex gap-3 text-ink-3">
                  <span className="mt-[7px] h-[7px] w-[7px] shrink-0 rounded-full bg-ok" aria-hidden />
                  Jüri qaydaları ödənir: ən çox {rv.max_rows} sətir, hər sətirdə sübut, günün hissəsi icazəli variantlardandır.
                </li>
              )}
            </ul>
          </section>

          {/* the rows */}
          <section className="mt-12" aria-labelledby="rows-title">
            <div className="flex flex-wrap items-end justify-between gap-4">
              <h2 id="rows-title" className="text-[26px] font-light">
                Cədvəlin sətirləri
              </h2>
              {canEdit && (
                <Button size="sm" onClick={() => setAdding((v) => !v)}>
                  {adding ? "Bağla" : "Sətir əlavə et"}
                </Button>
              )}
            </div>
            <p className="mt-2 max-w-[820px] text-[15px] text-ink-3">
              Jüri sətri belə sayır: dövr faktiki israfla kəsişir və ondan 2 dəfədən uzun deyil, günün hissəsi düzdür; kVt·saat ±30 % daxilindədirsə əlavə bal.
            </p>
            {adding && canEdit && (
              <div className="mt-5 border border-line bg-surface p-5 sm:p-6">
                <RowForm
                  series={series}
                  initial={{
                    start_date: series[0]?.timestamp.slice(0, 10) ?? "",
                    end_date: series[0]?.timestamp.slice(0, 10) ?? "",
                    part_of_day: "iş saatları",
                    excess_kwh: 0,
                    cause: "",
                    evidence: "",
                  }}
                  submit="Əlavə et"
                  onCancel={() => setAdding(false)}
                  onSave={(f) =>
                    act(async () => {
                      await post(`${base}/review/extra`, { ...f, source: "manual" });
                      setAdding(false);
                    })
                  }
                />
              </div>
            )}
            <ol className="mt-6 space-y-5">
              {rv.rows.map((r) => (
                <RowCard
                  key={r.origin + (r.ep_id ?? r.rid)}
                  r={r}
                  series={series}
                  canEdit={canEdit}
                  original={r.ep_id ? rv.original[String(r.ep_id)] : undefined}
                  onSave={(f) => act(() => (r.origin === "engine" ? put(`${base}/review/rows/${r.ep_id}`, f) : put(`${base}/review/extra/${r.rid}`, f)))}
                  onResetEdit={() => act(() => del(`${base}/review/rows/${r.ep_id}`))}
                  onRemove={() => act(() => del(`${base}/review/extra/${r.rid}`))}
                  onDecide={(s) => r.ep_id && decide(r.ep_id, s)}
                />
              ))}
            </ol>
          </section>

          {/* candidates */}
          <section className="mt-16" aria-labelledby="cand-title">
            <h2 id="cand-title" className="text-[26px] font-light">
              Namizədlər
            </h2>
            <p className="mt-2 max-w-[820px] text-[15px] text-ink-3">
              Mühərrikin cədvələ salmadığı qısa hadisələr: 1–3 saatlıq piklər, iş günlərində səhər tez başlama və axşam uzanma. Avtomatik əlavə olunmur:
              sınaqda çoxu yalançı çıxıb. Qrafikə baxın: artım aydındırsa və ətraf normaldırsa, cədvələ əlavə edin.
            </p>
            {rv.candidates.length === 0 ? (
              <p className="mt-5 text-[15px] text-ink-3">Bu faylda namizəd yoxdur.</p>
            ) : (
              <ol className="mt-6 grid gap-5 lg:grid-cols-2">
                {rv.candidates.map((c) => (
                  <CandCard
                    key={c.cid}
                    c={c}
                    series={series}
                    canEdit={canEdit}
                    onAdd={() =>
                      act(() =>
                        post(`${base}/review/extra`, {
                          start_date: c.start_date,
                          end_date: c.end_date,
                          part_of_day: c.part_of_day,
                          excess_kwh: c.excess_kwh,
                          cause: c.cause,
                          evidence: c.evidence,
                          source: c.cid,
                        }),
                      )
                    }
                    onDismiss={() => act(() => (c.dismissed ? del(`${base}/review/candidates/${c.cid}/dismiss`) : post(`${base}/review/candidates/${c.cid}/dismiss`)))}
                  />
                ))}
              </ol>
            )}
            {open.length > 0 && <p className="mt-4 text-[14px] text-ink-4">{open.length} namizədə hələ baxılmayıb.</p>}
          </section>

          {/* rejected rows */}
          {rv.rejected.length > 0 && (
            <section className="mt-16" aria-labelledby="rej-title">
              <h2 id="rej-title" className="text-[26px] font-light">
                Rədd edilənlər
              </h2>
              <p className="mt-2 text-[15px] text-ink-3">Yekun cədvələ düşmür. Səhv rədd edilibsə, qaytarın.</p>
              <ul className="mt-5 divide-y divide-line border-y border-line">
                {rv.rejected.map((r) => (
                  <li key={r.ep_id} className="flex flex-wrap items-center justify-between gap-4 py-4">
                    <span className="text-[15px] text-ink-2">
                      {period(r.start_date, r.end_date)} · {r.part_of_day} · <span className="num">{num(r.excess_kwh)}</span> kVt·saat
                    </span>
                    {canEdit && (
                      <Button size="sm" variant="ghost" onClick={() => decide(r.ep_id, "needs_check")}>
                        Qaytar
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </div>
  );
}

function StatusLine({ r }: { r: Row }) {
  const parts: string[] = [];
  if (r.origin === "added") parts.push(r.source && r.source !== "manual" ? "namizəddən əlavə edilib" : "əl ilə əlavə edilib");
  else parts.push(r.status === "approved" ? "təsdiqlənib" : r.status === "needs_check" ? "yoxlama lazımdır" : "baxılmayıb");
  if (r.edited) parts.push("düzəldilib");
  return <span className={cx("text-[14px]", r.status === "approved" ? "text-ok" : "text-ink-3")}>{parts.join(" · ")}</span>;
}

function RowCard({
  r,
  series,
  canEdit,
  original,
  onSave,
  onResetEdit,
  onRemove,
  onDecide,
}: {
  r: Row;
  series: Hour[];
  canEdit: boolean;
  original?: Fields;
  onSave: (f: Fields) => void;
  onResetEdit: () => void;
  onRemove: () => void;
  onDecide: (s: "approved" | "rejected") => void;
}) {
  const [editing, setEditing] = useState<Fields | null>(null);
  const hours = useMemo(() => windowOf(series, r.start_date, r.end_date), [series, r.start_date, r.end_date]);
  const tight = useMemo(() => tighten(series, r), [series, r]);
  return (
    <li className="border border-line bg-surface">
      <div className="p-5 sm:p-6">
        <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-2">
          <p className="text-[15px] text-ink-2">
            <span className="num mr-3 text-mercan">{r.no}.</span>
            {period(r.start_date, r.end_date)} · {r.part_of_day}
          </p>
          <StatusLine r={r} />
        </div>
        <p className="mt-2 text-[26px] font-light leading-tight text-ink">
          <span className="num">{num(r.excess_kwh)}</span> <span className="text-[16px] text-ink-3">kVt·saat</span>
        </p>
        <p className="mt-3 max-w-[920px] text-[15px] leading-relaxed text-ink-2">{r.cause}</p>
        <p className="mt-1 max-w-[920px] text-[14px] leading-relaxed text-ink-3">{r.evidence}</p>
        <div className="mt-4">
          <DetailChart hours={hours} episode={r} part={r.part_of_day} height={170} />
        </div>
        {canEdit && !editing && tight && (
          <p className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 text-[15px] text-ink-2">
            <span>Artım əsasən {period(tight.start_date, tight.end_date)} arasındadır. Jüri faktiki israfdan 2 dəfədən uzun dövrü saymır.</span>
            <button
              type="button"
              className="hit text-ink underline decoration-line-strong underline-offset-4 hover:decoration-mercan"
              onClick={() => setEditing({ ...pick(r), ...tight })}
            >
              Dövrü daralt
            </button>
          </p>
        )}
        {editing ? (
          <div className="mt-5 border-t border-line pt-5">
            <RowForm
              series={series}
              initial={editing}
              engineKwh={r.origin === "engine" ? (original?.excess_kwh ?? r.excess_kwh) : undefined}
              submit="Yadda saxla"
              onCancel={() => setEditing(null)}
              onSave={(f) => (onSave(f), setEditing(null))}
            />
          </div>
        ) : (
          canEdit && (
            <div className="mt-5 flex flex-wrap gap-3">
              {r.origin === "engine" && (
                <>
                  <Button size="sm" variant={r.status === "approved" ? "primary" : "secondary"} onClick={() => onDecide("approved")}>
                    Təsdiqlə
                  </Button>
                  <Button size="sm" variant="danger" onClick={() => onDecide("rejected")}>
                    Rədd et
                  </Button>
                </>
              )}
              <Button size="sm" variant="ghost" onClick={() => setEditing(pick(r))}>
                Düzəlt
              </Button>
              {r.origin === "engine" && r.edited && original && (
                <Button size="sm" variant="ghost" onClick={onResetEdit}>
                  Mühərrikin dəyərinə qaytar
                </Button>
              )}
              {r.origin === "added" && (
                <Button size="sm" variant="ghost" onClick={onRemove}>
                  Cədvəldən çıxar
                </Button>
              )}
            </div>
          )
        )}
      </div>
    </li>
  );
}

const pick = (r: Fields): Fields => ({
  start_date: r.start_date,
  end_date: r.end_date,
  part_of_day: r.part_of_day,
  excess_kwh: r.excess_kwh,
  cause: r.cause,
  evidence: r.evidence,
});

function RowForm({
  series,
  initial,
  engineKwh,
  submit,
  onSave,
  onCancel,
}: {
  series: Hour[];
  initial: Fields;
  /** an engine row: its own kWh is the better estimate, so the data sum is shown only as a reference */
  engineKwh?: number;
  submit: string;
  onSave: (f: Fields) => void;
  onCancel: () => void;
}) {
  const [f, setF] = useState<Fields>(initial);
  const first = series[0]?.timestamp.slice(0, 10);
  const last = series[series.length - 1]?.timestamp.slice(0, 10);
  const calc = excessOf(series, f.start_date, f.end_date, f.part_of_day);
  const valid = f.start_date && f.end_date && f.end_date >= f.start_date && f.excess_kwh > 0 && f.cause.trim().length >= 3 && f.evidence.trim().length >= 3;
  const set = (k: keyof Fields, v: string | number) => setF((x) => ({ ...x, [k]: v }));
  const id = (k: string) => `f-${k}-${initial.start_date}-${initial.part_of_day}`;
  return (
    <form
      className="grid gap-5 md:grid-cols-2"
      onSubmit={(e) => {
        e.preventDefault();
        if (valid) onSave({ ...f, excess_kwh: Number(f.excess_kwh) });
      }}
    >
      <div className="grid grid-cols-2 gap-4">
        <label className="block" htmlFor={id("s")}>
          <span className="eyebrow mb-2 block text-ink-3">Başlanğıc</span>
          <input id={id("s")} type="date" className="field w-full" min={first} max={last} value={f.start_date} onChange={(e) => set("start_date", e.target.value)} required />
        </label>
        <label className="block" htmlFor={id("e")}>
          <span className="eyebrow mb-2 block text-ink-3">Son</span>
          <input id={id("e")} type="date" className="field w-full" min={first} max={last} value={f.end_date} onChange={(e) => set("end_date", e.target.value)} required />
        </label>
      </div>
      <label className="block" htmlFor={id("p")}>
        <span className="eyebrow mb-2 block text-ink-3">Günün hissəsi</span>
        <select id={id("p")} className="select w-full" value={f.part_of_day} onChange={(e) => set("part_of_day", e.target.value)}>
          {PARTS.map((p) => (
            <option key={p} value={p}>
              {p} ({PART_HINT[p]})
            </option>
          ))}
        </select>
      </label>
      <div className="md:col-span-2">
        <label className="block max-w-[360px]" htmlFor={id("k")}>
          <span className="eyebrow mb-2 block text-ink-3">Artıq istehlak, kVt·saat</span>
          <input
            id={id("k")}
            type="number"
            step="0.1"
            min="0"
            className="field w-full"
            value={f.excess_kwh}
            onChange={(e) => set("excess_kwh", e.target.value === "" ? 0 : Number(e.target.value))}
            required
          />
        </label>
        {engineKwh !== undefined ? (
          <p className="mt-2 max-w-[520px] text-[14px] text-ink-3">
            Mühərrikin rəqəmi: <span className="num text-ink-2">{num(engineKwh)}</span> kVt·saat. Sınaqda bu rəqəm datadan sadə cəmdən
            (<span className="num">{num(calc)}</span>) daha dəqiq çıxıb: tarixi daraltsanız belə, onu saxlayın.
          </p>
        ) : (
          <p className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[14px] text-ink-3">
            <span>
              Datadan: <span className="num text-ink-2">{num(calc)}</span> kVt·saat ({period(f.start_date || first || "", f.end_date || last || "")}, {f.part_of_day})
            </span>
            <button type="button" className="hit text-ink underline decoration-line-strong underline-offset-4" onClick={() => set("excess_kwh", Math.round(calc))}>
              Götür
            </button>
          </p>
        )}
      </div>
      <label className="block" htmlFor={id("c")}>
        <span className="eyebrow mb-2 block text-ink-3">Ehtimal olunan səbəb</span>
        <textarea id={id("c")} className="field w-full" rows={3} value={f.cause} onChange={(e) => set("cause", e.target.value)} required minLength={3} maxLength={600} />
      </label>
      <label className="block" htmlFor={id("v")}>
        <span className="eyebrow mb-2 block text-ink-3">Sübut (qısa)</span>
        <textarea id={id("v")} className="field w-full" rows={3} value={f.evidence} onChange={(e) => set("evidence", e.target.value)} required minLength={3} maxLength={600} />
      </label>
      <div className="flex flex-wrap gap-3 md:col-span-2">
        <Button type="submit" variant="primary" disabled={!valid}>
          {submit}
        </Button>
        <Button type="button" variant="ghost" onClick={onCancel}>
          İmtina
        </Button>
        {!valid && <span className="self-center text-[14px] text-ink-3">Tarixlər, müsbət kVt·saat, səbəb və sübut lazımdır.</span>}
      </div>
    </form>
  );
}

function CandCard({
  c,
  series,
  canEdit,
  onAdd,
  onDismiss,
}: {
  c: Cand;
  series: Hour[];
  canEdit: boolean;
  onAdd: () => void;
  onDismiss: () => void;
}) {
  const hours = useMemo(() => windowOf(series, c.start_date, c.end_date), [series, c.start_date, c.end_date]);
  const label =
    c.kind === "spike"
      ? `Qısa pik · ${c.hours} saat, ${String(c.first_hour ?? 0).padStart(2, "0")}:00-dan`
      : c.part_of_day === "səhər tezdən"
        ? `Səhər tez başlama · ${c.days} iş günü`
        : `Axşam uzanma · ${c.days} iş günü`;
  return (
    <li className={cx("border bg-surface p-5 sm:p-6", c.dismissed ? "border-line opacity-60" : "border-line-strong")}>
      <p className="text-[14px] text-ink-3">{label}</p>
      <p className="mt-2 text-[17px] text-ink">
        {c.start_date === c.end_date ? day(c.start_date, true) : period(c.start_date, c.end_date)} · {c.part_of_day} ·{" "}
        <span className="num">{num(c.excess_kwh)}</span> kVt·saat
      </p>
      <p className="mt-2 text-[14px] leading-relaxed text-ink-3">{c.evidence}</p>
      <div className="mt-4">
        <DetailChart hours={hours} episode={c} part={c.part_of_day} height={150} />
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-3">
        {c.added ? (
          <span className="text-[14px] text-ok">Cədvəldədir</span>
        ) : (
          canEdit &&
          !c.dismissed && (
            <Button size="sm" variant="primary" onClick={onAdd}>
              Cədvələ əlavə et
            </Button>
          )
        )}
        {canEdit && !c.added && (
          <Button size="sm" variant="ghost" onClick={onDismiss}>
            {c.dismissed ? "Rədd edilib · qaytar" : "Rədd et"}
          </Button>
        )}
      </div>
    </li>
  );
}

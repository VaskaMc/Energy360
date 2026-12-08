"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { causeTitle } from "@/lib/causes";
import { compact, kwh, num, pct, pctPoints } from "@/lib/format";
import { CountUp, Reveal } from "@/components/Motion";
import { Button, Card, Meter, Notice, Skeleton, cx } from "@/components/ui";
import { COUNTRY, PARTS, SCALE_URL, USE, shortName, type Scale, type ScaleBuilding } from "./data";

/** Second half of the portfolio page: the same engine on 322 real BDG2 buildings (static JSON from ml/portfolio.py). */
export function ScaleTest() {
  const [d, setD] = useState<Scale | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let alive = true;
    fetch(SCALE_URL)
      .then((r) => (r.ok ? (r.json() as Promise<Scale>) : Promise.reject(new Error(String(r.status)))))
      .then((x) => alive && setD(x))
      .catch(() => alive && setFailed(true));
    return () => {
      alive = false;
    };
  }, []);

  return (
    <section className="mt-24 border-t border-line pt-14" aria-labelledby="scale-title">
      <p className="text-[15px] text-ink-3">Miqyas sınağı: bir bina deyil, bütöv portfel</p>
      <h2 id="scale-title" className="display mt-3 text-[36px] md:text-[46px]">
        {d ? `${num(d.summary.buildings)} real bina, eyni mühərrik.` : "Real binalar, eyni mühərrik."}
      </h2>
      <p className="mt-4 max-w-[900px] text-[15px] leading-[1.55] text-ink-3">
        Açıq tədqiqat binaları (BDG2: ABŞ, Böyük Britaniya və İrlandiyada universitet və ofislər), sayğac məlumatına toxunulmayıb. Onların real itkisini heç kim
        işarələməyib: aşağıdakılar mühərrikin nəticəsidir, təsdiqlənmiş itki deyil.{" "}
        <a href="#yoxlama" className="whitespace-nowrap text-ink underline decoration-line-strong underline-offset-4 hover:decoration-mercan">
          Dəqiqlik: əkilmiş itki testi →
        </a>
      </p>

      {failed && (
        <div className="mt-8">
          <Notice tone="info">Miqyas sınağının nəticəsi tapılmadı (portfolio/bdg2.json). Onu `python -m ml.portfolio` yaradır.</Notice>
        </div>
      )}
      {!d && !failed && <Skeleton className="mt-10 h-[420px] w-full" />}
      {d && <ScaleBody d={d} />}
    </section>
  );
}

function ScaleBody({ d }: { d: Scale }) {
  const s = d.summary;
  const minutes = s.wall_s / 60;
  const stats: { node: React.ReactNode; label: [string, string] }[] = [
    { node: <CountUp value={s.buildings} />, label: ["bina", `${num(s.sites)} saytda`] },
    { node: compact(s.meter_hours), label: ["saat", "emal olunub"] },
    { node: <CountUp value={s.secs.median} digits={1} />, label: ["saniyə", "bir bina (median)"] },
    { node: <CountUp value={minutes} digits={minutes < 10 ? 1 : 0} />, label: ["dəqiqə", "hamısı birlikdə"] },
  ];
  return (
    <>
      <div className="mt-10 grid grid-cols-2 border-y border-line md:grid-cols-4">
        {stats.map((x, i) => (
          <div key={i} className={cx("flex items-center gap-3.5 py-7 pr-4", i > 0 && "md:border-l md:border-line md:pl-6")}>
            <span className="numeral whitespace-nowrap text-[40px] text-ink md:text-[50px]">{x.node}</span>
            <span className="text-[28px] font-extralight text-mercan" aria-hidden>
              /
            </span>
            <span className="eyebrow text-[10.5px] text-ink-3">
              {x.label[0]}
              <br />
              {x.label[1]}
            </span>
          </div>
        ))}
      </div>
      <p className="mt-3 text-[13px] text-ink-4">
        Hər bina üçün tam yol: kölgə bina modeli sıfırdan öyrədilir, artıq sərfiyyat axtarılır, günün hissəsi və səbəb təyin olunur. {num(s.procs)} bina eyni anda,
        bir noutbukda ({s.machine.split(",")[0]}). {s.failed ? `${num(s.failed)} bina oxunmadı.` : "Heç bir bina xəta vermədi."}
      </p>

      <Reveal className="mt-10">
        <Card className="p-7">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <h3 className="text-[26px] font-light">Binalar artıq sərfiyyata görə</h3>
              <p className="mt-1 text-[13.5px] text-ink-3">Mühərrikin tapdığı artıq, binanın illik sərfiyyatının faizi ilə. Hər saat bir dəfə sayılır.</p>
            </div>
            <div className="text-right">
              <p className="text-[12.5px] text-ink-3">Median bina</p>
              <p className="numeral text-[40px] text-mercan">{pctPoints(s.excess_pct.p50, 1)}</p>
              <p className="num text-[12.5px] text-ink-3">
                yarısı {pctPoints(s.excess_pct.p25, 1)} – {pctPoints(s.excess_pct.p75, 1)} arası
              </p>
            </div>
          </div>
          <div className="mt-6">
            <Histogram hist={s.hist} width={s.hist_width} median={s.excess_pct.p50} />
          </div>
          <p className="mt-2 text-[12px] text-ink-4">Üfüqi: artıq sərfiyyat, illik sərfiyyatın %-i. Şaquli: bina sayı.</p>
        </Card>
      </Reveal>

      <div className="mt-6 grid items-start gap-6 lg:grid-cols-2">
        <Reveal>
          <Card className="p-7">
            <h3 className="text-[26px] font-light">Ehtimal olunan səbəblər</h3>
            <p className="mt-1 text-[13.5px] text-ink-3">Tapılan artıq kVt·saatın payı. Sağda: neçə binada rast gəlinir.</p>
            <Shares
              rows={s.causes.map((c) => ({ key: c.code, label: causeTitle(c.code), kwh: c.kwh, n: c.n, buildings: c.buildings }))}
              total={s.excess_kwh}
              buildings={s.buildings}
              limit={8}
            />
          </Card>
        </Reveal>
        <Reveal delay={120}>
          <Card className="p-7">
            <h3 className="text-[26px] font-light">Günün hissəsi</h3>
            <p className="mt-1 text-[13.5px] text-ink-3">Artıq sərfiyyat günün hansı hissəsindədir. Hər binanın öz yerli saatı ilə.</p>
            <Shares
              rows={PARTS.map((p) => s.parts.find((x) => x.part === p)).filter((x) => x != null).map((x) => ({ key: x.part, label: x.part, kwh: x.kwh, n: x.n, buildings: x.buildings }))}
              total={s.excess_kwh}
              buildings={s.buildings}
              sort={false}
            />
          </Card>
        </Reveal>
      </div>

      <Validation d={d} />

      <BuildingTable rows={d.buildings} />

      <p className="mt-6 text-[12.5px] leading-[1.6] text-ink-4">
        Mənbə:{" "}
        <a href={d.source.url} className="underline decoration-line-strong underline-offset-4 hover:text-ink" target="_blank" rel="noreferrer">
          {d.source.name}
        </a>{" "}
        (Miller və b., Scientific Data, 2020), {d.source.license}. Seçim: ofis və təhsil binaları, ilin ən azı 97 %-i ölçülüb, sayt başına ən çox 25 bina. İş günləri: B.e.–Cümə,
        ölkənin bayramları çıxılmaqla. Hesablanıb {d.generated}.
      </p>
    </>
  );
}

/** One series (buildings per bin), so one colour and no legend; the title names it. */
function Histogram({ hist, width: binW, median, height = 240 }: { hist: Scale["summary"]["hist"]; width: number; median: number; height?: number }) {
  const ref = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(0);
  const [hover, setHover] = useState<number | null>(null);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.floor(e.contentRect.width)));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  const pad = { l: 40, r: 8, t: 22, b: 30 };
  const iw = Math.max(w - pad.l - pad.r, 10);
  const ih = height - pad.t - pad.b;
  const maxN = Math.max(...hist.map((h) => h.n), 1);
  const step = maxN <= 10 ? 2 : maxN <= 25 ? 5 : maxN <= 60 ? 10 : 20;
  const top = Math.ceil(maxN / step) * step;
  const ticks = Array.from({ length: top / step + 1 }, (_, i) => i * step);
  const slot = iw / hist.length;
  const bar = Math.min(slot - 2, 28);
  const x = (i: number) => pad.l + i * slot + (slot - bar) / 2;
  const y = (v: number) => pad.t + ih - (v / top) * ih;
  const label = (h: Scale["summary"]["hist"][number]) => (h.hi == null ? `${num(h.lo)} %+` : `${num(h.lo)}–${num(h.hi)} %`);
  const medX = pad.l + Math.min(median / binW, hist.length) * slot;
  const every = slot < 26 ? 2 : 1;
  const tip = hover != null ? hist[hover] : null;

  return (
    <div ref={ref} className="relative w-full" style={{ height }}>
      {w > 0 && (
        <svg width={w} height={height} role="img" aria-label="Binaların artıq sərfiyyat faizinə görə bölgüsü" onMouseLeave={() => setHover(null)}>
          {ticks.map((t) => (
            <g key={t}>
              <line x1={pad.l} x2={w - pad.r} y1={y(t)} y2={y(t)} stroke="var(--line)" />
              <text x={pad.l - 8} y={y(t) + 4} textAnchor="end" fontSize="11" fill="var(--ink-4)" className="num">
                {num(t)}
              </text>
            </g>
          ))}
          {hist.map((h, i) => {
            const hh = Math.max(y(0) - y(h.n), h.n > 0 ? 1.5 : 0);
            return (
              <g key={i} onMouseEnter={() => setHover(i)} onFocus={() => setHover(i)} onBlur={() => setHover(null)} tabIndex={0} aria-label={`${label(h)}: ${h.n} bina`}>
                <rect x={pad.l + i * slot} y={pad.t} width={slot} height={ih} fill="transparent" />
                <rect x={x(i)} y={y(0) - hh} width={bar} height={hh} fill="var(--mercan)" opacity={hover == null || hover === i ? 0.9 : 0.45} className="transition-opacity" />
              </g>
            );
          })}
          {hist.map((h, i) =>
            i % every === 0 ? (
              <text key={"t" + i} x={pad.l + i * slot} y={height - 10} fontSize="11" fill="var(--ink-4)" textAnchor={i === 0 ? "start" : "middle"} className="num">
                {h.hi == null ? `${num(h.lo)}+` : num(h.lo)}
              </text>
            ) : null,
          )}
          <line x1={medX} x2={medX} y1={pad.t - 6} y2={pad.t + ih} stroke="var(--ink-2)" strokeWidth={1} />
          <text x={medX + 6} y={pad.t - 8} fontSize="11" fill="var(--ink-2)">
            median {pctPoints(median, 1)}
          </text>
        </svg>
      )}
      {tip && hover != null && (
        <div
          className="pointer-events-none absolute top-2 z-10 w-[180px] border border-line-strong bg-panel px-4 py-3 text-[13px] shadow-[var(--shadow-pop)]"
          style={{ left: Math.min(Math.max(pad.l + hover * slot + slot / 2 + 12, 8), Math.max(w - 188, 8)) }}
        >
          <p className="eyebrow mb-1.5 text-ink-4">{label(tip)} artıq</p>
          <p className="flex items-center justify-between gap-3 text-ink-3">
            Bina
            <span className="num font-medium text-ink">{num(tip.n)}</span>
          </p>
        </div>
      )}
    </div>
  );
}

/** Ranked hairline meters: one number at the end (share of excess), the building count beside it. */
function Shares({
  rows,
  total,
  buildings,
  limit,
  sort = true,
}: {
  rows: { key: string; label: string; kwh: number; n: number; buildings: number }[];
  total: number;
  buildings: number;
  limit?: number;
  sort?: boolean;
}) {
  const [all, setAll] = useState(false);
  const list = sort ? [...rows].sort((a, b) => b.kwh - a.kwh) : rows;
  const shown = limit && !all ? list.slice(0, limit) : list;
  const max = Math.max(...list.map((r) => r.kwh), 1);
  return (
    <div className="mt-5">
      <ul>
        {shown.map((r) => (
          <li key={r.key} className="border-t border-line py-3" title={`${num(r.n)} tapıntı · ${kwh(r.kwh)}`}>
            <div className="flex items-baseline justify-between gap-4">
              <span className="min-w-0 truncate text-[15px] text-ink-2">{r.label}</span>
              <span className="num shrink-0 text-[14px]">
                <span className="text-ink">{pct(r.kwh / Math.max(total, 1), 0)}</span>
                <span className="ml-3 inline-block w-[74px] text-right text-[12.5px] text-ink-4">{num(r.buildings)} bina</span>
              </span>
            </div>
            <div className="mt-2.5">
              <Meter value={r.kwh / max} />
            </div>
          </li>
        ))}
      </ul>
      {limit && list.length > limit && (
        <button className="eyebrow mt-3 text-ink-3 hover:text-ink" onClick={() => setAll((v) => !v)} aria-expanded={all}>
          {all ? "Qısalt" : `Hamısı (${list.length})`}
        </button>
      )}
      <p className="mt-3 text-[12px] text-ink-4">{num(buildings)} binanın cəmi. Payların cəmi 100 %; bir saat iki sətirdə olsa, böyük sətrə yazılır.</p>
    </div>
  );
}

function Validation({ d }: { d: Scale }) {
  const v = d.validation;
  const items: { value: string; label: string }[] = [
    { value: pct(v.recall, 0), label: "əkilmiş itki tapılır (jüri qaydası: dövr və günün hissəsi düz)" },
    { value: pct(v.kwh30_of_found, 0), label: "tapılanlarda kVt·saat ±30 % daxilində" },
    { value: num(v.false_rows_per_year, 1), label: "yalançı sətir, bina-ildə" },
    { value: pct(v.cause_top1, 0), label: "əkilmiş səbəb ilk təxmində düz (bütün 322 bina)" },
  ];
  return (
    <section id="yoxlama" className="mt-6 scroll-mt-28">
      <Card className="p-7">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h3 className="text-[26px] font-light">Yoxlanmış dəqiqlik</h3>
            <p className="mt-1 max-w-[760px] text-[13.5px] text-ink-3">
              Ölçüsü məlum itki {num(v.buildings)} real binanın sayğacına əlavə edilib ({num(v.anomalies)} anomaliya, {num(v.years)} bina-il); bu binalar öyrətmədə istifadə
              olunmayıb. Mühərrik onları sıfırdan axtarır.
            </p>
          </div>
        </div>
        <dl className="mt-6 grid grid-cols-2 gap-x-8 gap-y-6 md:grid-cols-4">
          {items.map((x) => (
            <div key={x.label} className="border-t border-line pt-4">
              <dt className="sr-only">{x.label}</dt>
              <dd className="numeral text-[38px]">{x.value}</dd>
              <dd className="mt-2 text-[13px] leading-[1.45] text-ink-3">{x.label}</dd>
            </div>
          ))}
        </dl>
        <p className="mt-5 text-[12.5px] text-ink-4">
          Müqayisə üçün: sintetik illərdə tapılma {pct(v.synthetic_recall, 0)} ({num(v.synthetic_anomalies)} anomaliya). Real binalar daha çətindir; əkilmiş itkilər və onların
          səbəb adları bizim generatorumuzundur.
        </p>
      </Card>
    </section>
  );
}

/** Case-fold for search: Azerbaijani rules (İ → i), and dotless ı matches i so "Iris" and "iris" both hit. */
function fold(s: string) {
  return s.toLocaleLowerCase("az").replace(/ı/g, "i");
}

type SortKey = "name" | "site" | "use" | "sqm" | "n" | "x" | "pct" | "cause" | "secs";

const COLS: { key: SortKey; label: string; right?: boolean; hideSm?: boolean }[] = [
  { key: "name", label: "Bina" },
  { key: "site", label: "Sayt" },
  { key: "use", label: "Təyinat" },
  { key: "sqm", label: "m²", right: true },
  { key: "n", label: "Tapıntı", right: true },
  { key: "x", label: "Artıq kVt·saat", right: true },
  { key: "pct", label: "%", right: true },
  { key: "cause", label: "Ən böyük səbəb" },
  { key: "secs", label: "san", right: true },
];

function sortValue(b: ScaleBuilding, k: SortKey): string | number {
  switch (k) {
    case "name":
      return shortName(b.id).toLowerCase();
    case "site":
      return b.site;
    case "use":
      return USE[b.use] ?? b.use;
    case "sqm":
      return b.sqm ?? -1;
    case "cause":
      return b.causes[0] ? causeTitle(b.causes[0][0]) : "";
    default:
      return b[k];
  }
}

function BuildingTable({ rows }: { rows: ScaleBuilding[] }) {
  const [q, setQ] = useState("");
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "pct", dir: -1 });
  const [limit, setLimit] = useState(15);

  const filtered = useMemo(() => {
    const t = fold(q.trim());
    const hit = (b: ScaleBuilding) =>
      !t ||
      [b.id, b.site, b.use, USE[b.use], b.sub, COUNTRY[b.cc], String(b.year), ...b.causes.map((c) => causeTitle(c[0])), ...Object.keys(b.parts)]
        .filter(Boolean)
        .some((s) => fold(String(s)).includes(t));
    const v = rows.filter(hit);
    return v.sort((a, b) => {
      const x = sortValue(a, sort.key);
      const y = sortValue(b, sort.key);
      const c = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), "az");
      return c * sort.dir || a.id.localeCompare(b.id);
    });
  }, [rows, q, sort]);

  const shown = filtered.slice(0, limit);
  const toggle = (key: SortKey) => setSort((s) => (s.key === key ? { key, dir: s.dir === 1 ? -1 : 1 } : { key, dir: key === "name" || key === "site" || key === "use" || key === "cause" ? 1 : -1 }));

  return (
    <section className="mt-16" aria-labelledby="bdg2-table">
      <div className="mb-5 flex flex-wrap items-end justify-between gap-5">
        <div>
          <h3 id="bdg2-table" className="text-[30px] font-light">
            Bütün binalar
          </h3>
          <p className="mt-1 text-[13.5px] text-ink-3">Axtarın: binanın adı, sayt, ölkə, təyinat və ya səbəb. Sütun başlığına klikləyin: sıralanır.</p>
        </div>
        <input
          type="search"
          className="field max-w-[340px]"
          placeholder="məs. Fox, Ofis, İrlandiya, gecə"
          aria-label="Binalarda axtar"
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setLimit(15);
          }}
        />
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[920px] text-left">
          <thead>
            <tr className="border-b border-line-strong text-ink-4">
              {COLS.map((c) => (
                <th key={c.key} className={cx("py-3 pr-4 font-normal last:pr-0", c.right && "text-right")} aria-sort={sort.key === c.key ? (sort.dir === 1 ? "ascending" : "descending") : "none"}>
                  <button className={cx("eyebrow text-[10.5px] hover:text-ink", sort.key === c.key && "text-ink")} onClick={() => toggle(c.key)}>
                    {c.label}
                    <span className="ml-1 inline-block w-2" aria-hidden>
                      {sort.key === c.key ? (sort.dir === 1 ? "↑" : "↓") : ""}
                    </span>
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((b) => (
              <tr key={b.id} className="border-b border-line align-middle text-[14.5px]">
                <td className="py-3.5 pr-4">
                  <span className="text-ink" title={b.id}>
                    {shortName(b.id)}
                  </span>
                  <span className="block text-[12px] text-ink-4">
                    {b.year} · {num(b.hours)} saat
                  </span>
                </td>
                <td className="py-3.5 pr-4 text-ink-2">
                  {b.site}
                  <span className="block text-[12px] text-ink-4">{COUNTRY[b.cc] ?? b.cc}</span>
                </td>
                <td className="py-3.5 pr-4 text-ink-2" title={b.sub}>
                  {USE[b.use] ?? b.use}
                </td>
                <td className="num py-3.5 pr-4 text-right text-ink-3">{b.sqm ? num(b.sqm) : "–"}</td>
                <td className="num py-3.5 pr-4 text-right text-ink-2">{num(b.n)}</td>
                <td className="num py-3.5 pr-4 text-right text-ink-2" title={b.xr !== b.x ? `Sətirlərin cəmi ${kwh(b.xr)}; üst-üstə düşən saatlar bir dəfə sayılıb` : undefined}>
                  {num(b.x)}
                  <span className="block text-[12px] text-ink-4">{compact(b.kwh)} illik</span>
                </td>
                <td className="num py-3.5 pr-4 text-right text-mercan">{pctPoints(b.pct, 1)}</td>
                <td className="max-w-[260px] py-3.5 pr-4 text-ink-2">
                  {b.causes[0] ? (
                    <>
                      <span className="block truncate">{causeTitle(b.causes[0][0])}</span>
                      {b.top && <span className="block truncate text-[12px] text-ink-4">ən böyük sətir: {b.top[1]}</span>}
                    </>
                  ) : (
                    <span className="text-ink-4">tapıntı yoxdur</span>
                  )}
                </td>
                <td className="num py-3.5 text-right text-ink-3">{num(b.secs, 1)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="mt-4 flex flex-wrap items-center justify-between gap-4 text-[13px] text-ink-4">
        <span>
          {num(Math.min(limit, filtered.length))} / {num(filtered.length)} bina{q && ` · “${q}” üzrə`}
        </span>
        {filtered.length > limit && (
          <div className="flex gap-2">
            <Button size="sm" onClick={() => setLimit((l) => l + 50)}>
              Daha 50
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setLimit(filtered.length)}>
              Hamısı
            </Button>
          </div>
        )}
      </div>
    </section>
  );
}

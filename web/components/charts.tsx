"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { Episode, Hour } from "@/lib/types";
import { day, dateTime, num } from "@/lib/format";
import { inPart, isChronic, type Day } from "@/lib/series";

const C = {
  actual: "var(--ink)",
  expected: "var(--ink-4)",
  waste: "var(--mercan)",
  wasteFill: "var(--mercan-soft)",
  wasteStrong: "var(--mercan-line)",
  band: "var(--band)",
  grid: "var(--line)",
  axis: "var(--ink-4)",
  ink3: "var(--ink-3)",
};

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [w, setW] = useState(0);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.floor(e.contentRect.width)));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w] as const;
}

function niceMax(v: number) {
  if (v <= 0) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  const n = v / p;
  const step = n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10;
  return step * p;
}

function path(xs: number[], ys: number[]) {
  let d = "";
  for (let i = 0; i < xs.length; i++) d += (i ? "L" : "M") + xs[i].toFixed(1) + " " + ys[i].toFixed(1);
  return d;
}

/** How many x labels fit: about one per `gap` px, never more than `most`. */
function tickStep(count: number, innerWidth: number, gap = 64, most = 8) {
  const fit = Math.max(2, Math.min(most, Math.floor(innerWidth / gap)));
  return Math.max(1, Math.ceil(count / fit));
}

/** Pointer handlers shared by the charts: hover with a mouse; on touch a tap shows the values and a sideways drag scrubs
 *  (vertical swipes still scroll the page). */
function pointerTips(onMove: (ev: React.PointerEvent) => void, clear: () => void) {
  return {
    onPointerMove: onMove,
    onPointerDown: onMove,
    onPointerLeave: (ev: React.PointerEvent) => ev.pointerType === "mouse" && clear(),
    style: { touchAction: "pan-y" } as React.CSSProperties,
  };
}

const MONTH_SHORT = ["Yan", "Fev", "Mar", "Apr", "May", "İyn", "İyl", "Avq", "Sen", "Okt", "Noy", "Dek"];

interface Tip {
  x: number;
  lines: { label: string; value: string; color?: string }[];
  title: string;
}

function Tooltip({ tip, width }: { tip: Tip | null; width: number }) {
  if (!tip) return null;
  const left = Math.min(Math.max(tip.x + 14, 8), width - 220);
  return (
    <div
      className="pointer-events-none absolute top-2 z-10 w-[220px] border border-line-strong bg-panel px-4 py-3 text-[13px] shadow-[var(--shadow-pop)]"
      style={{ left }}
    >
      <p className="eyebrow mb-2 text-ink-4">{tip.title}</p>
      {tip.lines.map((l) => (
        <p key={l.label} className="flex items-center justify-between gap-3 text-ink-3">
          <span className="flex items-center gap-1.5">
            {l.color && <span className="h-2 w-2 rounded-full" style={{ background: l.color }} />}
            {l.label}
          </span>
          <span className="num font-medium text-ink">{l.value}</span>
        </p>
      ))}
    </div>
  );
}

/** Whole year, daily: actual vs expected, findings shaded and numbered. */
export function YearChart({
  days,
  episodes,
  rank,
  onPick,
  selected,
  height = 300,
  show = "work",
}: {
  show?: "work" | "off" | "all";
  days: Day[];
  episodes: Episode[];
  rank: Map<number, number>;
  onPick?: (id: number) => void;
  selected?: number | null;
  height?: number;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [tip, setTip] = useState<Tip | null>(null);
  days = useMemo(() => (show === "all" ? days : days.filter((d) => (show === "work" ? d.work : !d.work))), [days, show]);
  const pad = { l: 56, r: 16, t: 34, b: 28 };
  const iw = Math.max(width - pad.l - pad.r, 10);
  const ih = height - pad.t - pad.b;
  const idx = useMemo(() => new Map(days.map((d, i) => [d.date, i])), [days]);
  const max = niceMax(Math.max(...days.map((d) => Math.max(d.actual, d.expected)), 1) * 1.05);
  const x = (i: number) => pad.l + (i / Math.max(days.length - 1, 1)) * iw;
  const y = (v: number) => pad.t + ih - (v / max) * ih;
  const ranged = episodes.filter((e) => !isChronic(e) && (show !== "off" || e.part_of_day === "qeyri-iş günü"));
  const nearest = (iso: string, dir: 1 | -1) => {
    if (idx.has(iso)) return idx.get(iso)!;
    const i = days.findIndex((d) => d.date >= iso);
    if (dir === 1) return i < 0 ? days.length - 1 : i;
    return i <= 0 ? 0 : i - 1;
  };

  const areas = ranged.map((e) => {
    const a = nearest(e.start_date, 1);
    const b = Math.max(nearest(e.end_date, -1), a);
    const top: string[] = [];
    const bottom: string[] = [];
    for (let i = a; i <= b; i++) {
      const d = days[i];
      top.push(`${x(i).toFixed(1)} ${y(Math.max(d.actual, d.expected)).toFixed(1)}`);
      bottom.unshift(`${x(i).toFixed(1)} ${y(d.expected).toFixed(1)}`);
    }
    return { e, a, b, d: "M" + top.join("L") + "L" + bottom.join("L") + "Z" };
  });

  const ticks = [0, 0.25, 0.5, 0.75, 1].map((t) => t * max);
  const monthStarts = days.map((d, i) => ({ d, i })).filter(({ d }, i) => i === 0 || d.date.slice(5, 7) !== days[i - 1].date.slice(5, 7));

  const onMove = (ev: React.MouseEvent) => {
    const r = (ev.currentTarget as SVGElement).getBoundingClientRect();
    const px = ev.clientX - r.left;
    const i = Math.round(((px - pad.l) / iw) * (days.length - 1));
    if (i < 0 || i >= days.length) return setTip(null);
    const d = days[i];
    setTip({
      x: x(i),
      title: `${day(d.date, true)}${d.work ? "" : " · qeyri-iş günü"}`,
      lines: [
        { label: "Faktiki", value: `${num(d.actual)} kVt·s`, color: C.actual },
        { label: "Gözlənilən", value: `${num(d.expected)} kVt·s`, color: C.expected },
        { label: "Fərq", value: `${d.actual - d.expected >= 0 ? "+" : ""}${num(d.actual - d.expected)} kVt·s` },
        { label: "Temperatur", value: `${num(d.temp, 1)} °C` },
      ],
    });
  };

  return (
    <div ref={ref} className="relative w-full" style={{ height }}>
      {width > 0 && (
        <svg width={width} height={height} {...pointerTips(onMove, () => setTip(null))} role="img" aria-label="İllik sərfiyyat qrafiki">
          {ticks.map((t) => (
            <g key={t}>
              <line x1={pad.l} x2={width - pad.r} y1={y(t)} y2={y(t)} stroke={C.grid} />
              <text x={pad.l - 8} y={y(t) + 4} textAnchor="end" fontSize="11" fill={C.axis} className="num">
                {num(t)}
              </text>
            </g>
          ))}
          {monthStarts.filter((_, k) => iw / 12 >= 30 || k % 2 === 0).map(({ d, i }) => (
            <text key={d.date} x={x(i) + 2} y={height - 8} fontSize="11" fill={C.axis}>
              {MONTH_SHORT[Number(d.date.slice(5, 7)) - 1]}
            </text>
          ))}
          {areas.map(({ e, a, b, d }) => (
            <g key={e.ep_id}>
              <rect x={x(a)} y={pad.t - 6} width={Math.max(x(b) - x(a), 2)} height={ih + 6} fill={selected === e.ep_id ? "rgba(217,45,32,0.06)" : "transparent"} />
              <path d={d} fill={C.wasteFill} />
            </g>
          ))}
          <path d={path(days.map((_, i) => x(i)), days.map((d) => y(d.expected)))} fill="none" stroke={C.expected} strokeWidth={1.4} strokeDasharray="4 3" />
          <path d={path(days.map((_, i) => x(i)), days.map((d) => y(d.actual)))} fill="none" stroke={C.actual} strokeWidth={1.4} />
          {areas.map(({ e, a, b }) => {
            const cx = (x(a) + x(b)) / 2;
            const r = rank.get(e.ep_id) ?? e.ep_id;
            const active = selected === e.ep_id;
            return (
              <g key={"m" + e.ep_id} className="cursor-pointer" onClick={() => onPick?.(e.ep_id)} role="button" aria-label={`Tapıntı ${r}`}>
                <line x1={cx} x2={cx} y1={pad.t - 8} y2={pad.t + 4} stroke={C.waste} strokeWidth={1} />
                <circle cx={cx} cy={pad.t - 18} r={10} fill={active ? C.waste : "#fff"} stroke={C.waste} strokeWidth={1.4} />
                <text x={cx} y={pad.t - 14} textAnchor="middle" fontSize="11" fontWeight={600} fill={active ? "#fff" : C.waste}>
                  {r}
                </text>
              </g>
            );
          })}
          {tip && <line x1={tip.x} x2={tip.x} y1={pad.t} y2={pad.t + ih} stroke={C.axis} strokeDasharray="2 3" />}
        </svg>
      )}
      <Tooltip tip={tip} width={width} />
    </div>
  );
}

/** Hourly (or daily for long periods) zoom on one finding. */
export function DetailChart({
  hours,
  episode,
  height = 240,
  part,
}: {
  hours: Hour[];
  episode: Pick<Episode, "start_date" | "end_date">;
  height?: number;
  /** only these hours are filled as excess (the review page shows a row's own part of day) */
  part?: string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [tip, setTip] = useState<Tip | null>(null);
  const pad = { l: 48, r: 12, t: 12, b: 26 };
  const iw = Math.max(width - pad.l - pad.r, 10);
  const ih = height - pad.t - pad.b;
  const max = niceMax(Math.max(...hours.map((h) => Math.max(h.actual, h.baseline)), 1) * 1.05);
  const x = (i: number) => pad.l + (i / Math.max(hours.length - 1, 1)) * iw;
  const y = (v: number) => pad.t + ih - (v / max) * ih;
  const inside = (h: Hour) => {
    const d = h.timestamp.slice(0, 10);
    return d >= episode.start_date && d <= episode.end_date;
  };
  const first = hours.findIndex(inside);
  let last = -1;
  hours.forEach((h, i) => inside(h) && (last = i));

  const fill: string[] = [];
  for (let i = 0; i < hours.length; i++) {
    const h = hours[i];
    if (!inside(h) || h.actual <= h.baseline || (part && !inPart(part, h))) continue;
    fill.push(`M${x(i)} ${y(h.baseline)}L${x(i)} ${y(h.actual)}`);
  }
  const dayTicks = hours.map((h, i) => ({ h, i })).filter(({ h }) => h.timestamp.slice(11, 13) === "00");
  const step = tickStep(dayTicks.length, iw, 60);

  const onMove = (ev: React.MouseEvent) => {
    const r = (ev.currentTarget as SVGElement).getBoundingClientRect();
    const i = Math.round(((ev.clientX - r.left - pad.l) / iw) * (hours.length - 1));
    if (i < 0 || i >= hours.length) return setTip(null);
    const h = hours[i];
    setTip({
      x: x(i),
      title: dateTime(h.timestamp),
      lines: [
        { label: "Faktiki", value: `${num(h.actual, 1)} kVt·s`, color: C.actual },
        { label: "Gözlənilən", value: `${num(h.baseline, 1)} kVt·s`, color: C.expected },
        { label: "Temperatur", value: `${num(h.temperature, 1)} °C` },
        { label: "Doluluq", value: `${num(h.occupancy)} nəfər` },
      ],
    });
  };

  return (
    <div ref={ref} className="relative w-full" style={{ height }}>
      {width > 0 && (
        <svg width={width} height={height} {...pointerTips(onMove, () => setTip(null))} role="img" aria-label="Tapıntı dövrü, saatlıq">
          {first >= 0 && <rect x={x(first)} y={pad.t} width={Math.max(x(last) - x(first), 2)} height={ih} fill="rgba(217,45,32,0.04)" />}
          {[0, 0.5, 1].map((t) => (
            <g key={t}>
              <line x1={pad.l} x2={width - pad.r} y1={y(t * max)} y2={y(t * max)} stroke={C.grid} />
              <text x={pad.l - 8} y={y(t * max) + 4} textAnchor="end" fontSize="11" fill={C.axis} className="num">
                {num(t * max)}
              </text>
            </g>
          ))}
          {dayTicks
            .filter((_, k) => k % step === 0)
            .map(({ h, i }) => (
              <text key={h.timestamp} x={x(i)} y={height - 8} fontSize="11" fill={C.axis}>
                {day(h.timestamp)}
              </text>
            ))}
          <path d={fill.join("")} stroke={C.wasteStrong} strokeWidth={Math.max(iw / hours.length, 1)} />
          <path d={path(hours.map((_, i) => x(i)), hours.map((h) => y(h.baseline)))} fill="none" stroke={C.expected} strokeWidth={1.3} strokeDasharray="4 3" className="motion-fade" />
          <path d={path(hours.map((_, i) => x(i)), hours.map((h) => y(h.actual)))} fill="none" stroke={C.actual} strokeWidth={1.2} pathLength={1} className="draw-path" />
          {tip && <line x1={tip.x} x2={tip.x} y1={pad.t} y2={pad.t + ih} stroke={C.axis} strokeDasharray="2 3" />}
        </svg>
      )}
      <Tooltip tip={tip} width={width} />
    </div>
  );
}

/** Small bars of daily excess for a finding card. */
export function Spark({ values, width = 120, height = 32 }: { values: number[]; width?: number; height?: number }) {
  if (!values.length) return <div style={{ width, height }} />;
  const max = Math.max(...values.map((v) => Math.abs(v)), 1);
  const bw = width / values.length;
  return (
    <svg width={width} height={height} aria-hidden>
      {values.map((v, i) => {
        const h = Math.max((Math.max(v, 0) / max) * (height - 2), v > 0 ? 1.5 : 0);
        return <rect key={i} x={i * bw + 0.5} y={height - h} width={Math.max(bw - 1, 1)} height={h} rx={0.5} fill={C.waste} opacity={0.75} />;
      })}
    </svg>
  );
}

/** Generic line chart with an optional band, used by the forecast. */
export function LineChart({
  labels,
  lines,
  band,
  height = 260,
  formatX = (s: string) => day(s),
  unit = "kVt·s",
}: {
  labels: string[];
  lines: { name: string; values: number[]; color: string; dash?: boolean; width?: number }[];
  band?: { lo: number[]; hi: number[]; name: string };
  height?: number;
  formatX?: (s: string) => string;
  unit?: string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [tip, setTip] = useState<Tip | null>(null);
  const pad = { l: 52, r: 12, t: 12, b: 26 };
  const iw = Math.max(width - pad.l - pad.r, 10);
  const ih = height - pad.t - pad.b;
  const all = [...lines.flatMap((l) => l.values), ...(band?.hi ?? [])];
  const max = niceMax(Math.max(...all, 1) * 1.05);
  const x = (i: number) => pad.l + (i / Math.max(labels.length - 1, 1)) * iw;
  const y = (v: number) => pad.t + ih - (v / max) * ih;
  const step = tickStep(labels.length, iw);

  const onMove = (ev: React.MouseEvent) => {
    const r = (ev.currentTarget as SVGElement).getBoundingClientRect();
    const i = Math.round(((ev.clientX - r.left - pad.l) / iw) * (labels.length - 1));
    if (i < 0 || i >= labels.length) return setTip(null);
    setTip({
      x: x(i),
      title: formatX(labels[i]),
      lines: [
        ...lines.map((l) => ({ label: l.name, value: `${num(l.values[i])} ${unit}`, color: l.color })),
        ...(band ? [{ label: band.name, value: `${num(band.lo[i])}–${num(band.hi[i])}` }] : []),
      ],
    });
  };

  return (
    <div ref={ref} className="relative w-full" style={{ height }}>
      {width > 0 && (
        <svg width={width} height={height} {...pointerTips(onMove, () => setTip(null))} role="img">
          {[0, 0.25, 0.5, 0.75, 1].map((t) => (
            <g key={t}>
              <line x1={pad.l} x2={width - pad.r} y1={y(t * max)} y2={y(t * max)} stroke={C.grid} />
              <text x={pad.l - 8} y={y(t * max) + 4} textAnchor="end" fontSize="11" fill={C.axis} className="num">
                {num(t * max)}
              </text>
            </g>
          ))}
          {labels.map((l, i) =>
            i % step === 0 ? (
              <text key={l} x={x(i)} y={height - 8} fontSize="11" fill={C.axis} textAnchor="middle">
                {formatX(l)}
              </text>
            ) : null,
          )}
          {band && (
            <path
              d={
                "M" +
                band.hi.map((v, i) => `${x(i)} ${y(v)}`).join("L") +
                "L" +
                band.lo
                  .map((v, i) => `${x(i)} ${y(v)}`)
                  .reverse()
                  .join("L") +
                "Z"
              }
              fill={C.band}
            />
          )}
          {lines.map((l) => (
            <path
              key={l.name}
              d={path(labels.map((_, i) => x(i)), l.values.map(y))}
              fill="none"
              stroke={l.color}
              strokeWidth={l.width ?? 1.6}
              strokeDasharray={l.dash ? "4 3" : undefined}
              pathLength={l.dash ? undefined : 1}
              className={l.dash ? "motion-fade" : "draw-path"}
            />
          ))}
          {tip && <line x1={tip.x} x2={tip.x} y1={pad.t} y2={pad.t + ih} stroke={C.axis} strokeDasharray="2 3" />}
        </svg>
      )}
      <Tooltip tip={tip} width={width} />
    </div>
  );
}

export function Legend({ items }: { items: { label: string; color: string; dash?: boolean; fill?: boolean }[] }) {
  return (
    <div className="flex flex-wrap items-center gap-5 text-[13px] text-ink-3">
      {items.map((i) => (
        <span key={i.label} className="inline-flex items-center gap-1.5">
          {i.fill ? (
            <span className="h-[7px] w-3.5" style={{ background: i.color }} />
          ) : (
            <svg width="18" height="6" aria-hidden>
              <line x1="0" x2="18" y1="3" y2="3" stroke={i.color} strokeWidth="2" strokeDasharray={i.dash ? "4 3" : undefined} />
            </svg>
          )}
          {i.label}
        </span>
      ))}
    </div>
  );
}

export const CHART = C;

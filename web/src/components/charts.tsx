import { scaleLinear } from "d3-scale";
import { area, curveMonotoneX, line } from "d3-shape";
import { useEffect, useMemo, useRef, useState } from "react";
import { cn } from "../lib/cn";
import { dayMonth, monthShort, n0, signed } from "../lib/format";

function useWidth(min = 280) {
  const ref = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(800);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(min, Math.round(e.contentRect.width))));
    ro.observe(el);
    return () => ro.disconnect();
  }, [min]);
  return [ref, w] as const;
}

export interface Pt {
  key: string | number;
  actual: number;
  expected: number;
  flag: boolean;
}

/**
 * Actual against the shadow building. Actual is the text colour, expected is
 * dashed graphite, the gap above expected is waste red. Flagged span gets a faint
 * band. Lines are labelled at their right end instead of a legend box.
 */
export function SeriesChart({
  data,
  height = 220,
  tick,
  ticks,
  title,
  unit = "kVt·saat",
}: {
  data: Pt[];
  height?: number;
  tick: (k: string | number) => string;
  ticks?: (string | number)[];
  title: string;
  unit?: string;
}) {
  const [box, W] = useWidth();
  const [hover, setHover] = useState<number | null>(null);
  const H = height;
  const m = { t: 12, r: 78, b: 24, l: 48 };

  const g = useMemo(() => {
    const n = data.length;
    const x = scaleLinear().domain([0, Math.max(n - 1, 1)]).range([m.l, W - m.r]);
    const top = Math.max(...data.map((d) => Math.max(d.actual, d.expected)), 1) * 1.08;
    const y = scaleLinear().domain([0, top]).nice(4).range([H - m.b, m.t]);
    const idx = data.map((_, i) => i);
    const act = line<number>().x((i) => x(i)).y((i) => y(data[i].actual)).curve(curveMonotoneX)(idx) ?? "";
    const exp = line<number>().x((i) => x(i)).y((i) => y(data[i].expected)).curve(curveMonotoneX)(idx) ?? "";
    const gap =
      area<number>()
        .x((i) => x(i))
        .y0((i) => y(data[i].expected))
        .y1((i) => y(Math.max(data[i].actual, data[i].expected)))
        .curve(curveMonotoneX)(idx) ?? "";
    const flagged = idx.filter((i) => data[i].flag);
    const band = flagged.length && flagged.length < n ? [x(flagged[0]) - 0.5 * (x(1) - x(0)), x(flagged[flagged.length - 1]) + 0.5 * (x(1) - x(0))] : null;
    const tickIdx = ticks ? idx.filter((i) => ticks.includes(data[i].key)) : idx.filter((i) => i % Math.max(1, Math.ceil(n / Math.max(2, W / 90))) === 0);
    return { x, y, act, exp, gap, band, tickIdx };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, W, H, ticks]);

  const last = data[data.length - 1];
  const h = hover !== null ? data[hover] : null;
  const onMove = (e: React.PointerEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * W;
    const i = Math.round(g.x.invert(px));
    setHover(i >= 0 && i < data.length ? i : null);
  };

  return (
    <figure className="m-0">
      <figcaption className="label mb-2">{title}</figcaption>
      <div ref={box} className="relative">
        <svg viewBox={`0 0 ${W} ${H}`} className="block w-full touch-none select-none" onPointerMove={onMove} onPointerLeave={() => setHover(null)} role="img" aria-label={title}>
          {g.band && <rect x={g.band[0]} y={m.t} width={g.band[1] - g.band[0]} height={H - m.t - m.b} fill="var(--waste-soft)" opacity={0.45} />}
          {g.y.ticks(4).map((v) => (
            <g key={v}>
              <line x1={m.l} x2={W - m.r} y1={g.y(v)} y2={g.y(v)} stroke="var(--grid)" />
              <text x={m.l - 8} y={g.y(v)} dy="0.32em" textAnchor="end" className="num fill-faint text-[10px]">
                {n0(v)}
              </text>
            </g>
          ))}
          {g.tickIdx.map((i) => (
            <text key={i} x={g.x(i)} y={H - 6} textAnchor="middle" className="num fill-faint text-[10px]">
              {tick(data[i].key)}
            </text>
          ))}
          <path d={g.gap} fill="var(--waste)" opacity={0.28} />
          <path d={g.exp} fill="none" stroke="var(--text)" strokeOpacity={0.5} strokeWidth={1.25} strokeDasharray="4 3" />
          <path d={g.act} fill="none" stroke="var(--measured)" strokeWidth={1.75} strokeLinejoin="round" />
          {last && (
            <>
              <text x={W - m.r + 8} y={g.y(last.actual)} dy="0.32em" className="fill-measured text-[11px]">
                faktiki
              </text>
              <text x={W - m.r + 8} y={g.y(last.expected) + (Math.abs(g.y(last.expected) - g.y(last.actual)) < 12 ? 12 : 0)} dy="0.32em" className="fill-dim text-[11px]">
                gözlənilən
              </text>
            </>
          )}
          {h && (
            <g>
              <line x1={g.x(hover!)} x2={g.x(hover!)} y1={m.t} y2={H - m.b} stroke="var(--line-strong)" />
              <circle cx={g.x(hover!)} cy={g.y(h.actual)} r={3} fill="var(--measured)" stroke="var(--bg)" strokeWidth={1.5} />
            </g>
          )}
        </svg>
        {h && (
          <div
            className="num pointer-events-none absolute top-0 border border-line-strong bg-panel px-2.5 py-1.5 text-[11.5px] leading-5"
            style={{ left: `${(g.x(hover!) / W) * 100}%`, transform: `translateX(${g.x(hover!) > W * 0.65 ? "calc(-100% - 10px)" : "10px"})` }}
          >
            <div className="text-faint">{tick(h.key)}</div>
            <div className="text-measured">{n0(h.actual)} <span className="text-faint">faktiki</span></div>
            <div className="text-dim">{n0(h.expected)} <span className="text-faint">gözlənilən</span></div>
            <div className={h.actual > h.expected ? "text-waste" : "text-dim"}>
              {signed(h.actual - h.expected)} <span className="text-faint">{unit}</span>
            </div>
          </div>
        )}
      </div>
    </figure>
  );
}

export interface DayRow {
  date: string;
  kwh: number;
  expected: number;
  work: boolean;
}

export interface Span {
  id: string;
  start: string;
  end: string;
}

/**
 * The year as one strip: a bar per day (working days solid, other days faint),
 * the shadow building as a dashed line, findings as brackets above that open
 * the finding when clicked.
 */
export function YearStrip({ daily, spans, selected, onSelect }: { daily: DayRow[]; spans: Span[]; selected: string | null; onSelect: (id: string) => void }) {
  const [box, W] = useWidth(600);
  const [hover, setHover] = useState<number | null>(null);
  const H = 250;
  const m = { t: 46, r: 12, b: 22, l: 48 };
  const n = daily.length;
  const index = useMemo(() => new Map(daily.map((d, i) => [d.date, i])), [daily]);
  const x = scaleLinear().domain([0, n]).range([m.l, W - m.r]);
  const bw = Math.max(1, x(1) - x(0) - 0.6);
  const top = Math.max(...daily.map((d) => Math.max(d.kwh, d.expected)), 1) * 1.05;
  const y = scaleLinear().domain([0, top]).nice(4).range([H - m.b, m.t]);
  const exp = line<number>().x((i) => x(i + 0.5)).y((i) => y(daily[i].expected))(daily.map((_, i) => i)) ?? "";
  const inSpan = new Set<number>();
  spans.forEach((s) => {
    for (let i = index.get(s.start) ?? 0; i <= (index.get(s.end) ?? -1); i++) inSpan.add(i);
  });
  // stagger overlapping brackets onto two rows
  const rows: { s: Span; row: number; a: number; b: number }[] = [];
  spans
    .slice()
    .sort((p, q) => p.start.localeCompare(q.start))
    .forEach((s) => {
      const a = x(index.get(s.start) ?? 0);
      const b = x((index.get(s.end) ?? 0) + 1);
      const free = [0, 1, 2].find((k) => !rows.some((r) => r.row === k && r.b + 26 > a));
      const row = free ?? 2;
      rows.push({ s, row, a, b });
    });
  const h = hover !== null ? daily[hover] : null;

  return (
    <div ref={box} className="relative">
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="block w-full touch-none select-none"
        onPointerMove={(e) => {
          const r = e.currentTarget.getBoundingClientRect();
          const i = Math.floor(x.invert(((e.clientX - r.left) / r.width) * W));
          setHover(i >= 0 && i < n ? i : null);
        }}
        onPointerLeave={() => setHover(null)}
        role="img"
        aria-label="İl ərzində gündəlik sərf"
      >
        {y.ticks(4).map((v) => (
          <g key={v}>
            <line x1={m.l} x2={W - m.r} y1={y(v)} y2={y(v)} stroke="var(--grid)" />
            <text x={m.l - 8} y={y(v)} dy="0.32em" textAnchor="end" className="num fill-faint text-[10px]">
              {n0(v)}
            </text>
          </g>
        ))}
        {daily.map((d, i) =>
          d.date.endsWith("-01") ? (
            <text key={d.date} x={x(i)} y={H - 6} className="num fill-faint text-[10px]">
              {monthShort(Number(d.date.slice(5, 7)))}
            </text>
          ) : null,
        )}
        {daily.map((d, i) => {
          const over = inSpan.has(i) && d.kwh > d.expected;
          return (
            <g key={d.date}>
              <rect x={x(i) + 0.3} width={bw} y={y(Math.min(d.kwh, over ? d.expected : d.kwh))} height={y(0) - y(Math.min(d.kwh, over ? d.expected : d.kwh))} fill={d.work ? "var(--measured)" : "var(--line-strong)"} opacity={hover === i ? 1 : d.work ? 0.55 : 0.9} />
              {over && <rect x={x(i) + 0.3} width={bw} y={y(d.kwh)} height={y(d.expected) - y(d.kwh)} fill="var(--waste)" />}
            </g>
          );
        })}
        <path d={exp} fill="none" stroke="var(--text)" strokeWidth={1} strokeDasharray="3 3" opacity={0.6} />
        {rows.map(({ s, row, a, b }) => {
          const yy = 8 + row * 13;
          const on = s.id === selected;
          return (
            <g key={s.id} className="cursor-pointer" onClick={() => onSelect(s.id)}>
              <rect x={a} y={yy - 7} width={Math.max(b - a, 14)} height={14} fill="transparent" />
              <path d={`M${a},${yy + 5} V${yy} H${Math.max(b, a + 2)} V${yy + 5}`} fill="none" stroke={on ? "var(--waste)" : "var(--line-strong)"} strokeWidth={on ? 1.5 : 1} />
              <text x={a + 2} y={yy - 2} className={cn("num text-[9.5px]", on ? "fill-waste" : "fill-faint")}>
                {s.id}
              </text>
            </g>
          );
        })}
      </svg>
      {h && (
        <div
          className="num pointer-events-none absolute border border-line-strong bg-panel px-2.5 py-1.5 text-[11.5px] leading-5"
          style={{ top: 30, left: `${(x(hover!) / W) * 100}%`, transform: `translateX(${x(hover!) > W * 0.7 ? "calc(-100% - 10px)" : "10px"})` }}
        >
          <div className="text-faint">{dayMonth(h.date)}, {h.work ? "iş günü" : "qeyri-iş günü"}</div>
          <div>{n0(h.kwh)} <span className="text-faint">faktiki</span></div>
          <div className="text-dim">{n0(h.expected)} <span className="text-faint">gözlənilən</span></div>
        </div>
      )}
    </div>
  );
}

function rgb(v: string): [number, number, number] {
  const el = document.createElement("span");
  el.style.color = v;
  document.body.appendChild(el);
  const c = getComputedStyle(el).color;
  el.remove();
  const m = c.match(/[\d.]+/g) ?? ["0", "0", "0"];
  return [Number(m[0]), Number(m[1]), Number(m[2])];
}

/** Day × hour deviation from the shadow building. Blue below, red above, panel colour = normal. */
export function Heatmap({ dates, z, theme }: { dates: string[]; z: number[][]; theme: string }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const [hover, setHover] = useState<{ x: number; y: number; i: number; h: number } | null>(null);
  const W = dates.length * 3;
  const H = 24 * 6;

  useEffect(() => {
    const c = ref.current;
    if (!c) return;
    // the theme attribute is set by the parent's effect, which runs after this one: draw on the next task
    const t = setTimeout(() => draw(c), 0);
    return () => clearTimeout(t);
  }, [z, theme, W]);

  function draw(c: HTMLCanvasElement) {
    const ctx = c.getContext("2d")!;
    const mid = rgb("var(--panel)");
    const hot = rgb("var(--waste)");
    const cold = rgb("var(--measured)");
    const mix = (v: number) => {
      const t = Math.max(-1, Math.min(1, v / 6));
      const e = t < 0 ? cold : hot;
      const a = Math.abs(t) < 0.33 ? 0 : (Math.abs(t) - 0.33) / 0.67; // |z| < 2 reads as normal
      return `rgb(${mid.map((m0, k) => Math.round(m0 + (e[k] - m0) * a)).join(",")})`;
    };
    z.forEach((row, i) =>
      row.forEach((v, hh) => {
        ctx.fillStyle = mix(v);
        ctx.fillRect(i * 3, hh * 6, 3, 6);
      }),
    );
  }

  return (
    <div className="flex gap-3">
      <div className="num relative w-9 shrink-0 text-[10px] text-faint">
        {[0, 6, 12, 18].map((hh) => (
          <span key={hh} className="absolute right-0" style={{ top: `${(hh / 24) * 100}%` }}>
            {String(hh).padStart(2, "0")}:00
          </span>
        ))}
      </div>
      <div className="relative min-w-0 flex-1">
        <canvas
          ref={ref}
          width={W}
          height={H}
          className="block h-[190px] w-full border border-line [image-rendering:pixelated]"
          onPointerMove={(e) => {
            const r = e.currentTarget.getBoundingClientRect();
            const i = Math.floor(((e.clientX - r.left) / r.width) * dates.length);
            const hh = Math.floor(((e.clientY - r.top) / r.height) * 24);
            if (i >= 0 && i < dates.length && hh >= 0 && hh < 24) setHover({ x: e.clientX - r.left, y: e.clientY - r.top, i, h: hh });
          }}
          onPointerLeave={() => setHover(null)}
        />
        <div className="num relative mt-1.5 h-4 text-[10px] text-faint">
          {dates.map((d, i) =>
            d.endsWith("-01") ? (
              <span key={d} className="absolute" style={{ left: `${(i / dates.length) * 100}%` }}>
                {monthShort(Number(d.slice(5, 7)))}
              </span>
            ) : null,
          )}
        </div>
        {hover && (
          <div className="num pointer-events-none absolute border border-line-strong bg-panel px-2.5 py-1.5 text-[11.5px] leading-5" style={{ left: hover.x + 12, top: hover.y + 12 }}>
            <div className="text-faint">
              {dayMonth(dates[hover.i])}, {String(hover.h).padStart(2, "0")}:00
            </div>
            <div className={z[hover.i][hover.h] >= 2 ? "text-waste" : "text-dim"}>z = {z[hover.i][hover.h].toFixed(1)}</div>
          </div>
        )}
      </div>
    </div>
  );
}

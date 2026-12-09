"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { Episode, Hour } from "@/lib/types";
import { inPart, isChronic } from "@/lib/series";
import { causeTitle } from "@/lib/causes";
import { num } from "@/lib/format";
import { useInView, useProgress } from "@/lib/motion";

/** The building's year as a lit facade: 52 weeks × 24 hours. Brightness = consumption;
 *  mercan (coral) = hours inside a finding where the meter ran above the expected (shadow-building) load. */

const WEEKS = 52;
const HOURS = 24;
const MONTHS = ["YAN", "FEV", "MAR", "APR", "MAY", "İYN", "İYL", "AVQ", "SEN", "OKT", "NOY", "DEK"];

export interface FacadeCell {
  w: number;
  h: number;
  actual: number; // mean kWh/h
  expected: number;
  waste: number; // share of expected that is finding waste
  ep: number | null;
  from: string;
  to: string;
}

export function buildFacade(series: Hour[], episodes: Episode[]) {
  const ranged = episodes.map((e) => ({ e, chronic: isChronic(e) }));
  const A = new Float64Array(WEEKS * HOURS);
  const B = new Float64Array(WEEKS * HOURS);
  const X = new Float64Array(WEEKS * HOURS);
  const N = new Uint16Array(WEEKS * HOURS);
  const byEp = new Map<number, Map<number, number>>();
  const first: string[] = new Array(WEEKS).fill("");
  const last: string[] = new Array(WEEKS).fill("");
  const hourWeek: number[] = new Array(series.length);
  series.forEach((s, i) => {
    const day = Math.floor(i / 24);
    const w = Math.min(Math.floor(day / 7), WEEKS - 1);
    const h = Number(s.timestamp.slice(11, 13));
    const k = w * HOURS + h;
    hourWeek[i] = w;
    A[k] += s.actual;
    B[k] += s.baseline;
    N[k] += 1;
    const d = s.timestamp.slice(0, 10);
    if (!first[w]) first[w] = d;
    last[w] = d;
    const over = s.actual - s.baseline;
    if (over <= 0) return;
    for (const { e, chronic } of ranged) {
      // A year-long non-working-day finding cannot be drawn honestly on a week × hour grid: averaged over the
      // week it stays below the colour threshold except in holiday weeks, where it would light up alone. It is
      // left off the grid (the page says so under it).
      if (chronic) continue;
      if (d < e.start_date || d > e.end_date || !inPart(e.part_of_day, s)) continue;
      X[k] += over;
      const m = byEp.get(k) ?? new Map<number, number>();
      m.set(e.ep_id, (m.get(e.ep_id) ?? 0) + over);
      byEp.set(k, m);
      break;
    }
  });
  let max = 1;
  for (let k = 0; k < A.length; k++) if (N[k]) max = Math.max(max, A[k] / N[k]);
  const cells: FacadeCell[] = [];
  for (let w = 0; w < WEEKS; w++)
    for (let h = 0; h < HOURS; h++) {
      const k = w * HOURS + h;
      const n = N[k] || 1;
      const m = byEp.get(k);
      let ep: number | null = null;
      if (m) ep = [...m.entries()].sort((a, b) => b[1] - a[1])[0][0];
      cells.push({ w, h, actual: A[k] / n, expected: B[k] / n, waste: B[k] > 0 ? X[k] / B[k] : 0, ep, from: first[w], to: last[w] });
    }
  return { cells, max, hourWeek, first };
}

function cssVar(name: string) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

export function Facade({
  series,
  episodes,
  rank,
  onPick,
  revealWeek = WEEKS,
  height = 340,
}: {
  series: Hour[];
  episodes: Episode[];
  rank: Map<number, number>;
  onPick?: (id: number) => void;
  revealWeek?: number;
  height?: number;
}) {
  const wrap = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [width, setWidth] = useState(0);
  const [theme, setTheme] = useState("dark");
  const [hover, setHover] = useState<{ c: FacadeCell; x: number; y: number } | null>(null);
  const data = useMemo(() => buildFacade(series, episodes), [series, episodes]);
  // Dusk: windows light up week by week, then the wasted hours ignite in mərcan.
  const [seenRef, seen] = useInView<HTMLDivElement>(0.25);
  const intro = useProgress(seen, 2400);
  const epName = useMemo(() => new Map(episodes.map((e) => [e.ep_id, causeTitle(e.cause_class)])), [episodes]);

  const axisW = 30;
  const axisH = 22;
  const gap = width > 900 ? 2 : 1;
  const gridW = Math.max(width - axisW, 10);
  const gridH = height - axisH;
  const cw = (gridW - gap * (WEEKS - 1)) / WEEKS;
  const ch = (gridH - gap * (HOURS - 1)) / HOURS;

  useEffect(() => {
    if (!wrap.current) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.floor(e.contentRect.width)));
    ro.observe(wrap.current);
    const mo = new MutationObserver(() => setTheme(document.documentElement.dataset.theme ?? "dark"));
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    setTheme(document.documentElement.dataset.theme ?? "dark");
    return () => {
      ro.disconnect();
      mo.disconnect();
    };
  }, []);

  useEffect(() => {
    const cv = canvas.current;
    if (!cv || !width) return;
    const dpr = window.devicePixelRatio || 1;
    cv.width = Math.round(gridW * dpr);
    cv.height = Math.round(gridH * dpr);
    const ctx = cv.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, gridW, gridH);
    const waste = cssVar("--mercan") || "#ff6f59";
    const lit = cssVar("--lit") || "214, 243, 240";
    const dark = theme !== "light";
    for (const c of data.cells) {
      const x = c.w * (cw + gap);
      const y = c.h * (ch + gap);
      const future = c.w >= revealWeek;
      const col = Math.max(0, Math.min(1, (intro * (WEEKS + 10) - c.w) / 10));
      const ignite = Math.max(0, Math.min(1, (intro - 0.55) / 0.45));
      const lvl = Math.pow(c.actual / data.max, 1.35);
      const a = future ? 0.03 : 0.03 + ((dark ? 0.05 : 0.05) + (dark ? 0.5 : 0.42) * lvl - 0.03) * col;
      ctx.globalAlpha = 1;
      ctx.fillStyle = `rgba(${lit}, ${a.toFixed(3)})`;
      ctx.fillRect(x, y, cw, ch);
      if (c.waste > 0.04 && !future && col > 0) {
        ctx.globalAlpha = Math.min(1, 0.45 + 0.55 * Math.min(1, c.waste / 0.35)) * ignite * col;
        ctx.fillStyle = waste;
        ctx.fillRect(x, y, cw, ch);
        ctx.globalAlpha = 1;
      }
    }
    ctx.globalAlpha = 1;
    if (revealWeek < WEEKS) {
      const x = revealWeek * (cw + gap) - gap / 2;
      ctx.fillStyle = cssVar("--ink") || "#f4f4f2";
      ctx.fillRect(Math.max(0, x - 0.5), 0, 1, gridH);
    }
  }, [data, width, gridW, gridH, cw, ch, gap, theme, revealWeek, intro]);

  // Narrow screens: every other month label, so three-letter names never run into each other.
  const monthEvery = (cw + gap) * 4.35 < 34 ? 2 : 1;

  const at = (ev: React.MouseEvent) => {
    const r = (ev.currentTarget as HTMLCanvasElement).getBoundingClientRect();
    const x = ev.clientX - r.left;
    const y = ev.clientY - r.top;
    const w = Math.floor(x / (cw + gap));
    const h = Math.floor(y / (ch + gap));
    if (w < 0 || w >= WEEKS || h < 0 || h >= HOURS) return null;
    return { c: data.cells[w * HOURS + h], x, y };
  };

  const monthCols = useMemo(() => {
    const seen = new Set<string>();
    const out: { label: string; w: number }[] = [];
    data.first.forEach((d, w) => {
      if (!d) return;
      const m = Number(d.slice(5, 7));
      const key = String(m);
      if (!seen.has(key) && Number(d.slice(8, 10)) <= 7) {
        seen.add(key);
        out.push({ label: MONTHS[m - 1], w });
      }
    });
    return out;
  }, [data]);

  return (
    <div ref={seenRef}>
    <div ref={wrap} className="relative w-full select-none" style={{ height }}>
      {width > 0 && (
        <>
          <div className="eyebrow absolute left-0 top-0 flex flex-col justify-between text-[10px] text-ink-4" style={{ height: gridH, width: axisW - 8 }} aria-hidden>
            <span>00</span>
            <span>06</span>
            <span>12</span>
            <span>18</span>
            <span>23</span>
          </div>
          <canvas
            ref={canvas}
            role="img"
            aria-label="Binanın ili: sütunlar həftələr, sətirlər saatlar; mərcan rəngli pəncərələr tapıntılardakı artıq sərfiyyatdır"
            className="absolute top-0 cursor-crosshair"
            style={{ left: axisW, width: gridW, height: gridH }}
            onPointerMove={(e) => e.pointerType === "mouse" && setHover(at(e))}
            onPointerLeave={(e) => e.pointerType === "mouse" && setHover(null)}
            onClick={(e) => {
              const hit = at(e);
              if (hit?.c.ep && hit.c.waste > 0.04 && onPick) onPick(hit.c.ep);
              // touch has no hover: a tap on an ordinary window shows its numbers instead
              else setHover(hit);
            }}
          />
          <div className="absolute bottom-0 text-[10px] text-ink-4" style={{ left: axisW, width: gridW, height: axisH - 6 }} aria-hidden>
            {monthCols.filter((_, i) => i % monthEvery === 0).map((m) => (
              <span key={m.label} className="eyebrow absolute top-0 text-[10px]" style={{ left: m.w * (cw + gap) }}>
                {m.label}
              </span>
            ))}
          </div>
          {hover && (
            <div
              className="pointer-events-none absolute z-10 w-[230px] border border-line-strong bg-panel px-4 py-3 text-[13px] shadow-[var(--shadow-pop)]"
              style={{ left: Math.max(0, Math.min(axisW + hover.x + 14, width - 240)), top: Math.min(hover.y + 10, gridH - 120) }}
            >
              <p className="eyebrow text-ink-4">
                {hover.c.from.slice(8, 10)}.{hover.c.from.slice(5, 7)} – {hover.c.to.slice(8, 10)}.{hover.c.to.slice(5, 7)} · {String(hover.c.h).padStart(2, "0")}:00
              </p>
              <p className="mt-2 flex justify-between text-ink-3">
                <span>Faktiki</span>
                <span className="num text-ink">{num(hover.c.actual, 1)} kVt·s</span>
              </p>
              <p className="flex justify-between text-ink-3">
                <span>Gözlənilən</span>
                <span className="num text-ink">{num(hover.c.expected, 1)} kVt·s</span>
              </p>
              {hover.c.ep && hover.c.waste > 0.04 && (
                <p className="mt-2 border-t border-line pt-2 text-mercan">
                  {rank.get(hover.c.ep)}. {epName.get(hover.c.ep)} · aç →
                </p>
              )}
            </div>
          )}
        </>
      )}
    </div>
    </div>
  );
}

export const FACADE_WEEKS = WEEKS;

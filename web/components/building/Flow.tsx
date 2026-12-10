"use client";

import { useMemo, useState } from "react";
import { causeTitle } from "@/lib/causes";
import { day, num, pct } from "@/lib/format";
import { cx } from "@/components/ui";
import { type Scene, hintedGroups } from "./data";

/** Energy flow from 1 January up to the chosen hour: meter → the six equipment groups (yearly shares from the
 *  organisers' file, applied to the metered total) → useful use or excess by cause. The excess is real (hours inside
 *  findings, above the expected load); its split over systems follows the systems each finding names, equally. */

type Node = { id: string; label: string; col: number; value: number; hot?: boolean };
type Link = { s: string; t: string; v: number; hot?: boolean };
const SHORT: [RegExp, string][] = [
  [/çiller/i, "Çiller və VRF"],
  [/ahu/i, "AHU və VAV"],
  [/qazan/i, "Qazanxana və nasoslar"],
  [/qızdırıcı/i, "Qızdırıcılar və rozetkalar"],
  [/şıqland|lift/i, "İşıq, liftlər, İT"],
  [/server/i, "Server kondisionerləri"],
];
const short = (n: string) => SHORT.find(([r]) => r.test(n))?.[1] ?? n;

export function Flow({ scene, t }: { scene: Scene; t: number }) {
  const [onlyWaste, setOnlyWaste] = useState(false);
  const data = useMemo(() => {
    let total = 0;
    const epX = new Float64Array(scene.episodes.length);
    for (let i = 0; i <= t; i++) {
      total += scene.series[i].actual;
      if (scene.epAt[i] >= 0) epX[scene.epAt[i]] += scene.excess[i];
    }
    const eqTotal = scene.equipment.reduce((s, x) => s + x.kwh, 0) || 1;
    const groups = scene.equipment.map((e) => ({ name: e.name, value: (total * e.kwh) / eqTotal }));
    const gw = new Map<string, Map<string, number>>(); // group -> cause -> kWh
    scene.episodes.forEach((e, k) => {
      if (!epX[k]) return;
      const g = hintedGroups(e, scene.equipment);
      const cause = causeTitle(e.cause_class);
      g.forEach((name) => {
        const m = gw.get(name) ?? new Map<string, number>();
        m.set(cause, (m.get(cause) ?? 0) + epX[k] / g.length);
        gw.set(name, m);
      });
    });
    const excessTotal = epX.reduce((s, x) => s + x, 0);
    return { total, groups, gw, excessTotal };
  }, [scene, t]);

  const { nodes, links } = useMemo(() => {
    const nodes: Node[] = [];
    const links: Link[] = [];
    const causes = new Map<string, number>();
    data.gw.forEach((m) => m.forEach((v, c) => causes.set(c, (causes.get(c) ?? 0) + v)));
    if (onlyWaste) {
      nodes.push({ id: "m", label: "Artıq sərf", col: 0, value: data.excessTotal, hot: true });
      data.groups.forEach((g) => {
        const w = [...(data.gw.get(g.name)?.values() ?? [])].reduce((s, x) => s + x, 0);
        if (w <= 0) return;
        nodes.push({ id: g.name, label: short(g.name), col: 1, value: w, hot: true });
        links.push({ s: "m", t: g.name, v: w, hot: true });
        data.gw.get(g.name)!.forEach((v, c) => links.push({ s: g.name, t: "c:" + c, v, hot: true }));
      });
    } else {
      nodes.push({ id: "m", label: "Sayğac", col: 0, value: data.total });
      let useful = 0;
      data.groups.forEach((g) => {
        const m = data.gw.get(g.name);
        const w = Math.min(g.value, [...(m?.values() ?? [])].reduce((s, x) => s + x, 0));
        nodes.push({ id: g.name, label: short(g.name), col: 1, value: g.value });
        links.push({ s: "m", t: g.name, v: g.value });
        links.push({ s: g.name, t: "u", v: g.value - w });
        useful += g.value - w;
        m?.forEach((v, c) => links.push({ s: g.name, t: "c:" + c, v: Math.min(v, g.value), hot: true }));
      });
      nodes.push({ id: "u", label: "Faydalı istifadə", col: 2, value: useful });
    }
    [...causes.entries()].sort((a, b) => b[1] - a[1]).forEach(([c, v]) => nodes.push({ id: "c:" + c, label: c, col: 2, value: v, hot: true }));
    return { nodes, links };
  }, [data, onlyWaste]);

  // layout: one scale for all columns, so widths are comparable
  const W = 1000;
  const H = 540;
  const GAP = 12;
  const X = [140, 440, 730];
  const NW = 14;
  const cols = [0, 1, 2].map((c) => nodes.filter((n) => n.col === c));
  const k = Math.min(...cols.filter((c) => c.length).map((c) => (H - 20 - GAP * (c.length - 1)) / Math.max(1, c.reduce((s, n) => s + n.value, 0))));
  const pos = new Map<string, { x: number; y: number; h: number; out: number; in: number }>();
  cols.forEach((c, ci) => {
    const used = c.reduce((s, n) => s + n.value * k, 0) + GAP * (c.length - 1);
    let y = 10 + (H - 20 - used) / 2;
    c.forEach((n) => {
      const h = Math.max(1, n.value * k);
      pos.set(n.id, { x: X[ci], y, h, out: 0, in: 0 });
      y += h + GAP;
    });
  });
  const bands = links
    .filter((l) => l.v > 0 && pos.has(l.s) && pos.has(l.t))
    .map((l, i) => {
      const a = pos.get(l.s)!;
      const b = pos.get(l.t)!;
      const h = l.v * k;
      const y0 = a.y + a.out;
      const y1 = b.y + b.in;
      a.out += h;
      b.in += h;
      const x0 = a.x + NW;
      const x1 = b.x;
      const mx = (x0 + x1) / 2;
      const d = `M${x0} ${y0} C${mx} ${y0} ${mx} ${y1} ${x1} ${y1} L${x1} ${y1 + h} C${mx} ${y1 + h} ${mx} ${y0 + h} ${x0} ${y0 + h} Z`;
      return <path key={i} d={d} fill={l.hot ? "var(--mercan)" : "var(--ink-4)"} opacity={l.hot ? 0.55 : 0.18} />;
    });

  const until = scene.series[t].timestamp;
  return (
    <div className="flex flex-col md:h-full">
      <div className="mb-2 flex flex-wrap items-center gap-6 text-[14px]">
        {(
          [
            [false, "Hamısı"],
            [true, "Yalnız artıq sərf"],
          ] as const
        ).map(([v, l]) => (
          <button
            key={l}
            type="button"
            className={cx("hit", onlyWaste === v ? "text-ink underline decoration-mercan underline-offset-[6px]" : "text-ink-3 hover:text-ink")}
            onClick={() => setOnlyWaste(v)}
          >
            {l}
          </button>
        ))}
        <span className="ml-auto text-ink-3">
          1 yanvar – {day(until)}, {until.slice(11, 16)}: <span className="num text-ink">{num(data.total)}</span> kVt·saat, artıq{" "}
          <span className="num text-mercan">{num(data.excessTotal)}</span> ({pct(data.excessTotal / Math.max(1, data.total))})
        </span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="xMidYMid meet" className="block w-full md:min-h-0 md:flex-1" role="img" aria-label="Enerji axını">
        {bands}
        {(() => {
          // labels of small nodes in the last column: keep at least 18 px apart
          let last = -Infinity;
          nodes.filter((n) => n.col === 2).forEach((n) => {
            const p = pos.get(n.id)!;
            const want = p.y + p.h / 2;
            (p as { ly?: number }).ly = Math.max(want, last + 18);
            last = (p as { ly?: number }).ly!;
          });
          return null;
        })()}
        {nodes.map((n) => {
          const p = pos.get(n.id) as ({ x: number; y: number; h: number; ly?: number } | undefined);
          if (!p) return null;
          const right = n.col === 2;
          const left = n.col === 0;
          return (
            <g key={n.id}>
              <rect x={p.x} y={p.y} width={NW} height={p.h} fill={n.hot ? "var(--mercan)" : "var(--ink-3)"} />
              <text
                x={left ? p.x - 10 : right ? p.x + NW + 10 : p.x + NW + 8}
                y={(p.ly ?? p.y + p.h / 2) - (p.h > 26 ? 6 : 0)}
                textAnchor={left ? "end" : "start"}
                dominantBaseline="middle"
                fill="var(--ink)"
                fontSize={13.5}
                stroke="var(--bg)"
                strokeWidth={4}
                paintOrder="stroke"
              >
                {n.label}
              </text>
              {p.h > 26 && (
                <text x={left ? p.x - 10 : p.x + NW + (right ? 10 : 8)} y={p.y + p.h / 2 + 12} textAnchor={left ? "end" : "start"} dominantBaseline="middle" fill="var(--ink-3)" fontSize={12} className="num" stroke="var(--bg)" strokeWidth={4} paintOrder="stroke">
                  {num(n.value)} kVt·s
                </text>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

export const FLOW_NOTE =
  "1 yanvardan seçilmiş saata qədər. Sistemlərə bölgü təşkilatçıların illik avadanlıq paylarıdır (saatlıq bölgü məlum deyil). Mərcan axınlar tapıntıların real artıq sərfidir; hər tapıntı adını çəkdiyi sistemlər arasında bərabər bölünür. \"Yalnız artıq sərf\" artıq sərfi öz miqyasında göstərir.";

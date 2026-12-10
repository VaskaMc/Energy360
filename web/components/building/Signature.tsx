"use client";

import { useMemo } from "react";
import { day, num } from "@/lib/format";
import { type Scene } from "./data";

/** The shadow building's question, for one hour of the day: at this outdoor temperature, how much does the building
 *  normally use? Every day of the year at the chosen hour (same kind of day) is a dot; the line is what the model
 *  expects there (mean of its hourly expectation per 1 °C, lightly smoothed); finding days are mercan. The chosen
 *  day is the large dot, with its own expected → actual gap. Click a dot to go to that day. */

export const SIGNATURE_NOTE =
  "Kölgə binanın sualı: bu saatda, bu temperaturda bina adətən nə qədər işlədir? Hər nöqtə ilin bir günüdür: seçilmiş saat və eyni gün növü (iş və ya qeyri-iş günü). Xətt modelin gözlədiyidir. Mərcan nöqtələr tapıntının günləridir. Böyük nöqtə seçilmiş gündür; nöqtəyə basın: həmin günə keçir.";

const isOff = (regime: string) => regime === "Qeyri-iş günü";

export function Signature({ scene, t, setT }: { scene: Scene; t: number; setT: (i: number) => void }) {
  const cur = scene.series[t];
  const hour = t % 24;
  const off = isOff(cur.regime);

  const pts = useMemo(() => {
    const out: { i: number; temp: number; actual: number; base: number; hot: boolean }[] = [];
    for (let i = hour; i < scene.series.length; i += 24) {
      const h = scene.series[i];
      if (isOff(h.regime) !== off) continue;
      out.push({ i, temp: h.temperature, actual: h.actual, base: h.baseline, hot: scene.excess[i] > 0 });
    }
    return out;
  }, [scene, hour, off]);

  // x and y scales from the whole year, so the frame stays still while scrubbing
  const t0 = Math.floor(scene.tempMin / 5) * 5;
  const t1 = Math.ceil(scene.tempMax / 5) * 5;
  const ymax = Math.ceil(scene.peakActual / 100) * 100;
  const L = 78;
  const R = 960;
  const T = 40;
  const B = 500;
  const X = (v: number) => L + ((v - t0) / (t1 - t0)) * (R - L);
  const Y = (v: number) => B - (v / ymax) * (B - T);

  const curve = useMemo(() => {
    const bins = new Map<number, { s: number; n: number }>();
    pts.forEach((p) => {
      const k = Math.round(p.temp);
      const b = bins.get(k) ?? { s: 0, n: 0 };
      b.s += p.base;
      b.n += 1;
      bins.set(k, b);
    });
    const keys = [...bins.keys()].sort((a, b) => a - b);
    const raw = keys.map((k) => ({ k, v: bins.get(k)!.s / bins.get(k)!.n }));
    return raw.map((p, i) => {
      const w = raw.slice(Math.max(0, i - 1), i + 2);
      return { k: p.k, v: w.reduce((s, x) => s + x.v, 0) / w.length };
    });
  }, [pts]);
  const path = curve.map((p, i) => `${i ? "L" : "M"}${X(p.k).toFixed(1)} ${Y(p.v).toFixed(1)}`).join(" ");
  const yStep = ymax >= 600 ? 200 : 100;
  const hot = scene.excess[t] > 0;
  const cx = X(cur.temperature);

  return (
    <svg viewBox="0 0 1000 560" preserveAspectRatio="xMidYMid meet" className="block h-full w-full" role="img" aria-label={`Saat ${String(hour).padStart(2, "0")}:00, ${off ? "qeyri-iş" : "iş"} günləri: temperatur və sərf`}>
      <text x={R} y={18} textAnchor="end" fill="var(--ink-3)" fontSize={14}>
        Saat <tspan fill="var(--ink)">{String(hour).padStart(2, "0")}:00</tspan>, {off ? "qeyri-iş günləri" : "iş günləri"} · {pts.length} gün
      </text>
      {/* grid and axes */}
      {Array.from({ length: ymax / yStep + 1 }, (_, i) => i * yStep).map((v) => (
        <g key={v}>
          <line x1={L} x2={R} y1={Y(v)} y2={Y(v)} stroke="var(--line)" />
          <text x={L - 10} y={Y(v) + 4} textAnchor="end" fill="var(--ink-4)" fontSize={12} className="num">
            {v}
          </text>
        </g>
      ))}
      {Array.from({ length: (t1 - t0) / 5 + 1 }, (_, i) => t0 + i * 5).map((v) => (
        <text key={v} x={X(v)} y={B + 22} textAnchor="middle" fill="var(--ink-4)" fontSize={12} className="num">
          {v} °C
        </text>
      ))}
      <text x={(L + R) / 2} y={B + 48} textAnchor="middle" fill="var(--ink-3)" fontSize={13}>
        xarici temperatur
      </text>
      <text x={L - 10} y={T - 14} textAnchor="end" fill="var(--ink-3)" fontSize={13}>
        kVt·saat
      </text>

      {/* every day at this hour */}
      {pts.map((p) => (
        <circle
          key={p.i}
          cx={X(p.temp)}
          cy={Y(p.actual)}
          r={p.hot ? 4 : 3.2}
          fill={p.hot ? "var(--mercan)" : "var(--ink-4)"}
          opacity={p.hot ? 0.85 : 0.55}
          className="cursor-pointer"
          onClick={() => setT(p.i)}
        >
          <title>
            {day(scene.series[p.i].timestamp)}: {num(p.actual)} kVt·saat (gözlənilən {num(p.base)})
          </title>
        </circle>
      ))}
      {/* the expectation */}
      <path d={path} fill="none" stroke="var(--ink)" strokeWidth={2} />
      {curve.length > 0 && (
        <text x={X(curve[curve.length - 1].k) + 8} y={Y(curve[curve.length - 1].v) + 4} fill="var(--ink)" fontSize={13}>
          gözlənilən
        </text>
      )}
      {/* the chosen day */}
      <line x1={cx} x2={cx} y1={Y(cur.baseline)} y2={Y(cur.actual)} stroke={hot ? "var(--mercan)" : "var(--ink-3)"} strokeWidth={2} />
      <circle cx={cx} cy={Y(cur.baseline)} r={4} fill="var(--bg)" stroke="var(--ink)" strokeWidth={1.5} />
      <circle cx={cx} cy={Y(cur.actual)} r={7} fill={hot ? "var(--mercan)" : "var(--ink)"} stroke="var(--bg)" strokeWidth={2} />
      <text x={cx + 14} y={Y(cur.actual) + 5} fill={hot ? "var(--mercan)" : "var(--ink)"} fontSize={14} className="num">
        {num(cur.actual)}
        {hot && <tspan fill="var(--ink-3)"> · +{num(scene.excess[t])}</tspan>}
      </text>
    </svg>
  );
}

"use client";

import { useEffect, useState } from "react";
import { num } from "@/lib/format";
import { type Scene, onThemeChange } from "./data";

/** The building as a gauge. Its look is unknown, so it is a symbol: the floor count is the building record's.
 *  Windows fill from the ground floor up with the meter (all lit = the year's peak hour); the dashed step is what the
 *  shadow building expected; lit windows above it inside a finding are mercan. People and weather stand beside it. */

const COLS = 10;
export const TOKEN_NOTE =
  "Binanın görünüşü məlum deyil: bu, simvoldur, mərtəbə sayı bina qeydindəndir. Pəncərələr aşağıdan yuxarı sayğacla dolur (bütün fasad = ilin pik saatı), \"faktiki\" həmin səviyyədir. Qırıq xətt kölgə binanın gözlədiyi səviyyədir. Xəttdən yuxarı: mərcan = tapıntının artıq sərfi; solğun = gözləniləndən bir az çox, amma tapıntı deyil (adi tərəddüd). Solda binadakı insanlar, sağda xarici hava.";

export function Token({ scene, t, name, floors: rawFloors }: { scene: Scene; t: number; name: string; floors: number }) {
  const floors = Math.max(4, Math.min(20, rawFloors || 12));
  const N = floors * COLS;
  const [light, setLight] = useState(false);
  useEffect(() => {
    const read = () => setLight(document.documentElement.dataset.theme === "light");
    read();
    return onThemeChange(read);
  }, []);

  const h = scene.series[t];

  const lit = Math.min(N, Math.round((N * h.actual) / scene.peakActual));
  const expCount = Math.min(N, Math.round((N * h.baseline) / scene.peakActual));
  const hot = scene.excess[t] > 0;

  // geometry (viewBox 1000 × 600)
  const W = 1000;
  const H = 600;
  const ground = 548;
  const lobby = 34;
  const fh = Math.min(34, 400 / floors);
  const bw = 330;
  const bx = (W - bw) / 2;
  const top = ground - lobby - floors * fh;
  const cw = bw / COLS;
  const rowTop = (r: number) => ground - lobby - (r + 1) * fh; // r = 0 is the ground floor's row
  const ink = light ? "#08141a" : "#e6f0f2";
  const faint = light ? "rgba(8,20,26,.45)" : "rgba(230,240,242,.45)";
  const edge = light ? "rgba(8,20,26,.4)" : "rgba(214,243,240,.3)";
  const body = light ? "#dbe5e6" : "#0c1b22";
  const glass = light ? "#b4c3c6" : "#13262f";
  const warm = light ? "#e9b949" : "#eadfb9";
  const mercan = light ? "#c8442f" : "#ff6f59";

  // levels: the meter and the expectation as heights on the building (the whole facade = the year's peak hour)
  const levelY = (kwh: number) => ground - lobby - Math.min(1, kwh / scene.peakActual) * floors * fh;
  const expY = levelY(h.baseline);
  const actY = levelY(h.actual);

  // side gauges
  const gH = floors * fh;
  const gTop = ground - lobby - gH;
  const occF = Math.min(1, h.occupancy / scene.peakOcc);
  const t0 = Math.floor(scene.tempMin);
  const t1 = Math.ceil(scene.tempMax);
  const tf = (h.temperature - t0) / Math.max(1, t1 - t0);
  const gx = bx - 150;
  const occY = Math.min(gTop + gH * (1 - occF), ground - lobby - 34); // keep the number clear of the "binada" caption
  const tx = bx + bw + 140;
  const tempY = Math.min(gTop + gH * (1 - tf), ground - lobby - 30);

  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      preserveAspectRatio="xMidYMid meet"
      className="block h-full w-full"
      role="img"
      aria-label={`${name}: ${num(h.actual)} kVt·saat (gözlənilən ${num(h.baseline)}), ${num(h.occupancy)} nəfər, ${num(h.temperature, 1)} °C`}
    >
      <line x1={0} x2={W} y1={ground} y2={ground} stroke={edge} />

      {/* building */}
      <rect x={bx - 6} y={top - 8} width={bw + 12} height={8} fill={body} stroke={edge} />
      <rect x={bx} y={top} width={bw} height={ground - top} fill={body} stroke={edge} />
      {Array.from({ length: N }, (_, k) => {
        const r = Math.floor(k / COLS);
        const c = k % COLS;
        const on = k < lit;
        const above = k >= expCount; // windows past the expected count (each window = 1/N of the peak hour)
        const fill = !on ? glass : above && hot ? mercan : warm;
        const op = !on ? 1 : above && !hot ? 0.4 : 0.95;
        return <rect key={k} x={bx + c * cw + cw * 0.18} y={rowTop(r) + fh * 0.2} width={cw * 0.64} height={fh * 0.6} fill={fill} opacity={op} />;
      })}
      <rect x={bx} y={ground - lobby} width={bw} height={lobby} fill={body} stroke={edge} />
      <rect x={W / 2 - 22} y={ground - lobby + 6} width={44} height={lobby - 6} fill={h.occupancy > 20 ? warm : glass} />
      {/* expected level (dashed, right label) and the meter's level (tick, left label) */}
      <line x1={bx - 8} x2={bx + bw + 14} y1={expY} y2={expY} stroke={ink} strokeWidth={1.6} strokeDasharray="6 5" />
      <text x={bx + bw + 20} y={expY + 4} fill={ink} fontSize={13}>
        gözlənilən <tspan className="num">{num(h.baseline)}</tspan>
      </text>
      <line x1={bx - 18} x2={bx} y1={actY} y2={actY} stroke={hot ? mercan : ink} strokeWidth={2} />
      <text x={bx - 24} y={actY + 4} textAnchor="end" fill={hot ? mercan : ink} fontSize={13}>
        faktiki <tspan className="num">{num(h.actual)}</tspan>
      </text>
      {/* key */}
      <g fontSize={12} fill={faint}>
        {(
          [
            [warm, 0.95, "sayğac"],
            [mercan, 0.95, "tapıntının artıq sərfi"],
            [warm, 0.4, "gözləniləndən çox, tapıntı deyil"],
          ] as [string, number, string][]
        ).map(([c, o, l], i) => (
          <g key={l} transform={`translate(${bx - 40 + i * 150} ${ground + 30})`}>
            <rect width={11} height={8} y={-8} fill={c} opacity={o} />
            <text x={17}>{l}</text>
          </g>
        ))}
      </g>
      {/* people */}
      <rect x={gx} y={gTop} width={8} height={gH} fill="none" stroke={edge} />
      <rect x={gx} y={gTop + gH * (1 - occF)} width={8} height={gH * occF} fill={ink} opacity={0.75} />
      <text x={gx - 12} y={occY + 5} textAnchor="end" fill={ink} fontSize={17}>
        {num(h.occupancy)}
      </text>
      <text x={gx - 12} y={occY + 22} textAnchor="end" fill={faint} fontSize={12}>
        nəfər
      </text>
      <text x={gx + 4} y={ground - 12} textAnchor="middle" fill={faint} fontSize={12}>
        binada
      </text>
      {/* weather */}
      <rect x={tx} y={gTop} width={8} height={gH} fill="none" stroke={edge} />
      <rect x={tx} y={gTop + gH * (1 - tf)} width={8} height={gH * tf} fill={ink} opacity={0.75} />
      <text x={tx + 20} y={tempY + 5} fill={ink} fontSize={17}>
        {num(h.temperature, 1)} °C
      </text>
      <text x={tx + 4} y={ground - 12} textAnchor="middle" fill={faint} fontSize={12}>
        çöldə
      </text>
    </svg>
  );
}

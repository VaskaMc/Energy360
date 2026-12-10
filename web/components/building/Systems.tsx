"use client";

import { useMemo } from "react";
import { causeTitle } from "@/lib/causes";
import { num, pct } from "@/lib/format";
import { type Scene, hintedGroups } from "./data";

/** Where the energy goes, as a building section. A schematic: the plan is unknown, so places are symbolic. Yearly
 *  shares are the organisers' equipment file. Which systems a finding involves is the cause model's guess
 *  (equipment_hint), labelled "ehtimal". Waste per system splits a finding's kWh equally over the systems it names. */

export const SYSTEMS_NOTE =
  "Sxem: binanın planı məlum deyil, sistemlərin yeri simvolikdir. İllik paylar təşkilatçıların avadanlıq faylındandır. Cari saatın tapıntısının aid olduğu sistemlər mərcan rəngdədir: bu, səbəb modelinin ehtimalıdır, ölçmə deyil. \"Tapıntılarda\" hər tapıntının kVt·saatını adını çəkdiyi sistemlər arasında bərabər bölür: təxmindir.";

type Kind = "chiller" | "ahu" | "plugs" | "lights" | "server" | "boiler" | "other";
const KINDS: { kind: Kind; test: RegExp; short: string }[] = [
  { kind: "chiller", test: /çiller|vrf|soyutma/i, short: "Çiller və VRF" },
  { kind: "ahu", test: /ahu|ventil|vav/i, short: "AHU və VAV" },
  { kind: "plugs", test: /qızdırıcı|rozet/i, short: "Qızdırıcılar, rozetkalar" },
  { kind: "lights", test: /şıqland|lift/i, short: "İşıq, liftlər, İT" },
  { kind: "server", test: /server/i, short: "Server kondisionerləri" },
  { kind: "boiler", test: /qazan|isitmə|nasos/i, short: "Qazanxana və nasoslar" },
];
// glyph anchor (where the leader line ends) and label position per kind
const PLACE: Record<Kind, { gx: number; gy: number; lx: number; ly: number; side: "l" | "r" }> = {
  chiller: { gx: 300, gy: 112, lx: 210, ly: 96, side: "l" },
  ahu: { gx: 700, gy: 116, lx: 790, ly: 96, side: "r" },
  plugs: { gx: 262, gy: 262, lx: 210, ly: 246, side: "l" },
  lights: { gx: 742, gy: 228, lx: 790, ly: 246, side: "r" },
  server: { gx: 262, gy: 400, lx: 210, ly: 384, side: "l" },
  boiler: { gx: 640, gy: 520, lx: 790, ly: 504, side: "r" },
  other: { gx: 500, gy: 300, lx: 790, ly: 384, side: "r" },
};

export function Systems({ scene, t }: { scene: Scene; t: number }) {
  const total = scene.equipment.reduce((s, x) => s + x.kwh, 0) || 1;
  const nodes = useMemo(() => {
    const used = new Set<Kind>();
    return scene.equipment.map((e) => {
      const k = KINDS.find((x) => !used.has(x.kind) && x.test.test(e.name));
      if (k) used.add(k.kind);
      return { ...e, kind: (k?.kind ?? "other") as Kind, short: k?.short ?? e.name, share: e.kwh / total };
    });
  }, [scene.equipment, total]);
  const waste = useMemo(() => {
    const m = new Map<string, number>();
    scene.episodes.forEach((e) => {
      const g = hintedGroups(e, scene.equipment);
      g.forEach((name) => m.set(name, (m.get(name) ?? 0) + e.excess_kwh / g.length));
    });
    return m;
  }, [scene]);

  const ep = scene.epAt[t] >= 0 ? scene.episodes[scene.epAt[t]] : null;
  const active = new Set(ep ? hintedGroups(ep, scene.equipment) : []);
  const on = (k: Kind) => nodes.some((n) => n.kind === k && active.has(n.name));
  const h = scene.series[t];
  const load = h.actual / scene.peakActual;
  const flow = -(t * 7) % 300;
  const stroke = (k: Kind) => (on(k) ? "var(--mercan)" : "var(--ink-3)");

  const FL = 140; // roof slab
  const GR = 470; // ground
  const floorsY = Array.from({ length: 11 }, (_, i) => FL + (i + 1) * 30);

  return (
    <svg viewBox="0 0 1000 600" preserveAspectRatio="xMidYMid meet" className="block h-full w-full" role="img" aria-label="Sistemlər: binanın kəsiyi">
      {/* section */}
      <g fill="none" stroke="var(--line-strong)">
        <rect x={240} y={FL} width={520} height={GR - FL} />
        <rect x={240} y={GR} width={520} height={90} strokeDasharray="3 5" />
        {floorsY.map((y) => (
          <line key={y} x1={240} x2={760} y1={y} y2={y} stroke="var(--line)" />
        ))}
      </g>
      <line x1={0} x2={1000} y1={GR} y2={GR} stroke="var(--line-strong)" />

      {/* lift shaft */}
      <rect x={724} y={FL} width={26} height={GR - FL} fill="none" stroke={stroke("lights")} strokeOpacity={0.7} />
      <rect x={728} y={FL + 30 * ((Math.floor(t / 3) % 10) + 0.15)} width={18} height={22} fill={stroke("lights")} opacity={0.5} />
      {/* ceiling lamps on every floor */}
      {[FL, ...floorsY].slice(0, 11).map((y) =>
        [340, 600].map((x) => <line key={`${x}-${y}`} x1={x - 6} x2={x + 6} y1={y + 3} y2={y + 3} stroke={stroke("lights")} strokeOpacity={0.2 + load * 0.4} strokeWidth={1.5} />),
      )}
      {/* heaters by the windows */}
      {[230, 290, 320].map((y) => (
        <g key={y} stroke={stroke("plugs")} fill="none">
          <rect x={250} y={y + 8} width={22} height={14} />
          {[255, 260, 265].map((x) => (
            <line key={x} x1={x} x2={x} y1={y + 10} y2={y + 20} />
          ))}
        </g>
      ))}
      {/* server room */}
      <rect x={248} y={380} width={120} height={30} fill="none" stroke={stroke("server")} strokeDasharray="2 3" />
      {[256, 282, 308].map((x) => (
        <g key={x} stroke={stroke("server")} fill="none">
          <rect x={x} y={384} width={18} height={24} />
          <line x1={x + 3} x2={x + 15} y1={391} y2={391} />
          <line x1={x + 3} x2={x + 15} y1={398} y2={398} />
        </g>
      ))}
      {/* roof: chiller with fans, air handler with louvres */}
      <g stroke={stroke("chiller")} fill="var(--bg)">
        <rect x={290} y={96} width={140} height={44} />
        {[318, 360, 402].map((x) => (
          <g key={x} transform={`translate(${x} 118) rotate(${(t * 31) % 360})`}>
            <circle r={13} fill="none" />
            <line x1={-12} x2={12} y1={0} y2={0} />
            <line x1={0} x2={0} y1={-12} y2={12} />
          </g>
        ))}
      </g>
      <g stroke={stroke("ahu")} fill="var(--bg)">
        <rect x={560} y={104} width={150} height={36} />
        {Array.from({ length: 8 }, (_, i) => (
          <line key={i} x1={578 + i * 16} x2={578 + i * 16} y1={110} y2={134} />
        ))}
      </g>
      {/* basement: boiler and pump */}
      <g stroke={stroke("boiler")} fill="none">
        <rect x={560} y={490} width={70} height={56} rx={14} />
        <circle cx={660} cy={530} r={12} />
        <line x1={630} x2={648} y1={530} y2={530} />
      </g>

      {/* the feed: meter → riser → each system */}
      <g>
        <rect x={86} y={GR - 22} width={44} height={44} fill="var(--bg)" stroke="var(--ink-3)" />
        <text x={108} y={GR + 5} textAnchor="middle" fill="var(--ink)" fontSize={12}>
          kVt
        </text>
        <text x={108} y={GR + 42} textAnchor="middle" fill="var(--ink-3)" fontSize={12}>
          sayğac
        </text>
        <text x={108} y={GR - 34} textAnchor="middle" fill="var(--ink)" fontSize={15}>
          {num(h.actual)} kVt·saat
        </text>
      </g>
      <path d={`M130 ${GR} H500 M500 ${GR + 60} V118`} fill="none" stroke="var(--ink-3)" strokeWidth={1.5 + load * 4} />
      <path d={`M130 ${GR} H500 M500 ${GR + 60} V118`} fill="none" stroke="var(--bg)" strokeWidth={1.2} strokeDasharray="2 10" strokeDashoffset={flow} />
      {(
        [
          ["chiller", `M500 140 V128 H430`],
          ["ahu", `M500 128 H560`],
          ["plugs", `M500 262 H272`],
          ["lights", `M500 228 H724`],
          ["server", `M500 395 H368`],
          ["boiler", `M500 518 H560`],
        ] as [Kind, string][]
      )
        .filter(([k]) => nodes.some((n) => n.kind === k))
        .map(([k, d]) => (
          <path key={k} d={d} fill="none" stroke={on(k) ? "var(--mercan)" : "var(--ink-4)"} strokeWidth={on(k) ? 2 : 1.2} />
        ))}

      {/* labels with leader lines */}
      {nodes.map((n) => {
        const p = PLACE[n.kind];
        const a = active.has(n.name);
        const w = waste.get(n.name) ?? 0;
        const anchor = p.side === "l" ? "end" : "start";
        return (
          <g key={n.name}>
            <line x1={p.side === "l" ? p.lx + 6 : p.lx - 6} x2={p.gx} y1={p.ly + 6} y2={p.gy} stroke="var(--ink-4)" strokeWidth={0.8} />
            <text x={p.lx} y={p.ly} textAnchor={anchor} fill={a ? "var(--mercan)" : "var(--ink)"} fontSize={14}>
              {n.short}
            </text>
            <text x={p.lx} y={p.ly + 18} textAnchor={anchor} fill="var(--ink-3)" fontSize={12}>
              {pct(n.share, 0)} · {num(n.kwh / 1000)} MVt·saat/il
            </text>
            {w > 0 && (
              <text x={p.lx} y={p.ly + 34} textAnchor={anchor} fill="var(--ink-3)" fontSize={12}>
                tapıntılarda ≈ <tspan fill="var(--mercan)">{num(w)}</tspan> kVt·saat
              </text>
            )}
            {a && ep && (
              <text x={p.lx} y={p.ly + (w > 0 ? 50 : 34)} textAnchor={anchor} fill="var(--mercan)" fontSize={12}>
                ehtimal: {causeTitle(ep.cause_class).toLocaleLowerCase("az")}
              </text>
            )}
          </g>
        );
      })}
    </svg>
  );
}

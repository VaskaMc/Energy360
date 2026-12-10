import type { Episode, Hour, Summary } from "@/lib/types";
import { inPart, isChronic } from "@/lib/series";

/** Everything the Bina page draws, derived once from the analysis: per hour, the finding that covers it (if any)
 *  and its excess. Nothing here is invented: an hour is "excess" only inside a finding's own dates and part of day,
 *  and only by what the meter ran above the shadow building (actual − expected). */
export interface Scene {
  series: Hour[];
  episodes: Episode[];
  /** index into episodes of the finding covering hour i, or -1 */
  epAt: Int16Array;
  /** kWh above the expected load in hour i, inside a finding; 0 elsewhere */
  excess: Float32Array;
  peakActual: number;
  peakOcc: number;
  tempMin: number;
  tempMax: number;
  /** equipment groups of the analysis (annual kWh from the organisers' file) */
  equipment: { name: string; kwh: number }[];
}

export function buildScene(summary: Summary, episodes: Episode[]): Scene {
  const series = summary.series;
  const n = series.length;
  const epAt = new Int16Array(n).fill(-1);
  const excess = new Float32Array(n);
  // Bigger findings first, so an hour inside two findings belongs to the larger one; the year-long
  // non-working-day finding last, so a dated finding wins where both apply.
  const order = episodes
    .map((e, i) => ({ e, i, chronic: isChronic(e) }))
    .sort((a, b) => Number(a.chronic) - Number(b.chronic) || b.e.excess_kwh - a.e.excess_kwh);
  let peakActual = 1;
  let peakOcc = 1;
  let tempMin = Infinity;
  let tempMax = -Infinity;
  for (let i = 0; i < n; i++) {
    const h = series[i];
    peakActual = Math.max(peakActual, h.actual);
    peakOcc = Math.max(peakOcc, h.occupancy);
    tempMin = Math.min(tempMin, h.temperature);
    tempMax = Math.max(tempMax, h.temperature);
    const d = h.timestamp.slice(0, 10);
    for (const { e, i: k } of order) {
      if (d < e.start_date || d > e.end_date || !inPart(e.part_of_day, h)) continue;
      epAt[i] = k;
      excess[i] = Math.max(0, h.actual - h.baseline);
      break;
    }
  }
  return { series, episodes, epAt, excess, peakActual, peakOcc, tempMin, tempMax, equipment: summary.equipment };
}

/** The hour to open on: the largest single-hour excess of the year. */
export function startHour(s: Scene) {
  let best = 0;
  for (let i = 1; i < s.excess.length; i++) if (s.excess[i] > s.excess[best]) best = i;
  return best;
}

/** Equipment groups a finding names (engine's equipment_hint, "; "-separated), in the analysis' own names. */
export function hintedGroups(e: Episode, equipment: { name: string }[]) {
  const names = new Set(equipment.map((x) => x.name));
  return e.equipment_hint
    .split(";")
    .map((x) => x.trim())
    .filter((x) => names.has(x));
}

export const WEEKDAYS = ["Bazar", "Bazar ertəsi", "Çərşənbə axşamı", "Çərşənbə", "Cümə axşamı", "Cümə", "Şənbə"];

export function weekday(iso: string) {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return WEEKDAYS[new Date(Date.UTC(y, m - 1, d)).getUTCDay()];
}

/** Theme colours from the CSS variables, for canvas and WebGL drawing. */
export function themeColors() {
  const cs = getComputedStyle(document.documentElement);
  const v = (n: string) => cs.getPropertyValue(n).trim();
  return { bg: v("--bg"), surface: v("--surface"), ink: v("--ink"), ink3: v("--ink-3"), ink4: v("--ink-4"), line: v("--line"), mercan: v("--mercan"), light: document.documentElement.dataset.theme === "light" };
}

/** Re-render when the theme switches (data-theme on <html>). */
export function onThemeChange(cb: () => void) {
  const mo = new MutationObserver(cb);
  mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  return () => mo.disconnect();
}

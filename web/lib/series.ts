import type { Episode, Hour } from "./types";

export interface Day {
  date: string; // YYYY-MM-DD
  actual: number;
  expected: number;
  temp: number;
  work: boolean;
}

export function toDays(series: Hour[]): Day[] {
  const out: Day[] = [];
  let cur: Day | null = null;
  let n = 0;
  let work = false;
  for (const h of series) {
    const d = h.timestamp.slice(0, 10);
    if (!cur || cur.date !== d) {
      if (cur) {
        cur.temp /= n;
        cur.work = work;
        out.push(cur);
      }
      cur = { date: d, actual: 0, expected: 0, temp: 0, work: false };
      n = 0;
      work = false;
    }
    cur.actual += h.actual;
    cur.expected += h.baseline;
    cur.temp += h.temperature;
    if (h.regime !== "Qeyri-iş günü") work = true;
    n++;
  }
  if (cur) {
    cur.temp /= n;
    cur.work = work;
    out.push(cur);
  }
  return out;
}

const PART_HOURS: Record<string, (h: number) => boolean> = {
  gecə: (h) => h >= 23 || h < 5,
  "səhər tezdən": (h) => h >= 5 && h < 8,
  "iş saatları": (h) => h >= 8 && h < 18,
  axşam: (h) => h >= 18 && h < 23,
  "bütün gün": () => true,
  "qeyri-iş günü": () => true,
};

export function inPart(part: string, h: Hour) {
  const hour = Number(h.timestamp.slice(11, 13));
  if (part === "qeyri-iş günü") return h.regime === "Qeyri-iş günü";
  const f = PART_HOURS[part] ?? (() => true);
  return f(hour) && (part === "bütün gün" || h.regime !== "Qeyri-iş günü" || part === "gecə");
}

export const isChronic = (e: Episode) => e.kind === "nonwork_uplift" || (e.start_date.endsWith("-01-01") && e.end_date.endsWith("-12-31"));

/** Daily excess (actual − expected) of a finding's own hours, for sparklines and ramps. */
export function findingDaily(series: Hour[], e: Episode) {
  const map = new Map<string, number>();
  for (const h of series) {
    const d = h.timestamp.slice(0, 10);
    if (d < e.start_date || d > e.end_date) continue;
    if (!inPart(e.part_of_day, h)) continue;
    map.set(d, (map.get(d) ?? 0) + (h.actual - h.baseline));
  }
  return [...map.entries()].map(([date, v]) => ({ date, v }));
}

export function hoursBetween(series: Hour[], start: string, end: string) {
  return series.filter((h) => {
    const d = h.timestamp.slice(0, 10);
    return d >= start && d <= end;
  });
}

export function shiftDate(iso: string, days: number) {
  const t = new Date(iso.slice(0, 10) + "T00:00:00Z").getTime() + days * 86400000;
  return new Date(t).toISOString().slice(0, 10);
}

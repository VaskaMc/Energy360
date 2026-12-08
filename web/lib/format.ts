// Azerbaijani number style: thin space between thousands, comma for decimals.
const NBSP = " ";

export function num(v: number | null | undefined, digits = 0): string {
  if (v == null || !Number.isFinite(v)) return "–";
  const fixed = Math.abs(v).toFixed(digits);
  const [int, dec] = fixed.split(".");
  const grouped = int.replace(/\B(?=(\d{3})+(?!\d))/g, NBSP);
  return (v < 0 ? "−" : "") + grouped + (dec ? "," + dec : "");
}

export function kwh(v: number, digits = 0) {
  return `${num(v, digits)} kVt·saat`;
}

export function azn(v: number, digits = 0) {
  return `${num(v, digits)} AZN`;
}

export function pct(v: number, digits = 1) {
  return `${num(v * 100, digits)} %`;
}

/** Compact: 89 874 → "89,9 min", 1 199 913 → "1,2 mln" */
export function compact(v: number) {
  const a = Math.abs(v);
  if (a >= 1e6) return `${num(v / 1e6, 1)} mln`;
  if (a >= 1e4) return `${num(v / 1e3, 1)} min`;
  return num(v);
}

const MONTHS = ["yan", "fev", "mar", "apr", "may", "iyn", "iyl", "avq", "sen", "okt", "noy", "dek"];
const MONTHS_LONG = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avqust", "sentyabr", "oktyabr", "noyabr", "dekabr"];

function parts(iso: string) {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return { y, m, d };
}

export function day(iso: string, withYear = false) {
  const { y, m, d } = parts(iso);
  return `${d} ${MONTHS[m - 1]}${withYear ? " " + y : ""}`;
}

export function period(start: string, end: string) {
  const a = parts(start);
  const b = parts(end);
  if (a.m === 1 && a.d === 1 && b.m === 12 && b.d === 31 && a.y === b.y) return `bütün ${a.y}`;
  if (start.slice(0, 10) === end.slice(0, 10)) return day(start, true);
  if (a.m === b.m && a.y === b.y) return `${a.d}–${b.d} ${MONTHS[a.m - 1]} ${a.y}`;
  return `${day(start)} – ${day(end)} ${b.y}`;
}

export function monthName(m: number) {
  return MONTHS_LONG[m - 1];
}

export function daysBetween(start: string, end: string) {
  const ms = new Date(end.slice(0, 10)).getTime() - new Date(start.slice(0, 10)).getTime();
  return Math.round(ms / 86400000) + 1;
}

export function dateTime(iso: string) {
  const { y, m, d } = parts(iso);
  const t = iso.slice(11, 16);
  return `${d} ${MONTHS[m - 1]} ${y}${t ? ", " + t : ""}`;
}

/** Azerbaijani ordinal suffix: 1-ci, 3-cü, 6-cı, 9-cu, 10-cu, 40-cı, 100-cü */
export function ordinal(n: number) {
  const k = Math.round(n);
  const last = k % 10;
  const tens = Math.floor(k / 10) % 10;
  let s: string;
  if (last !== 0) s = { 1: "ci", 2: "ci", 3: "cü", 4: "cü", 5: "ci", 6: "cı", 7: "ci", 8: "ci", 9: "cu" }[last as 1]!;
  else if (k % 100 === 0) s = "cü";
  else s = { 1: "cu", 2: "ci", 3: "cu", 4: "cı", 5: "ci", 6: "cı", 7: "ci", 8: "ci", 9: "cı" }[tens as 1]!;
  return `${k}-${s}`;
}

/** Day of the alarm counted from the finding's start: lead 0.5 d → "1-ci gün" */
export function alarmDay(leadDays: number) {
  return `${ordinal(Math.floor(leadDays) + 1)} gün`;
}

/** Values that the API already gives in percent (9.5 = 9,5 %) */
export function pctPoints(v: number, digits = 1) {
  return `${num(v, digits)} %`;
}

/** Why the live replay gave no alert for a finding (early-warning item status). */
export function ewReason(status?: string) {
  if (status === "warmup") return "ilk günlər: model hələ öyrənirdi";
  if (status === "unseen_weather") return "model bu havanı hələ görməmişdi";
  return "canlı rejimdə siqnal çıxmazdı";
}

/** A number for a sentence: 2 697 → "2 700", 613 → "610". Tables and exports keep the exact value. */
export function approx(v: number) {
  const a = Math.abs(v);
  const step = a >= 1000 ? 100 : a >= 100 ? 10 : 1;
  return num(Math.round(v / step) * step);
}

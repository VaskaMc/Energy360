// Azerbaijani convention: thin space for thousands, comma for decimals.
const group = (s: string) => s.replace(/\B(?=(\d{3})+(?!\d))/g, " ");

export function n0(x: number): string {
  const r = Math.round(x);
  return (r < 0 ? "−" : "") + group(String(Math.abs(r)));
}

export function n1(x: number): string {
  const [i, d] = Math.abs(x).toFixed(1).split(".");
  return (x < 0 ? "−" : "") + group(i) + "," + d;
}

export const signed = (x: number) => (x > 0 ? "+" : "") + n0(x);

const MONTHS = ["yan", "fev", "mar", "apr", "may", "iyn", "iyl", "avq", "sen", "okt", "noy", "dek"];
export const monthShort = (m: number) => MONTHS[m - 1];

/** 2025-07-14 → 14 iyl */
export const dayMonth = (d: string) => `${Number(d.slice(8, 10))} ${monthShort(Number(d.slice(5, 7)))}`;

/** 2025-06-23 … 2025-07-16 → 23 iyn – 16 iyl 2025 */
export function period(a: string, b: string): string {
  if (a === b) return `${dayMonth(a)} ${a.slice(0, 4)}`;
  return `${dayMonth(a)} – ${dayMonth(b)} ${b.slice(0, 4)}`;
}

export const days = (a: string, b: string) => Math.round((Date.parse(b) - Date.parse(a)) / 864e5) + 1;

export const CLASS_LABEL: Record<string, string> = {
  NONWORK_SETBACK: "Həftəsonu rejimi işləmir",
  HOLIDAY_NOT_SETBACK: "Bayram rejimi işləmir",
  NIGHT_COOLING_ON: "Gecə soyutma açıq",
  NIGHT_HEATING_ON: "Gecə isitmə açıq",
  NIGHT_LEFT_ON: "Gecə açıq qalıb",
  EARLY_START: "Erkən start",
  EVENING_OVERRUN: "Axşam uzanır",
  ALLDAY_ON: "Sutka boyu işləyib",
  CHILLER_DEGRADATION: "Çiller zəifləyir",
  CHILLER_FAULT: "Çiller artıq soyudur",
  CHANGEOVER_OVERLAP: "Mövsüm keçidi",
  PLUG_HEATERS: "Fərdi qızdırıcılar",
  HEATING_OVERRUN: "İsitmə artıqlığı",
  ONE_OFF: "Birdəfəlik",
  SPIKE: "Qısa pik",
};

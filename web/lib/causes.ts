import type { Cause, Episode } from "./types";

// Short, scannable titles for the cause classes of e360/classify.py. The long explanation stays in the detail view.
export const CAUSE_TITLE: Record<string, string> = {
  NONWORK_SETBACK: "Həftəsonu rejiminə keçmir",
  HOLIDAY_NOT_SETBACK: "Bayram günü tam işləyir",
  NIGHT_COOLING_ON: "Gecə soyutma işləyir",
  NIGHT_HEATING_ON: "Gecə isitmə işləyir",
  NIGHT_LEFT_ON: "Gecə avadanlıq açıq qalır",
  EARLY_START: "Sistemlər tez işə düşür",
  EVENING_OVERRUN: "Axşam gec sönür",
  ALLDAY_ON: "Sutka boyu dayanmadan işləyir",
  CHILLER_DEGRADATION: "Çillerin səmərəliliyi düşür",
  CHILLER_FAULT: "Çiller nasazlığı və ya setpoint",
  CHANGEOVER_OVERLAP: "İsitmə və soyutma üst-üstə düşür",
  PLUG_HEATERS: "Fərdi elektrik qızdırıcıları",
  HEATING_OVERRUN: "İsitmə artıq işləyir",
  ONE_OFF: "Birdəfəlik artım",
  SPIKE: "Qısa pik",
  BASELOAD_CREEP: "Baza yükü tədricən artır",
};

export function causeTitle(code: string) {
  return CAUSE_TITLE[code] ?? "Gözləniləndən artıq sərfiyyat";
}

/** Ranked causes; falls back to the single rule-based class with its confidence word. */
export function rankedCauses(e: Episode): Cause[] {
  if (e.causes?.length) return e.causes;
  const p = e.confidence === "yüksək" ? 0.8 : e.confidence === "orta" ? 0.6 : 0.4;
  return [{ code: e.cause_class, label_az: causeTitle(e.cause_class), p }];
}

// Fixed status colours (ch4nges rule): confirmed coral, check cyan, dismissed grey; each always with its word.
export const STATUS = {
  approved: { label: "Təsdiqlənib", tone: "coral" },
  needs_check: { label: "Yoxlama lazımdır", tone: "info" },
  rejected: { label: "Rədd edilib", tone: "muted" },
  pending: { label: "Baxılmayıb", tone: "neutral" },
} as const;

export type StatusKey = keyof typeof STATUS;

export function statusOf(e: Episode): StatusKey {
  return (e.decision?.status as StatusKey) ?? "pending";
}

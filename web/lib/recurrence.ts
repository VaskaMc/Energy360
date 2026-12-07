import type { Episode } from "./types";
import { isChronic } from "./series";

// How likely a finding is to cost money again next year if its root cause is not fixed.
// Settings and schedules persist until someone changes them; seasonal faults return with the season;
// wear gets worse until serviced; one-offs do not repeat. These are planning estimates, shown as such.
export type Recurrence = "high" | "medium" | "low";

const HIGH = new Set([
  "NONWORK_SETBACK",
  "HOLIDAY_NOT_SETBACK",
  "NIGHT_LEFT_ON",
  "NIGHT_COOLING_ON",
  "NIGHT_HEATING_ON",
  "EARLY_START",
  "EVENING_OVERRUN",
  "ALLDAY_ON",
  "CHILLER_DEGRADATION",
]);
const MEDIUM = new Set(["CHANGEOVER_OVERLAP", "HEATING_OVERRUN", "PLUG_HEATERS", "CHILLER_FAULT"]);

export const RECURRENCE_FACTOR: Record<Recurrence, number> = { high: 1, medium: 0.6, low: 0 };

export const RECURRENCE_LABEL: Record<Recurrence, { label: string; why: string }> = {
  high: { label: "yüksək", why: "qrafik/ayar və ya köhnəlmə: düzəldilənə qədər davam edir" },
  medium: { label: "orta", why: "mövsümi: hər il həmin mövsümdə qayıda bilər" },
  low: { label: "aşağı", why: "birdəfəlik hadisə" },
};

export function recurrence(e: Episode): Recurrence {
  if (isChronic(e) || HIGH.has(e.cause_class)) return "high";
  if (MEDIUM.has(e.cause_class)) return "medium";
  return "low";
}

/** Expected kWh next year if nothing is done. */
export function exposureKwh(e: Episode) {
  return e.excess_kwh * RECURRENCE_FACTOR[recurrence(e)];
}

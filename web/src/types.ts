export type Scenario = "low" | "base" | "high";

export interface SeriesPoint {
  date: string;
  actual: number;
  expected: number;
  flag: boolean;
}

export interface ProfilePoint {
  h: number;
  actual: number;
  expected: number;
  flag: boolean;
}

export interface Finding {
  id: string;
  no: number;
  kind: string;
  cls: string;
  start: string;
  end: string;
  part: string;
  kwh: number;
  hours: number;
  z: number;
  confidence: string;
  cause: string;
  equipment: string;
  action: string;
  evidence: string;
  fixability: number;
  detail: Record<string, unknown>;
  alarm_date: string | null;
  days_to_alarm: number;
  saved_kwh: Record<Scenario, number>;
  series: SeriesPoint[];
  peak_day: string;
  profile: ProfilePoint[];
}

export interface Summary {
  waste_kwh: number;
  waste_pct: number;
  waste_azn: number;
  saved_kwh: Record<Scenario, number>;
  saved_pct: Record<Scenario, number>;
  saved_azn: Record<Scenario, number>;
  tariff_azn_per_kwh: number;
  assumptions: { alarm: string; lag_days: Record<Scenario, number>; fixability: string; tariff: string };
}

export interface DailyRow {
  date: string;
  kwh: number;
  expected: number;
  temp: number;
  work: boolean;
}

export interface RunResult {
  run_id: string;
  source: string;
  meta: {
    name?: string;
    area_m2?: number;
    staff?: number;
    hours: number;
    days: number;
    start: string;
    end: string;
    total_kwh: number;
    work_days: number;
    nonwork_days: number;
  };
  issues: string[];
  model: {
    balance_heating_c: number;
    balance_cooling_c: number;
    changepoint_mae: number;
    ml_mae: number;
    ensemble_mae: number;
    clean_share: number;
  };
  summary: Summary;
  findings: Finding[];
  table: Record<string, string | number>[];
  daily: DailyRow[];
  heatmap: { dates: string[]; z: number[][] };
  equipment: { group: string; kwh: number; share: number }[];
  runtime_s: number;
  files: { xlsx: string; csv: string };
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  tools?: { name: string; input: unknown }[];
  mode?: "llm" | "offline";
}

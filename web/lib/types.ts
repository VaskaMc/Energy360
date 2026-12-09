export type Role = "engineer" | "operator" | "analyst" | "executive";

export interface Me {
  user_id: string;
  role: Role;
  building_ids: string[];
  demo_profiles: { user_id: string; role: Role; building_ids: string[] }[];
}

export interface Building {
  building_id: string;
  name: string;
  floors: number;
  rooms_per_floor: number;
  area: number;
  common_ratio: number;
  tariff: number;
  protected_rooms: number;
}

export interface AnalysisMeta {
  analysis_id: string;
  building_id: string;
  sha256: string;
  equipment_sha256?: string | null;
  model_version: string;
  created_at: string;
  episode_count: number;
  total_kwh: number;
  excess_kwh: number;
  /** the organizers' 2025 file that ships with the app ("Demo məlumatı") */
  sample?: boolean;
}

export interface Hour {
  timestamp: string;
  meter_observed: boolean;
  actual: number;
  baseline: number;
  temperature: number;
  occupancy: number;
  regime: string;
}

export interface Summary extends AnalysisMeta {
  equipment: { name: string; kwh: number }[];
  series: Hour[];
  issues: string[];
  building: Building;
  interventions: Intervention[];
  baseline_model?: string;
}

export interface Cause {
  code: string;
  label_az: string;
  p: number;
}

export interface Decision {
  status: "approved" | "rejected" | "needs_check";
  reason: string;
  note: string;
  version: number;
  user_id: string;
  timestamp: string;
}

/** A second, model-free estimate of a finding's kWh (backend/crosscheck.py). */
export interface CrossCheck {
  kwh: number;
  model_kwh: number;
  matched: number;
  hours: number;
  refs: number;
  cover: number;
  agree: boolean;
  supported_kwh: number;
  reason: "coverage" | "differ" | null;
  unobserved: boolean;
}

export interface Episode {
  crosscheck?: CrossCheck | null;
  row_no: number;
  ep_id: number;
  start_date: string;
  end_date: string;
  part_of_day: string;
  excess_kwh: number;
  cause: string;
  evidence: string;
  cause_class: string;
  causes?: Cause[];
  equipment_hint: string;
  action: string;
  confidence: string;
  signal_z: number;
  kind: string;
  monthly_kwh: Record<string, number>;
  reference_hour: Hour;
  peer_hours: Hour[];
  peer_count: number;
  comparison_method: string;
  decision: Decision | null;
  /** Plain words from the server (backend/plain.py): fixed templates filled with the engine's own values. */
  plain?: Plain;
}

export interface Plain {
  what: string;
  also: string | null;
  fact: string;
  pct: number | null;
  chart_title: string;
  steps: string[];
  who: string;
  proof: string[];
  confidence: string | null;
}

export interface EpisodeDetail extends Episode {
  decision_history: Decision[];
  explanation: { source: string; steps_az: string[]; text_az: string };
}

export interface Intervention {
  ep_id: number;
  version: number;
  route: "bms" | "site";
  equipment: string;
  notice: string;
  diagnosis: string;
  completion: string | null;
  action: string;
  measurement?: Record<string, unknown>;
  timestamp: string;
}

export interface SimResult {
  annual_kwh_per_building: number;
  gross_azn: number;
  fee_azn: number;
  integration_azn: number;
  first_year_net_azn: number;
  recurring_net_azn: number;
  breakdown_kwh?: { episodes: number; lighting: number; ventilation: number; recurring: number; rebound: number };
}

export type EwStatus = "alarm" | "warmup" | "unseen_weather" | "missed";
export interface EwCheck {
  alerted: number;
  within_1d: number;
  within_3d: number;
  within_7d: number;
  median_lead_days: number;
  false_alarms_per_year: number;
  avoidable_share: number;
}
export interface EarlyWarning {
  method: string;
  causal?: boolean;
  warmup_days?: number;
  false_alarms_per_year?: number;
  total_avoidable_azn?: number;
  avoidable_share?: number;
  validation?: {
    synthetic?: { years: number; anomalies: number; honest: EwCheck };
    bdg2?: { buildings: number; anomalies: number; honest: EwCheck };
  };
  items: {
    status?: EwStatus;
    ep_id: number;
    start: string;
    end: string;
    alarm_at: string | null;
    lead_days: number | null;
    duration_days: number;
    excess_kwh: number;
    kwh_after_alarm: number;
    avoidable_kwh: number;
    avoidable_azn: number;
  }[];
}

export interface Trajectory {
  items: {
    ep_id: number;
    slope_kwh_per_day: number;
    r2: number;
    days_to_threshold: number | null;
    next_30d_kwh: number;
    next_30d_azn: number;
    projection: { date: string; excess_kwh: number }[];
  }[];
}

export interface Forecast {
  from: string;
  to: string;
  weather_source: "open-meteo" | "climatology";
  daily: { date: string; expected_kwh: number; p10: number; p90: number; if_unfixed_kwh: number }[];
  total: { expected_kwh: number; expected_azn: number; unfixed_extra_kwh: number; unfixed_extra_azn: number };
  backtest: { mape_daily: number; cv_rmse_hourly: number; nmbe: number; window: { train: string; test: string; test_days: number } };
}

export interface ModelEntry {
  model_id: string;
  name: string;
  kind: "builtin" | "onnx" | "endpoint" | "csv";
  cv_rmse: number;
  nmbe: number;
  mae: number;
  r2: number;
  n_hours: number;
  active: boolean;
  created_at: string;
}

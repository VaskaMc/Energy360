// Portfolio types: GET /api/portfolio (backend/portfolio.py) and the static scale test
// public/portfolio/bdg2.json (written by ml/portfolio.py).

export interface PortfolioAnalysed {
  building_id: string;
  name: string;
  status: "analysed";
  rank: number;
  analysis_id: string;
  created_at: string;
  model_version: string;
  period: { start: string; end: string };
  hours: number;
  total_kwh: number;
  findings: number;
  excess_kwh: number;
  excess_pct: number | null;
  tariff: number;
  azn: number;
  azn_year: number;
  annualised: boolean;
  open: { findings: number; kwh: number; azn_year: number };
  decisions: { pending: number; approved: number; needs_check: number; rejected: number; fixed: number };
  top_cause: { code: string; kwh: number; share: number | null } | null;
  first_finding: {
    ep_id: number;
    cause_class: string;
    part_of_day: string;
    start_date: string;
    end_date: string;
    excess_kwh: number;
    azn_year: number;
  } | null;
  parts: Record<string, number>;
  overlapping_rows: number;
  simulator: boolean;
}

export interface PortfolioEmpty {
  building_id: string;
  name: string;
  status: "no_analysis";
  tariff: number;
}

export type PortfolioItem = PortfolioAnalysed | PortfolioEmpty;

export interface Portfolio {
  items: PortfolioItem[];
  totals: {
    buildings: number;
    analysed: number;
    without_analysis: number;
    hours: number;
    total_kwh: number;
    findings: number;
    excess_kwh: number;
    excess_pct: number | null;
    azn_year: number;
    open_findings: number;
    open_kwh: number;
    open_azn_year: number;
  };
}

/** One BDG2 building. pct and x count each hour once; xr is the plain sum of table rows. */
export interface ScaleBuilding {
  id: string;
  site: string;
  cc: string;
  use: string;
  sub: string;
  sqm: number | null;
  year: number;
  hours: number;
  kwh: number;
  n: number;
  x: number;
  xr: number;
  pct: number;
  causes: [string, number, number][];
  parts: Record<string, [number, number]>;
  top: [string, string, string, string, number] | null;
  secs: number;
}

type Quant = { p0: number; p10: number; p25: number; p50: number; p75: number; p90: number; p100: number; mean: number };

export interface Scale {
  generated: string;
  source: { name: string; cite: string; url: string; license: string; selection: string };
  notes: string[];
  validation: {
    source: string;
    buildings: number;
    years: number;
    anomalies: number;
    recall: number;
    any_part_recall: number;
    kwh30_of_all: number;
    kwh30_of_found: number;
    false_rows_per_year: number;
    cause_top1: number;
    synthetic_recall: number;
    synthetic_anomalies: number;
  };
  summary: {
    buildings: number;
    failed: number;
    sites: number;
    countries: Record<string, number>;
    uses: Record<string, number>;
    meter_hours: number;
    total_kwh: number;
    excess_kwh: number;
    excess_kwh_rows: number;
    excess_pct_of_use: number;
    findings: number;
    findings_per_building: Quant;
    zero_findings: number;
    excess_pct: Quant;
    hist: { lo: number; hi: number | null; n: number }[];
    hist_width: number;
    secs: { median: number; p90: number; min: number; max: number; cpu_total: number };
    wall_s: number;
    procs: number;
    machine: string;
    causes: { code: string; n: number; kwh: number; buildings: number }[];
    parts: { part: string; n: number; kwh: number; buildings: number }[];
  };
  buildings: ScaleBuilding[];
}

export const SCALE_URL = "/portfolio/bdg2.json";

// Where the validated numbers are explained in full (team repo).

export const COUNTRY: Record<string, string> = { US: "ABŞ", GB: "Böyük Britaniya", IE: "İrlandiya" };
export const USE: Record<string, string> = { Office: "Ofis", Education: "Təhsil" };
export const PARTS = ["gecə", "səhər tezdən", "iş saatları", "axşam", "bütün gün", "qeyri-iş günü"];

/** "Bear_education_Destiny" → "Destiny" (BDG2 ids are site_use_name). */
export function shortName(id: string) {
  const p = id.split("_");
  return p.length >= 3 ? p.slice(2).join(" ") : id;
}

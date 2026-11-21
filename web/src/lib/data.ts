// Loading the published data files. Every file carries a schema_version; the
// site refuses a version it does not know rather than showing wrong numbers.

export const SCHEMA_VERSION = 1;
export const DATA = "./data";
export const API_URL: string = import.meta.env.VITE_API_URL ?? "";

export type ForecastKey = "aifs" | "ifs" | "meps" | "corrected";

export interface ForecastScore {
  n: number;
  rmse: number | null;
  bias: number | null;
  within2: number | null;
  closest: number | null;
  too_few: boolean;
}

export interface Index {
  schema_version: number;
  first_day: string;
  latest_day: string;
  day_files: string[];
  provisional: string[];
  model_change: string;
  corrected_from: string | null;
}

export interface Layer {
  error: (number | null)[];
  speed: (number | null)[];
  dir: (number | null)[];
}

export interface DayFile {
  schema_version: number;
  day: string;
  provisional: boolean;
  satellites: string[];
  headline: {
    lead_day: number;
    forecasts: Partial<Record<ForecastKey, ForecastScore>>;
    ranking: ForecastKey[];
    n_obs: number;
    few_obs: boolean;
  };
  cells: {
    lat: number[];
    lon: number[];
    n: number[];
    t0: string[];
    t1: string[];
    sat_speed: (number | null)[];
    sat_dir: number[];
    closest: (ForecastKey | null)[];
  };
  layers: Record<string, Layer>;
  density: { bin_ms: number; max_ms: number; lead_day: number; counts: Record<string, number[][]> };
  worst_regions: Record<string, { region: string; rmse: number; n: number }[]>;
}

export interface TableRow {
  forecast: ForecastKey;
  n: number;
  n_days: number;
  too_few: boolean;
  rmse: number | null;
  rmse_lo: number | null;
  rmse_hi: number | null;
  bias: number | null;
  bias_lo: number | null;
  bias_hi: number | null;
  within2: number | null;
  closest: number | null;
  skill_vs_physics_pct: number | null;
  skill_lo: number | null;
  skill_hi: number | null;
  clear: boolean;
}

export interface Series {
  day: string[];
  forecasts: Partial<Record<ForecastKey, { rmse: (number | null)[]; bias: (number | null)[]; n: number[] }>>;
}

export interface SpreadSeries {
  day: string[];
  forecasts: Record<string, { spread: (number | null)[]; error: (number | null)[]; n: number[] }>;
}

export interface EnsembleRow {
  forecast: string;
  lead_day: number;
  n: number;
  n_days: number;
  too_few: boolean;
  crps: number | null;
  crps_lo: number | null;
  crps_hi: number | null;
  spread?: number | null;
  ens_mean_rmse?: number | null;
  spread_error_ratio?: number | null;
  median_rmse?: number | null;
  coverage50?: number | null;
  coverage80?: number | null;
  coverage95?: number | null;
}

export interface Window {
  start: string;
  end: string;
  table: TableRow[];
  grid: (TableRow & { lead_day: number; region: string; obs_set: string })[];
  wind_classes: (TableRow & { class_basis: string; wind_class: number })[];
  ensemble: EnsembleRow[];
  corrected: EnsembleRow[];
  rank_histograms: Record<string, { counts: number[]; n: number }>;
}

export interface Scorecard {
  schema_version: number;
  first_day: string;
  latest_day: string;
  model_change: string;
  corrected_from: string | null;
  series: Record<"lead_1" | "lead_2" | "lead_3", Series>;
  spread: SpreadSeries;
  windows: Record<"30" | "90" | "all", Window>;
}

export interface Next3Area {
  key: string;
  name: string;
  kind: string;
  source: string;
  center: [number, number];
  n_cells: number;
  aifs: (number | null)[];
  ifs: (number | null)[];
  [q: string]: unknown;
}

export interface Next3 {
  schema_version: number;
  run: string;
  model: string;
  times: string[];
  levels: number[];
  areas: Next3Area[];
}

export interface Source {
  key: string;
  label: string;
  newest: string | null;
  received: string | null;
  limit_hours: number;
  why: string;
  status: string;
}

export interface RunRecord {
  started: string;
  ended: string;
  seconds: number;
  status: string;
}

export interface Alert {
  key: string;
  message: string;
  action: string;
  opened: string;
  last_seen: string;
  cleared?: string;
}

export interface Status {
  schema_version: number;
  last_run: RunRecord | null;
  sources: Source[];
  runs: RunRecord[];
  open_alerts: Alert[];
  incidents: Alert[];
  quality: { checked: number; errors: number; warnings: number; problems: { product: string; key: string; check: string; detail: string }[] };
  delivery: { source: string; data_time: string; stored: string; hours: number; bytes: number }[];
}

export interface Bulletin {
  schema_version: number;
  day: string;
  text: string;
  source: "language model" | "template";
  model: string;
}

export class DataError extends Error {}

const cache = new Map<string, Promise<unknown>>();

export function load<T>(path: string): Promise<T> {
  if (!cache.has(path)) {
    const p = fetch(`${DATA}/${path}`, { cache: "no-cache" }).then(async (r) => {
      if (r.status === 404) throw new DataError("missing");
      if (!r.ok) throw new DataError(`HTTP ${r.status}`);
      const body = await r.json();
      if (typeof body === "object" && body && "schema_version" in body && body.schema_version !== SCHEMA_VERSION) {
        throw new DataError("This page needs a newer version of the data files. Please reload.");
      }
      return body;
    });
    p.catch(() => cache.delete(path));
    cache.set(path, p);
  }
  return cache.get(path) as Promise<T>;
}

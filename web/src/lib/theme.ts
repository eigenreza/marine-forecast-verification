import { AMP, BALANCE, SPEED } from "./cmocean";
import type { ForecastKey } from "./data";

// Fixed model colors (Okabe-Ito), the same on every page.
export const MODEL_COLOR: Record<ForecastKey, string> = {
  aifs: "#0072B2",
  ifs: "#D55E00",
  meps: "#009E73",
  corrected: "#1C1C1A",
};
export const ENSEMBLE_COLOR: Record<string, string> = { aifs_ens: "#0072B2", ifs_ens: "#D55E00" };

export const SHORT: Record<ForecastKey, string> = {
  aifs: "AI",
  ifs: "Physics",
  meps: "Regional",
  corrected: "Corrected",
};
export const LONG: Record<ForecastKey, string> = {
  aifs: "AI forecast",
  ifs: "Physics forecast",
  meps: "Regional forecast",
  corrected: "Corrected forecast",
};
export const SOURCE: Record<ForecastKey, string> = {
  aifs: "ECMWF AIFS",
  ifs: "ECMWF IFS",
  meps: "MET Norway MEPS",
  corrected: "this site's model",
};
export const ENSEMBLE_LABEL: Record<string, string> = {
  aifs_ens: "AI ensemble",
  ifs_ens: "Physics ensemble",
  corrected: "Corrected",
};
export const REGION_LABEL: Record<string, string> = {
  all: "All regions",
  north_sea: "North Sea",
  norwegian_sea: "Norwegian Sea",
  skagerrak: "Skagerrak",
  coastal_waters: "Coastal waters",
};

function hex(c: string): [number, number, number] {
  return [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16)) as [number, number, number];
}

function ramp(stops: readonly string[], t: number): string {
  const x = Math.min(1, Math.max(0, t)) * (stops.length - 1);
  const i = Math.min(stops.length - 2, Math.floor(x));
  const f = x - i;
  const a = hex(stops[i]);
  const b = hex(stops[i + 1]);
  const m = a.map((v, k) => Math.round(v + (b[k] - v) * f));
  return `rgb(${m[0]},${m[1]},${m[2]})`;
}

/** Diverging map for errors, white at zero, symmetric limits. */
export function errorColor(v: number, limit: number): string {
  return ramp(BALANCE, 0.5 + v / (2 * limit));
}
export function speedColor(v: number, max: number): string {
  return ramp(SPEED, v / max);
}
export function spreadColor(v: number, max: number): string {
  return ramp(AMP, v / max);
}
export const BALANCE_STOPS = BALANCE;

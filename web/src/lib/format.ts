// Units and dates: m/s everywhere (knots in parentheses where a single value is
// read in words), UTC always labeled, dates written "Thu 19 Nov 2026".

const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function parseDay(iso: string): Date {
  return new Date(`${iso.slice(0, 10)}T00:00:00Z`);
}

export function fmtDay(iso: string, withYear = true): string {
  const d = parseDay(iso);
  const s = `${DAYS[d.getUTCDay()]} ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`;
  return withYear ? `${s} ${d.getUTCFullYear()}` : s;
}

export function fmtTime(iso: string): string {
  const d = new Date(iso.endsWith("Z") ? iso : `${iso}Z`);
  return `${String(d.getUTCHours()).padStart(2, "0")}:${String(d.getUTCMinutes()).padStart(2, "0")} UTC`;
}

export function shiftDay(iso: string, days: number): string {
  const d = parseDay(iso);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

export function ms(v: number | null | undefined, digits = 1): string {
  return v == null ? "n/a" : `${v.toFixed(digits)} m/s`;
}

export function knots(v: number): number {
  return Math.round(v * 1.943844);
}

export function msKnots(v: number): string {
  return `${Math.round(v)} m/s (${knots(v)} knots)`;
}

export function outOf100(share: number | null): string {
  return share == null ? "n/a" : `${Math.round(share * 100)} of 100`;
}

export function count(n: number): string {
  return n.toLocaleString("en-US");
}

export function hoursAgo(iso: string, now = Date.now()): number {
  return (now - new Date(iso).getTime()) / 3.6e6;
}

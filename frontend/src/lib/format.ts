import type { HeatLayer, Level } from "../types";

export const LEVEL_LABELS = ["Low", "Moderate", "High", "Severe", "No Travel"] as const;
export const LEVEL_KEYS = ["low", "moderate", "high", "severe", "no_travel"] as const;
export const LEVEL_COLORS = ["#16a34a", "#eab308", "#f97316", "#dc2626", "#581c87"] as const;
export const UNKNOWN_COLOR = "#94a3b8";
export const ROUTE_COLORS: Record<string, string> = { r0: "#2563eb", r1: "#0d9488", r2: "#c026d3" };

export const levelColor = (l: Level | null | undefined) => (l == null ? UNKNOWN_COLOR : LEVEL_COLORS[l]);

export function fmtDuration(seconds: number): string {
  const m = Math.round(seconds / 60);
  const d = Math.floor(m / 1440);
  const h = Math.floor((m % 1440) / 60);
  const mm = m % 60;
  if (d) return `${d}d ${h}h ${mm}m`;
  if (h) return `${h}h ${mm.toString().padStart(2, "0")}m`;
  return `${mm} min`;
}

const dtf = new Intl.DateTimeFormat(undefined, { weekday: "short", hour: "numeric", minute: "2-digit" });
const dtfLong = new Intl.DateTimeFormat(undefined, {
  weekday: "short",
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
  timeZoneName: "short",
});
export const fmtTime = (iso: string | number | Date) => dtf.format(new Date(iso));
export const fmtTimeLong = (iso: string | number | Date) => dtfLong.format(new Date(iso));
export const fmtMiles = (mi: number) => `${mi.toLocaleString(undefined, { maximumFractionDigits: mi < 10 ? 1 : 0 })} mi`;

/** Rule-table band edges (moderate, high, severe, no-travel) per raw layer. */
export const BAND_EDGES: Record<Exclude<HeatLayer, "risk">, [number, number, number, number]> = {
  wind: [25, 35, 45, 55],
  rain: [0.1, 0.25, 0.5, 1.0],
  snow: [0.5, 1.0, 2.0, 3.0],
};

export const LAYER_META: Record<HeatLayer, { label: string; unit: string; ticks: string[] }> = {
  risk: { label: "Risk (load-adjusted)", unit: "", ticks: [...LEVEL_LABELS] },
  wind: { label: "Wind", unit: "mph", ticks: ["<25", "25", "35", "45", "≥55"] },
  rain: { label: "Rain", unit: "in/hr", ticks: ["<0.1", "0.1", "0.25", "0.5", ">1"] },
  snow: { label: "Snow", unit: "in/hr", ticks: ["<0.5", "0.5", "1", "2", ">3"] },
};

/** Same interpolation as the backend's continuous_score, for single layers. */
export function bandScore(value: number, edges: [number, number, number, number], strictTop: boolean): number {
  const [m, h, s, n] = edges;
  if (strictTop ? value > n : value >= n) return 4;
  const bands: [number, number][] = [
    [0, m],
    [m, h],
    [h, s],
    [s, n],
  ];
  for (let i = 3; i >= 0; i--) {
    const [lo, hi] = bands[i];
    if (value >= lo || i === 0) return i + Math.min(0.999, Math.max(0, (value - lo) / (hi - lo)));
  }
  return 0;
}

function hexToRgb(hex: string): [number, number, number] {
  const n = parseInt(hex.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}
const RGB = LEVEL_COLORS.map(hexToRgb);

/** Continuous 0–4 score → RGBA. Calm weather is nearly transparent so the base map stays readable. */
export function scoreToRgba(score: number): [number, number, number, number] {
  if (score < 0) return [148, 163, 184, 60];
  const s = Math.min(4, score);
  const i = Math.min(3, Math.floor(s));
  const f = s - i;
  const a = RGB[i];
  const b = RGB[i + 1];
  const alpha = Math.round(255 * Math.min(0.78, 0.16 + s * 0.17));
  return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f, alpha];
}

/** WMO weather code → short text. */
export function weatherText(code: number): string {
  if (code === 0) return "Clear";
  if (code <= 3) return "Cloudy";
  if (code <= 48) return "Fog";
  if (code <= 57) return "Drizzle";
  if (code <= 67) return "Rain";
  if (code <= 77) return "Snow";
  if (code <= 82) return "Showers";
  if (code <= 86) return "Snow showers";
  return "Thunderstorm";
}

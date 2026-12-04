import type { FormEvent } from "react";
import type { Place } from "../types";
import { PlaceInput } from "./PlaceInput";

export interface FormState {
  origin: Place | string;
  destination: Place | string;
  departureLocal: string; // yyyy-MM-ddTHH:mm in the browser's zone
  load: string;
  interval: 10 | 25 | 50;
}

const EXAMPLES: { label: string; origin: Place; destination: Place }[] = [
  {
    label: "Chicago → Denver",
    origin: { label: "Chicago, Illinois, US", lat: 41.8781, lng: -87.6298 },
    destination: { label: "Denver, Colorado, US", lat: 39.7392, lng: -104.9903 },
  },
  {
    label: "Dallas → Atlanta",
    origin: { label: "Dallas, Texas, US", lat: 32.7767, lng: -96.797 },
    destination: { label: "Atlanta, Georgia, US", lat: 33.749, lng: -84.388 },
  },
  {
    label: "Seattle → Salt Lake City",
    origin: { label: "Seattle, Washington, US", lat: 47.6062, lng: -122.3321 },
    destination: { label: "Salt Lake City, Utah, US", lat: 40.7608, lng: -111.891 },
  },
];

export function defaultDeparture(): string {
  const d = new Date(Date.now() + 15 * 60_000);
  d.setMinutes(Math.ceil(d.getMinutes() / 15) * 15, 0, 0);
  const pad = (n: number) => n.toString().padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

interface Props {
  value: FormState;
  onChange: (v: FormState) => void;
  onSubmit: (v: FormState) => void;
  loading: boolean;
  fieldErrors: Record<string, string>;
}

export function TripForm({ value, onChange, onSubmit, loading, fieldErrors }: Props) {
  const set = <K extends keyof FormState>(k: K, v: FormState[K]) => onChange({ ...value, [k]: v });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    onSubmit(value);
  };
  const loadNum = Number(value.load);

  return (
    <form className="trip-form" onSubmit={submit} noValidate>
      <PlaceInput label="Origin" value={value.origin} onChange={(v) => set("origin", v)} placeholder="City, state or lat,lng" error={fieldErrors.origin} />
      <button
        type="button"
        className="swap"
        title="Swap origin and destination"
        aria-label="Swap origin and destination"
        onClick={() => onChange({ ...value, origin: value.destination, destination: value.origin })}
      >
        ⇅
      </button>
      <PlaceInput label="Destination" value={value.destination} onChange={(v) => set("destination", v)} placeholder="City, state or lat,lng" error={fieldErrors.destination} />

      <div className="row">
        <div className="field">
          <label htmlFor="dep">Departure</label>
          <input id="dep" type="datetime-local" value={value.departureLocal} onChange={(e) => set("departureLocal", e.target.value)} aria-invalid={!!fieldErrors.departure} />
          {fieldErrors.departure && <p className="field-error">{fieldErrors.departure}</p>}
        </div>
        <div className="field">
          <label htmlFor="load">Load weight (lb)</label>
          <input id="load" type="number" inputMode="numeric" min={1} max={150000} step={500} value={value.load} onChange={(e) => set("load", e.target.value)} aria-invalid={!!fieldErrors.load_weight_lb} />
          {fieldErrors.load_weight_lb ? (
            <p className="field-error">{fieldErrors.load_weight_lb}</p>
          ) : (
            <p className="hint">
              {loadNum > 40000 ? "Heavy: 35+ mph wind → Severe, 45+ → No Travel" : loadNum > 30000 ? "45+ mph wind → No Travel" : "Standard wind thresholds"}
            </p>
          )}
        </div>
      </div>

      <div className="field">
        <span className="label">Weather checkpoint every</span>
        <div className="segmented" role="radiogroup" aria-label="Checkpoint interval">
          {([10, 25, 50] as const).map((n) => (
            <button
              key={n}
              type="button"
              role="radio"
              aria-checked={value.interval === n}
              className={value.interval === n ? "on" : ""}
              onClick={() => {
                const next = { ...value, interval: n };
                onChange(next);
              }}
            >
              {n} mi
            </button>
          ))}
        </div>
      </div>

      <button className="primary" type="submit" disabled={loading}>
        {loading ? (
          <>
            <span className="spinner" aria-hidden /> Planning routes…
          </>
        ) : (
          "Find safest route"
        )}
      </button>

      <div className="examples">
        <span>Try:</span>
        {EXAMPLES.map((ex) => (
          <button key={ex.label} type="button" className="link" onClick={() => onChange({ ...value, origin: ex.origin, destination: ex.destination })}>
            {ex.label}
          </button>
        ))}
      </div>
    </form>
  );
}

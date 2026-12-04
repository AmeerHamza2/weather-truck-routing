import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, api } from "./api";
import { CheckpointList } from "./components/CheckpointList";
import { MapView } from "./components/MapView";
import { RouteCards } from "./components/RouteCards";
import { TimeSlider } from "./components/TimeSlider";
import { TripForm, defaultDeparture, type FormState } from "./components/TripForm";
import { LEVEL_COLORS, ROUTE_COLORS, fmtDuration, fmtTimeLong } from "./lib/format";
import type { HeatLayer, Heatmap, Plan } from "./types";

const MAX_HEAT_POINTS = 600;

function validate(f: FormState): Record<string, string> {
  const e: Record<string, string> = {};
  const empty = (v: FormState["origin"]) => (typeof v === "string" ? v.trim().length < 2 : false);
  if (empty(f.origin)) e.origin = "Enter an origin.";
  if (empty(f.destination)) e.destination = "Enter a destination.";
  const load = Number(f.load);
  if (!f.load || !Number.isFinite(load) || load <= 0) e.load_weight_lb = "Enter a load weight above 0 lb.";
  else if (load > 150000) e.load_weight_lb = "Max 150,000 lb.";
  const dep = new Date(f.departureLocal);
  if (Number.isNaN(dep.getTime())) e.departure = "Pick a departure time.";
  else if (dep.getTime() < Date.now() - 3600_000) e.departure = "Departure can't be in the past.";
  else if (dep.getTime() > Date.now() + 14 * 86400_000) e.departure = "Must be within 14 days (forecast limit).";
  return e;
}

function thin<T>(arr: T[], max: number): T[] {
  if (arr.length <= max) return arr;
  const step = arr.length / max;
  const out: T[] = [];
  for (let i = 0; i < max; i++) out.push(arr[Math.floor(i * step)]);
  out.push(arr[arr.length - 1]);
  return out;
}

export default function App() {
  const [form, setForm] = useState<FormState>({
    origin: "",
    destination: "",
    departureLocal: defaultDeparture(),
    load: "40000",
    interval: 25,
  });
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [plan, setPlan] = useState<Plan | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState("r0");
  const [focusedIdx, setFocusedIdx] = useState<number | null>(null);

  const [heatmap, setHeatmap] = useState<Heatmap | null>(null);
  const [heatLoading, setHeatLoading] = useState(false);
  const [heatError, setHeatError] = useState<string | null>(null);
  const [hour, setHour] = useState(0);
  const [layer, setLayer] = useState<HeatLayer>("risk");
  const [showHeat, setShowHeat] = useState(true);
  const [playing, setPlaying] = useState(false);

  const planCtrl = useRef<AbortController | null>(null);
  const heatCtrl = useRef<AbortController | null>(null);

  const loadHeatmap = useCallback(async (p: Plan) => {
    heatCtrl.current?.abort();
    const ctrl = new AbortController();
    heatCtrl.current = ctrl;
    setHeatLoading(true);
    setHeatError(null);
    try {
      const paths = p.routes.map((r) => thin(r.path, MAX_HEAT_POINTS).map((pt) => [pt[0], pt[1]] as [number, number]));
      const hm = await api.heatmap(paths, p.departure, p.load_lb, ctrl.signal);
      setHeatmap(hm);
    } catch (e) {
      if ((e as Error).name !== "AbortError") setHeatError((e as Error).message);
    } finally {
      if (heatCtrl.current === ctrl) setHeatLoading(false);
    }
  }, []);

  const submit = useCallback(
    async (f: FormState) => {
      const errs = validate(f);
      setFieldErrors(errs);
      if (Object.keys(errs).length) return;
      planCtrl.current?.abort();
      const ctrl = new AbortController();
      planCtrl.current = ctrl;
      setLoading(true);
      setError(null);
      setPlaying(false);
      try {
        const p = await api.plan(
          {
            origin: f.origin,
            destination: f.destination,
            departure: new Date(f.departureLocal).toISOString(),
            load_weight_lb: Number(f.load),
            interval_mi: f.interval,
          },
          ctrl.signal,
        );
        setPlan(p);
        setSelected(p.recommendation.route_id);
        setFocusedIdx(null);
        setHour(0);
        setHeatmap(null);
        // Resolved places replace free text so a re-plan skips geocoding.
        setForm((cur) => ({ ...cur, origin: p.origin, destination: p.destination }));
        loadHeatmap(p);
      } catch (e) {
        if ((e as Error).name === "AbortError") return;
        if (e instanceof ApiError && e.details) {
          const fe: Record<string, string> = {};
          for (const [k, v] of Object.entries(e.details)) fe[k] = Array.isArray(v) ? v.join(" ") : String(v);
          setFieldErrors(fe);
        }
        setError((e as Error).message);
      } finally {
        if (planCtrl.current === ctrl) setLoading(false);
      }
    },
    [loadHeatmap],
  );

  // Changing the checkpoint interval re-plans immediately (routes/weather are cached server-side).
  const lastInterval = useRef(form.interval);
  useEffect(() => {
    if (plan && form.interval !== lastInterval.current) submit(form);
    lastInterval.current = form.interval;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [form.interval]);

  const route = plan?.routes.find((r) => r.id === selected) ?? null;
  const focused = route && focusedIdx != null ? route.checkpoints[focusedIdx] ?? null : null;
  const sliderTimeMs = heatmap ? new Date(heatmap.start).getTime() + hour * 3600_000 : null;
  const onSelect = useCallback((id: string) => {
    setSelected(id);
    setFocusedIdx(null);
  }, []);
  const rec = plan?.recommendation;
  const recRoute = useMemo(() => plan?.routes.find((r) => r.id === rec?.route_id), [plan, rec]);

  return (
    <div className="app">
      <aside className="sidebar">
        <header className="brand">
          <div className="logo" aria-hidden>
            🚚
          </div>
          <div>
            <h1>Weather-Aware Truck Routing</h1>
            <p>Three routes, scored by forecast weather at your truck's ETA and load.</p>
          </div>
        </header>

        <TripForm value={form} onChange={setForm} onSubmit={submit} loading={loading} fieldErrors={fieldErrors} />

        {error && (
          <div className="alert error" role="alert">
            {error}
          </div>
        )}

        {plan && rec && recRoute && (
          <section className="results" aria-live="polite">
            {plan.warnings.map((w) => (
              <div key={w} className="alert warn">
                {w}
              </div>
            ))}

            <div className="rec-box" style={{ ["--route" as string]: ROUTE_COLORS[recRoute.id] }}>
              <div className="rec-title">
                ★ Recommended: <b>{recRoute.name}</b>
              </div>
              <p>{rec.headline}</p>
              <ul>
                {rec.comparisons.map((c) => (
                  <li key={c.route_id}>{c.text}</li>
                ))}
              </ul>
              <details>
                <summary>How routes are ranked</summary>
                <ol>
                  <li>Fewest No-Travel miles (never acceptable)</li>
                  <li>Fewest Severe miles</li>
                  <li>Fewest High miles</li>
                  <li>Lowest average risk (mileage-weighted, 0 = Low … 4 = No Travel)</li>
                  <li>Shortest total travel time</li>
                </ol>
              </details>
            </div>

            <RouteCards plan={plan} selected={selected} onSelect={onSelect} />

            {route && (
              <div className="route-detail">
                <h2>
                  <span className="dot" style={{ background: ROUTE_COLORS[route.id] }} /> {route.name} · checkpoints every {plan.interval_mi} mi
                </h2>
                <div className="kv">
                  <span>Departs</span>
                  <b>{fmtTimeLong(plan.departure)}</b>
                  <span>Arrives</span>
                  <b>{fmtTimeLong(route.timing.arrival)}</b>
                  <span>Driving</span>
                  <b>
                    {fmtDuration(route.timing.truck_drive_s)}
                    {(route.timing.hos.breaks_30m > 0 || route.timing.hos.rests_10h > 0) &&
                      ` + ${route.timing.hos.breaks_30m}× 30-min break, ${route.timing.hos.rests_10h}× 10-h rest (HOS)`}
                  </b>
                  <span>Main roads</span>
                  <b>{route.roads.map((r) => `${r.name} (${Math.round(r.miles)} mi)`).join(", ") || "–"}</b>
                </div>
                <CheckpointList route={route} focused={focusedIdx} onFocus={setFocusedIdx} />
              </div>
            )}

            <footer className="assumptions">
              Truck speed capped at {String(plan.assumptions.truck_max_speed_mph)} mph
              {plan.assumptions.hos_breaks ? ", FMCSA HOS breaks applied" : ""}. Risk uses {String(plan.assumptions.wind_metric)}; {String(plan.assumptions.segment_rule)}.
              <span className="timing"> Planned in {plan.timings.total_ms} ms.</span>
            </footer>
          </section>
        )}

        {!plan && !loading && (
          <section className="empty">
            <h2>How it works</h2>
            <ol>
              <li>We fetch three distinct driving routes.</li>
              <li>Each route is sampled every 10/25/50 mi; we estimate when your truck reaches each point.</li>
              <li>The hourly forecast <em>for that point at that time</em> is scored with the wind/rain/snow and load rules.</li>
              <li>The route with the least Severe → High exposure wins; time breaks ties.</li>
            </ol>
            <div className="legend-inline">
              {["Low", "Moderate", "High", "Severe", "No Travel"].map((l, i) => (
                <span key={l}>
                  <i style={{ background: LEVEL_COLORS[i] }} />
                  {l}
                </span>
              ))}
            </div>
          </section>
        )}
      </aside>

      <main className="map-wrap">
        <MapView
          plan={plan}
          selected={selected}
          onSelect={onSelect}
          focused={focused}
          heatmap={heatmap}
          heatLayer={layer}
          showHeat={showHeat}
          hour={hour}
          sliderTimeMs={sliderTimeMs}
        />
        {plan && (
          <TimeSlider
            heatmap={heatmap}
            loading={heatLoading}
            error={heatError}
            hour={hour}
            onHour={setHour}
            layer={layer}
            onLayer={setLayer}
            show={showHeat}
            onShow={setShowHeat}
            playing={playing}
            onPlaying={setPlaying}
          />
        )}
        {loading && (
          <div className="map-loading" role="status">
            <span className="spinner" /> Fetching routes & forecasts…
          </div>
        )}
      </main>
    </div>
  );
}

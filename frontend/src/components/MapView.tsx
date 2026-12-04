import L from "leaflet";
import { memo, useEffect, useMemo } from "react";
import { CircleMarker, MapContainer, Marker, Polyline, TileLayer, Tooltip, useMap } from "react-leaflet";
import type { Checkpoint, HeatLayer, Heatmap, Plan, RouteOption } from "../types";
import { LEVEL_COLORS, ROUTE_COLORS, UNKNOWN_COLOR, fmtDuration, fmtMiles, fmtTimeLong, levelColor, weatherText } from "../lib/format";
import { HeatmapLayer } from "./HeatmapLayer";

const canvasRenderer = L.canvas({ padding: 0.5, tolerance: 6 });

const pinIcon = (letter: string, color: string) =>
  L.divIcon({
    className: "pin",
    html: `<span style="background:${color}">${letter}</span>`,
    iconSize: [26, 26],
    iconAnchor: [13, 13],
  });

const ORIGIN_ICON = pinIcon("O", "#0f172a");
const DEST_ICON = pinIcon("D", "#0f172a");
const truckIconCache = new Map<string, L.DivIcon>();
const truckIcon = (color: string, label: string) => {
  const key = color + label;
  if (!truckIconCache.has(key)) truckIconCache.set(key, makeTruckIcon(color, label));
  return truckIconCache.get(key)!;
};
const makeTruckIcon = (color: string, label: string) =>
  L.divIcon({
    className: "truck",
    html: `<span style="border-color:${color}">🚚<em style="background:${color}">${label}</em></span>`,
    iconSize: [30, 30],
    iconAnchor: [15, 15],
  });

function FitToPlan({ plan }: { plan: Plan | null }) {
  const map = useMap();
  useEffect(() => {
    if (!plan) return;
    const pts = plan.routes.flatMap((r) => r.path.map((p) => [p[0], p[1]] as [number, number]));
    if (pts.length) map.fitBounds(L.latLngBounds(pts), { padding: [40, 40], maxZoom: 11 });
  }, [plan, map]);
  return null;
}

function FlyTo({ target }: { target: Checkpoint | null }) {
  const map = useMap();
  useEffect(() => {
    if (target) map.flyTo([target.lat, target.lng], Math.max(map.getZoom(), 8), { duration: 0.6 });
  }, [target, map]);
  return null;
}

function CheckpointTip({ cp, route }: { cp: Checkpoint; route: RouteOption }) {
  const w = cp.weather;
  return (
    <div className="cp-tip">
      <div className="cp-tip-head">
        <b>{route.name}</b> · mile {cp.mile.toFixed(0)}
        <span className="pill" style={{ background: levelColor(cp.level) }}>
          {cp.level_label}
        </span>
      </div>
      <div>ETA {fmtTimeLong(cp.eta)}</div>
      {w ? (
        <>
          <div>
            {weatherText(w.weather_code)}, {w.temp_f.toFixed(0)}°F
          </div>
          <div>
            Wind {w.wind_mph.toFixed(0)} mph (gust {w.gust_mph.toFixed(0)}) · Rain {w.rain_in_hr.toFixed(2)} in/hr · Snow {w.snow_in_hr.toFixed(1)} in/hr
          </div>
        </>
      ) : (
        <div>No forecast available for this time.</div>
      )}
      {cp.reasons.length > 0 && (
        <ul>
          {cp.reasons.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Adjacent segments with the same level are merged into one polyline. */
function mergeSegments(route: RouteOption) {
  const out: { level: number | null; coords: [number, number][] }[] = [];
  for (const s of route.segments) {
    const last = out[out.length - 1];
    if (last && last.level === s.level) last.coords.push(...s.coords.slice(1));
    else out.push({ level: s.level, coords: [...s.coords] });
  }
  return out;
}

const RouteLayer = memo(function RouteLayer({ route, selected, onSelect }: { route: RouteOption; selected: boolean; onSelect: (id: string) => void }) {
  const line = useMemo(() => route.path.map((p) => [p[0], p[1]] as [number, number]), [route]);
  const merged = useMemo(() => mergeSegments(route), [route]);
  const labelAt = line[Math.floor(line.length * ({ r0: 0.42, r1: 0.55, r2: 0.68 }[route.id] ?? 0.5))];
  const mb = route.risk.miles_by_level;

  if (!selected) {
    return (
      <>
        <Polyline
          positions={line}
          renderer={canvasRenderer}
          pathOptions={{ color: ROUTE_COLORS[route.id], weight: 5, opacity: 0.45 }}
          eventHandlers={{ click: () => onSelect(route.id) }}
        >
          <Tooltip sticky>Click to inspect {route.name}</Tooltip>
        </Polyline>
        {route.checkpoints.map((cp) => (
          <CircleMarker
            key={cp.index}
            center={[cp.lat, cp.lng]}
            radius={3}
            renderer={canvasRenderer}
            pathOptions={{ color: "#fff", weight: 1, fillColor: levelColor(cp.level), fillOpacity: 0.9 }}
            eventHandlers={{ click: () => onSelect(route.id) }}
          >
            <Tooltip>
              <CheckpointTip cp={cp} route={route} />
            </Tooltip>
          </CircleMarker>
        ))}
        {labelAt && (
          <Marker position={labelAt} icon={L.divIcon({ className: "route-label-anchor", iconSize: [0, 0] })} interactive={false}>
            <Tooltip permanent direction="center" className="route-label muted">
              {route.name} · {fmtDuration(route.timing.total_elapsed_s)}
            </Tooltip>
          </Marker>
        )}
      </>
    );
  }

  return (
    <>
      <Polyline positions={line} renderer={canvasRenderer} pathOptions={{ color: "#0f172a", weight: 11, opacity: 0.85 }} interactive={false} />
      {merged.map((m, i) => (
        <Polyline
          key={i}
          positions={m.coords}
          renderer={canvasRenderer}
          pathOptions={{ color: m.level == null ? UNKNOWN_COLOR : LEVEL_COLORS[m.level], weight: 6, opacity: 1, dashArray: m.level == null ? "6 8" : undefined }}
          interactive={false}
        />
      ))}
      {route.checkpoints.map((cp) => (
        <CircleMarker
          key={cp.index}
          center={[cp.lat, cp.lng]}
          radius={cp.level != null && cp.level >= 3 ? 7 : 5.5}
          renderer={canvasRenderer}
          pathOptions={{ color: "#0f172a", weight: 2, fillColor: levelColor(cp.level), fillOpacity: 1 }}
        >
          <Tooltip>
            <CheckpointTip cp={cp} route={route} />
          </Tooltip>
        </CircleMarker>
      ))}
      {labelAt && (
        <Marker position={labelAt} icon={L.divIcon({ className: "route-label-anchor", iconSize: [0, 0] })} interactive={false}>
          <Tooltip permanent direction="right" offset={[14, 0]} className="route-label">
            <b>{route.name}</b> · {fmtMiles(route.distance_mi)} · {fmtDuration(route.timing.total_elapsed_s)}
            <br />
            Severe {fmtMiles(mb.severe + mb.no_travel)} · High {fmtMiles(mb.high)}
          </Tooltip>
        </Marker>
      )}
    </>
  );
});

/** Where each truck is at slider time (path carries elapsed seconds per vertex). */
function positionAt(route: RouteOption, elapsed: number): [number, number] {
  const p = route.path;
  if (elapsed <= 0) return [p[0][0], p[0][1]];
  if (elapsed >= p[p.length - 1][3]) return [p[p.length - 1][0], p[p.length - 1][1]];
  let lo = 0,
    hi = p.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (p[mid][3] <= elapsed) lo = mid;
    else hi = mid;
  }
  const a = p[lo],
    b = p[hi];
  const f = b[3] === a[3] ? 0 : (elapsed - a[3]) / (b[3] - a[3]);
  return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f];
}

function Trucks({ plan, timeMs, selected }: { plan: Plan; timeMs: number; selected: string }) {
  const elapsed = (timeMs - new Date(plan.departure).getTime()) / 1000; // <0 → still at origin
  return (
    <>
      {plan.routes.map((r) => (
        <Marker
          key={r.id}
          position={positionAt(r, elapsed)}
          icon={truckIcon(ROUTE_COLORS[r.id], r.name.slice(-1))}
          zIndexOffset={r.id === selected ? 1000 : 500}
          interactive={false}
        />
      ))}
    </>
  );
}

interface Props {
  plan: Plan | null;
  selected: string;
  onSelect: (id: string) => void;
  focused: Checkpoint | null;
  heatmap: Heatmap | null;
  heatLayer: HeatLayer;
  showHeat: boolean;
  hour: number;
  sliderTimeMs: number | null;
}

export function MapView({ plan, selected, onSelect, focused, heatmap, heatLayer, showHeat, hour, sliderTimeMs }: Props) {
  // selected route last so it paints on top
  const ordered = plan ? [...plan.routes].sort((a, b) => Number(a.id === selected) - Number(b.id === selected)) : [];
  return (
    <MapContainer center={[39.5, -98.35]} zoom={4} preferCanvas zoomControl className="map" worldCopyJump>
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> &copy; <a href="https://carto.com/attributions">CARTO</a> · Weather: <a href="https://open-meteo.com/">Open-Meteo</a> · Routing: OSRM'
        url="https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png"
        subdomains="abcd"
        maxZoom={19}
      />
      {heatmap && showHeat && <HeatmapLayer heatmap={heatmap} layer={heatLayer} hour={hour} />}
      {ordered.map((r) => (
        <RouteLayer key={r.id} route={r} selected={r.id === selected} onSelect={onSelect} />
      ))}
      {plan && (
        <>
          <Marker position={[plan.origin.lat, plan.origin.lng]} icon={ORIGIN_ICON}>
            <Tooltip>Origin: {plan.origin.label}</Tooltip>
          </Marker>
          <Marker position={[plan.destination.lat, plan.destination.lng]} icon={DEST_ICON}>
            <Tooltip>Destination: {plan.destination.label}</Tooltip>
          </Marker>
          {sliderTimeMs != null && <Trucks plan={plan} timeMs={sliderTimeMs} selected={selected} />}
        </>
      )}
      <FitToPlan plan={plan} />
      <FlyTo target={focused} />
    </MapContainer>
  );
}

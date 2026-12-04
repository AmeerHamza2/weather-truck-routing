import type { Plan, RouteOption } from "../types";
import { LEVEL_COLORS, LEVEL_KEYS, LEVEL_LABELS, ROUTE_COLORS, UNKNOWN_COLOR, fmtDuration, fmtMiles, fmtTime } from "../lib/format";

function RiskBar({ route }: { route: RouteOption }) {
  const mb = route.risk.miles_by_level;
  const total = route.distance_mi || 1;
  const parts = LEVEL_KEYS.map((k, i) => ({ k, i, mi: mb[k] })).filter((p) => p.mi > 0);
  return (
    <div className="riskbar" role="img" aria-label={parts.map((p) => `${LEVEL_LABELS[p.i]} ${p.mi} miles`).join(", ")}>
      {parts.map((p) => (
        <span key={p.k} style={{ width: `${(p.mi / total) * 100}%`, background: LEVEL_COLORS[p.i] }} title={`${LEVEL_LABELS[p.i]}: ${fmtMiles(p.mi)}`} />
      ))}
      {route.risk.unknown_miles > 0 && (
        <span style={{ width: `${(route.risk.unknown_miles / total) * 100}%`, background: UNKNOWN_COLOR }} title={`No forecast: ${fmtMiles(route.risk.unknown_miles)}`} />
      )}
    </div>
  );
}

interface Props {
  plan: Plan;
  selected: string;
  onSelect: (id: string) => void;
}

export function RouteCards({ plan, selected, onSelect }: Props) {
  const fastest = Math.min(...plan.routes.map((r) => r.timing.total_elapsed_s));
  const sorted = [...plan.routes].sort((a, b) => a.rank - b.rank);
  return (
    <div className="route-cards" role="listbox" aria-label="Route options">
      {sorted.map((r) => {
        const rec = r.id === plan.recommendation.route_id;
        const mb = r.risk.miles_by_level;
        const delta = r.timing.total_elapsed_s - fastest;
        return (
          <button
            key={r.id}
            role="option"
            aria-selected={selected === r.id}
            className={`route-card ${selected === r.id ? "selected" : ""} ${rec ? "recommended" : ""}`}
            style={{ ["--route" as string]: ROUTE_COLORS[r.id] }}
            onClick={() => onSelect(r.id)}
          >
            <div className="rc-head">
              <span className="dot" />
              <strong>{r.name}</strong>
              {rec ? <span className="badge rec">★ Recommended</span> : <span className="badge">#{r.rank}</span>}
            </div>
            <div className="rc-via">{r.via.length ? `via ${r.via.join(", ")}` : " "}</div>
            <div className="rc-stats">
              <div>
                <b>{fmtMiles(r.distance_mi)}</b>
                <small>distance</small>
              </div>
              <div>
                <b>{fmtDuration(r.timing.total_elapsed_s)}</b>
                <small>{delta > 60 ? `+${fmtDuration(delta)}` : "fastest"}</small>
              </div>
              <div>
                <b>{fmtTime(r.timing.arrival)}</b>
                <small>arrival</small>
              </div>
            </div>
            <RiskBar route={r} />
            <div className="rc-risk">
              <span className={mb.no_travel > 0 ? "bad" : ""}>No-Travel {fmtMiles(mb.no_travel)}</span>
              <span className={mb.severe > 0 ? "bad" : ""}>Severe {fmtMiles(mb.severe)}</span>
              <span className={mb.high > 0 ? "warn" : ""}>High {fmtMiles(mb.high)}</span>
              <span>Avg risk {r.risk.avg_risk == null ? "–" : r.risk.avg_risk.toFixed(2)}</span>
            </div>
          </button>
        );
      })}
    </div>
  );
}

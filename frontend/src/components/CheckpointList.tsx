import { memo } from "react";
import type { RouteOption } from "../types";
import { fmtTime, levelColor, weatherText } from "../lib/format";

interface Props {
  route: RouteOption;
  focused: number | null;
  onFocus: (index: number) => void;
}

/** Table of checkpoints for the selected route; clicking a row flies the map to it. */
export const CheckpointList = memo(function CheckpointList({ route, focused, onFocus }: Props) {
  return (
    <div className="cp-table-wrap">
      <table className="cp-table">
        <thead>
          <tr>
            <th>Mile</th>
            <th>ETA</th>
            <th>Wind</th>
            <th>Rain</th>
            <th>Snow</th>
            <th>Risk</th>
          </tr>
        </thead>
        <tbody>
          {route.checkpoints.map((cp) => (
            <tr
              key={cp.index}
              className={focused === cp.index ? "focused" : ""}
              onClick={() => onFocus(cp.index)}
              title={cp.reasons.join("\n") || (cp.weather ? weatherText(cp.weather.weather_code) : "No forecast")}
            >
              <td>{cp.mile.toFixed(0)}</td>
              <td>{fmtTime(cp.eta)}</td>
              <td>{cp.weather ? `${cp.weather.wind_mph.toFixed(0)}` : "–"}</td>
              <td>{cp.weather ? cp.weather.rain_in_hr.toFixed(2) : "–"}</td>
              <td>{cp.weather ? cp.weather.snow_in_hr.toFixed(1) : "–"}</td>
              <td>
                <span className="pill" style={{ background: levelColor(cp.level) }}>
                  {cp.level_label}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="hint">Wind mph (sustained) · rain/snow in/hr · times in your local zone</p>
    </div>
  );
});

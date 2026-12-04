import { useEffect, useRef } from "react";
import type { HeatLayer, Heatmap } from "../types";
import { LAYER_META, LEVEL_COLORS, fmtTimeLong } from "../lib/format";

interface Props {
  heatmap: Heatmap | null;
  loading: boolean;
  error: string | null;
  hour: number;
  onHour: (h: number) => void;
  layer: HeatLayer;
  onLayer: (l: HeatLayer) => void;
  show: boolean;
  onShow: (v: boolean) => void;
  playing: boolean;
  onPlaying: (v: boolean) => void;
}

/** Map overlay: forecast-hour slider (0–48 h from departure), play/pause, layer picker, legend. */
export function TimeSlider({ heatmap, loading, error, hour, onHour, layer, onLayer, show, onShow, playing, onPlaying }: Props) {
  const hourRef = useRef(hour);
  hourRef.current = hour;

  useEffect(() => {
    if (!playing || !heatmap) return;
    const id = window.setInterval(() => {
      const next = hourRef.current >= heatmap.hours ? 0 : hourRef.current + 1;
      onHour(next);
    }, 450);
    return () => window.clearInterval(id);
  }, [playing, heatmap, onHour]);

  const meta = LAYER_META[layer];
  const time = heatmap ? new Date(new Date(heatmap.start).getTime() + hour * 3600_000) : null;

  return (
    <div className="time-panel" aria-label="Weather forecast controls">
      <div className="tp-row">
        <label className="toggle">
          <input type="checkbox" checked={show} onChange={(e) => onShow(e.target.checked)} /> Heatmap
        </label>
        <div className="segmented small" role="radiogroup" aria-label="Heatmap layer">
          {(Object.keys(LAYER_META) as HeatLayer[]).map((l) => (
            <button key={l} type="button" role="radio" aria-checked={layer === l} className={layer === l ? "on" : ""} onClick={() => onLayer(l)}>
              {l === "risk" ? "Risk" : LAYER_META[l].label}
            </button>
          ))}
        </div>
        <span className="tp-time">
          {loading ? (
            <>
              <span className="spinner sm" aria-hidden /> Loading corridor forecast…
            </>
          ) : error ? (
            <span className="field-error">{error}</span>
          ) : time ? (
            <>
              <b>+{hour}h</b> · {fmtTimeLong(time)}
            </>
          ) : (
            "Plan a trip to see the forecast"
          )}
        </span>
      </div>
      <div className="tp-row">
        <button
          type="button"
          className="play"
          disabled={!heatmap}
          aria-label={playing ? "Pause" : "Play forecast"}
          onClick={() => onPlaying(!playing)}
        >
          {playing ? "❚❚" : "▶"}
        </button>
        <input
          type="range"
          min={0}
          max={heatmap?.hours ?? 48}
          step={1}
          value={hour}
          disabled={!heatmap}
          onChange={(e) => {
            onPlaying(false);
            onHour(Number(e.target.value));
          }}
          aria-label="Forecast hour"
          aria-valuetext={time ? `${hour} hours after departure` : undefined}
        />
        <span className="tp-max">48h</span>
      </div>
      <div className="legend" aria-label={`${meta.label} legend`}>
        <div className="legend-bar" style={{ background: `linear-gradient(90deg, ${LEVEL_COLORS.join(",")})` }} />
        <div className="legend-ticks">
          {meta.ticks.map((t) => (
            <span key={t}>{t}</span>
          ))}
        </div>
        <div className="legend-caption">
          {meta.label}
          {meta.unit && ` (${meta.unit})`} · trucks show each route's position at this hour
        </div>
      </div>
    </div>
  );
}

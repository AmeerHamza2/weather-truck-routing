import L from "leaflet";
import { useEffect, useMemo, useRef } from "react";
import { useMap } from "react-leaflet";
import type { HeatLayer, Heatmap } from "../types";
import { BAND_EDGES, bandScore, scoreToRgba } from "../lib/format";

/**
 * Renders the corridor grid as a raster (1 px per cell), upsampled and blurred
 * into a smooth field, and stretched over the map with an ImageOverlay.
 *
 * All 49 frames of the active layer are rasterised once (a few ms total) and
 * cached as data URLs, so moving the slider is just `overlay.setUrl()` — no
 * network, no React re-render of the map, no recomputation.
 */
function buildFrames(hm: Heatmap, layer: HeatLayer): { urls: string[]; bounds: L.LatLngBoundsExpression } {
  const is = hm.cells.map((c) => c[0]);
  const js = hm.cells.map((c) => c[1]);
  const minI = Math.min(...is), maxI = Math.max(...is);
  const minJ = Math.min(...js), maxJ = Math.max(...js);
  const w = maxJ - minJ + 1;
  const h = maxI - minI + 1;
  const n = hm.cells.length;
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d")!;
  // Upsampled + blurred copy: turns the cell grid into a smooth field once,
  // at build time, instead of on every slider move.
  const scale = Math.max(4, Math.min(12, Math.floor(720 / Math.max(w, h))));
  const big = document.createElement("canvas");
  big.width = w * scale;
  big.height = h * scale;
  const bctx = big.getContext("2d")!;
  bctx.imageSmoothingEnabled = true;
  bctx.imageSmoothingQuality = "high";
  bctx.filter = `blur(${Math.round(scale * 0.55)}px)`;
  const values = hm.layers[layer];
  const urls: string[] = [];

  for (let hour = 0; hour <= hm.hours; hour++) {
    const img = ctx.createImageData(w, h);
    for (let c = 0; c < n; c++) {
      const v = values[hour * n + c];
      const riskScore = hm.layers.risk[hour * n + c];
      const score = riskScore < 0 ? -1 : layer === "risk" ? v : bandScore(v, BAND_EDGES[layer], layer !== "wind");
      const [r, g, b, a] = scoreToRgba(score);
      const x = hm.cells[c][1] - minJ;
      const y = maxI - hm.cells[c][0];
      const k = (y * w + x) * 4;
      img.data[k] = r;
      img.data[k + 1] = g;
      img.data[k + 2] = b;
      img.data[k + 3] = a;
    }
    ctx.putImageData(img, 0, 0);
    bctx.clearRect(0, 0, big.width, big.height);
    bctx.drawImage(canvas, 0, 0, big.width, big.height);
    urls.push(big.toDataURL("image/png"));
  }
  const cell = hm.cell_deg;
  return {
    urls,
    bounds: [
      [minI * cell, minJ * cell],
      [(maxI + 1) * cell, (maxJ + 1) * cell],
    ],
  };
}

interface Props {
  heatmap: Heatmap;
  layer: HeatLayer;
  hour: number;
  opacity?: number;
}

export function HeatmapLayer({ heatmap, layer, hour, opacity = 0.85 }: Props) {
  const map = useMap();
  const overlay = useRef<L.ImageOverlay | null>(null);
  const frames = useMemo(() => buildFrames(heatmap, layer), [heatmap, layer]);

  useEffect(() => {
    if (!map.getPane("heat")) {
      const pane = map.createPane("heat");
      pane.style.zIndex = "350"; // above tiles, below routes
      pane.style.pointerEvents = "none";
    }
    const o = L.imageOverlay(frames.urls[0], frames.bounds, { pane: "heat", opacity, interactive: false, className: "heat-img" });
    o.addTo(map);
    overlay.current = o;
    return () => {
      o.remove();
      overlay.current = null;
    };
  }, [map, frames, opacity]);

  useEffect(() => {
    overlay.current?.setUrl(frames.urls[Math.max(0, Math.min(frames.urls.length - 1, hour))]);
  }, [hour, frames]);

  return null;
}

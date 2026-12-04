"""Corridor weather heatmap, 0–48 h.

The corridor is a set of lat/lng grid cells: every cell a route passes through,
dilated by a few cells on each side. Cell size adapts to trip length so the
number of forecast points stays bounded (``MAX_CELLS``) — a 30-mile trip gets a
fine grid, a coast-to-coast trip a coarse one.

All 49 hourly frames are computed server-side in one go and returned as compact
flat arrays (hour-major), so the slider on the client is a pure array lookup:
no network, no recomputation.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone

from .providers import weather
from .risk import continuous_score

HOURS = 48
MAX_CELLS = 220
CELL_SIZES = (0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.75, 1.0, 1.25, 1.5)
CORRIDOR_HALF_WIDTH_DEG = 0.35  # ≈ 25–40 km either side of the route


def corridor_cells(paths: list[list[tuple[float, float]]], cell: float) -> set[tuple[int, int]]:
    pad = max(1, math.ceil(CORRIDOR_HALF_WIDTH_DEG / cell))
    core: set[tuple[int, int]] = set()
    for path in paths:
        for (a_lat, a_lng), (b_lat, b_lng) in zip(path, path[1:]):
            # densify so no cell is skipped on long straight segments
            steps = max(1, int(max(abs(b_lat - a_lat), abs(b_lng - a_lng)) / (cell / 2)))
            for s in range(steps + 1):
                f = s / steps
                core.add((math.floor((a_lat + (b_lat - a_lat) * f) / cell), math.floor((a_lng + (b_lng - a_lng) * f) / cell)))
        if len(path) == 1:
            core.add((math.floor(path[0][0] / cell), math.floor(path[0][1] / cell)))
    cells: set[tuple[int, int]] = set()
    for i, j in core:
        for di in range(-pad, pad + 1):
            for dj in range(-pad, pad + 1):
                if di * di + dj * dj <= pad * pad + pad:  # rounded brush
                    cells.add((i + di, j + dj))
    return cells


def choose_grid(paths) -> tuple[float, set[tuple[int, int]]]:
    for size in CELL_SIZES:
        cells = corridor_cells(paths, size)
        if len(cells) <= MAX_CELLS:
            return size, cells
    size = CELL_SIZES[-1]
    return size, corridor_cells(paths, size)


def build_heatmap(paths: list[list[tuple[float, float]]], departure: datetime, load_lb: float) -> dict:
    cell, cells = choose_grid(paths)
    ordered = sorted(cells)
    centers = [((i + 0.5) * cell, (j + 0.5) * cell) for i, j in ordered]

    t0 = int(departure.timestamp() // 3600) * 3600  # hour-aligned frame 0
    series = weather.fetch_series(centers, t0, t0 + HOURS * 3600)

    n = len(ordered)
    score = [0.0] * ((HOURS + 1) * n)
    wind = [0.0] * len(score)
    rain = [0.0] * len(score)
    snow = [0.0] * len(score)
    available = [1] * (HOURS + 1)
    for c, center in enumerate(centers):
        s = series.get(weather.snap(*center))
        for h in range(HOURS + 1):
            k = h * n + c
            wx = s.sample(t0 + h * 3600) if s else None
            if wx is None:
                score[k] = -1  # no data
                available[h] = 0
                continue
            wind[k] = wx["wind_mph"]
            rain[k] = wx["rain_in_hr"]
            snow[k] = wx["snow_in_hr"]
            score[k] = continuous_score(wx["wind_mph"], wx["rain_in_hr"], wx["snow_in_hr"], load_lb)

    return {
        "cell_deg": cell,
        "cells": [[i, j] for i, j in ordered],
        "start": datetime.fromtimestamp(t0, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
        "hours": HOURS,
        "available": available,
        "layers": {
            "risk": [round(v, 2) for v in score],
            "wind": [round(v, 1) for v in wind],
            "rain": [round(v, 3) for v in rain],
            "snow": [round(v, 2) for v in snow],
        },
    }

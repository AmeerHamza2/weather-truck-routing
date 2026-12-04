"""Small, dependency-free geometry helpers. Coordinates are (lat, lng) tuples
internally; GeoJSON-style [lng, lat] only exists at the provider boundary."""

from __future__ import annotations

import math
from bisect import bisect_right

EARTH_RADIUS_M = 6_371_008.8
METERS_PER_MILE = 1609.344

LatLng = tuple[float, float]


def haversine_m(a: LatLng, b: LatLng) -> float:
    lat1, lng1 = math.radians(a[0]), math.radians(a[1])
    lat2, lng2 = math.radians(b[0]), math.radians(b[1])
    dlat, dlng = lat2 - lat1, lng2 - lng1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlng / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(h)))


def cumulative(values: list[float]) -> list[float]:
    """[a, b, c] -> [0, a, a+b, a+b+c] (one more element than the input)."""
    out = [0.0]
    total = 0.0
    for v in values:
        total += v
        out.append(total)
    return out


def interpolate_along(points: list[LatLng], cum: list[float], target: float) -> tuple[LatLng, int, float]:
    """Point at distance ``target`` along a polyline with cumulative distances
    ``cum``. Returns (point, segment index, fraction within the segment)."""
    if target <= 0:
        return points[0], 0, 0.0
    if target >= cum[-1]:
        return points[-1], len(points) - 2, 1.0
    i = bisect_right(cum, target) - 1
    seg = cum[i + 1] - cum[i]
    f = 0.0 if seg <= 0 else (target - cum[i]) / seg
    a, b = points[i], points[i + 1]
    return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f), i, f


def interp_series(cum: list[float], series: list[float], target: float) -> float:
    """Linear interpolation of ``series`` (aligned with ``cum``) at ``target``."""
    if target <= cum[0]:
        return series[0]
    if target >= cum[-1]:
        return series[-1]
    i = bisect_right(cum, target) - 1
    seg = cum[i + 1] - cum[i]
    f = 0.0 if seg <= 0 else (target - cum[i]) / seg
    return series[i] + (series[i + 1] - series[i]) * f


def decimate(points: list[LatLng], min_spacing_m: float) -> list[int]:
    """Indices of points kept so consecutive kept points are >= min_spacing_m
    apart (first and last always kept). O(n), good enough for display."""
    if len(points) <= 2:
        return list(range(len(points)))
    kept = [0]
    last = points[0]
    for i in range(1, len(points) - 1):
        if haversine_m(last, points[i]) >= min_spacing_m:
            kept.append(i)
            last = points[i]
    kept.append(len(points) - 1)
    return kept


def offset_point(a: LatLng, b: LatLng, along: float, perpendicular_fraction: float) -> LatLng:
    """Point at ``along`` (0..1) on segment a→b, pushed sideways by
    ``perpendicular_fraction`` × |ab| (positive = left of travel). Uses a local
    equirectangular projection, which is plenty for picking a via-point."""
    lat0 = math.radians((a[0] + b[0]) / 2)
    ax, ay = a[1] * math.cos(lat0), a[0]
    bx, by = b[1] * math.cos(lat0), b[0]
    dx, dy = bx - ax, by - ay
    px, py = ax + dx * along, ay + dy * along
    # left normal of (dx, dy) is (-dy, dx)
    px += -dy * perpendicular_fraction
    py += dx * perpendicular_fraction
    return (py, px / math.cos(lat0))


def overlap_ratio(candidate: list[LatLng], reference: list[LatLng], tolerance_m: float = 1500.0) -> float:
    """Share of ``candidate`` sample points lying within ``tolerance_m`` of some
    ``reference`` point. Grid-hash lookup keeps it ~O(n)."""
    if not candidate or not reference:
        return 0.0
    cell = tolerance_m / 111_000.0  # degrees; latitude-accurate, conservative in lng
    grid: dict[tuple[int, int], list[LatLng]] = {}
    for p in reference:
        grid.setdefault((int(p[0] // cell), int(p[1] // cell)), []).append(p)
    hits = 0
    for p in candidate:
        gx, gy = int(p[0] // cell), int(p[1] // cell)
        found = False
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for q in grid.get((gx + dx, gy + dy), ()):
                    if haversine_m(p, q) <= tolerance_m:
                        found = True
                        break
                if found:
                    break
            if found:
                break
        hits += found
    return hits / len(candidate)


def resample(points: list[LatLng], cum: list[float], spacing_m: float) -> list[LatLng]:
    """Evenly spaced points along a polyline (used for overlap comparison)."""
    if not points:
        return []
    total = cum[-1]
    n = max(2, int(total // spacing_m) + 1)
    return [interpolate_along(points, cum, total * k / (n - 1))[0] for k in range(n)]


def sideways_point(points: list[LatLng], cum: list[float], fraction: float, offset_m: float) -> LatLng:
    """Point ``offset_m`` to the left (negative = right) of the polyline, at
    ``fraction`` of its length, perpendicular to the local direction of travel
    (measured over ±2 % of the route so small wiggles don't matter)."""
    total = cum[-1]
    p = interpolate_along(points, cum, total * fraction)[0]
    a = interpolate_along(points, cum, total * max(0.0, fraction - 0.02))[0]
    b = interpolate_along(points, cum, total * min(1.0, fraction + 0.02))[0]
    lat0 = math.radians(p[0])
    dx = (b[1] - a[1]) * math.cos(lat0)
    dy = b[0] - a[0]
    norm = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / norm, dx / norm  # left normal, unit length in "degrees of latitude"
    deg = offset_m / 111_320.0
    return (p[0] + ny * deg, p[1] + nx * deg / math.cos(lat0))

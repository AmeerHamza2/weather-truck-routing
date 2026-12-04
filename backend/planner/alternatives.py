"""Produce three *genuinely different* route options.

OSRM's own ``alternatives`` often returns only 1–2 routes (the public server
caps how far an alternative may deviate). When that happens we add candidates
in order of realism:

1. the same trip avoiding motorways, then avoiding tolls — the routes a
   driver would actually consider (e.g. a national highway vs the motorway);
2. a via-point pushed sideways from the midpoint of the straight
   origin→destination line.

Every candidate is filtered out if it is:

* too slow (> ``MAX_DURATION_RATIO`` × fastest),
* near-duplicates of a route we already have (≥ ``MAX_OVERLAP`` shared path),
* "spurs" — the via-point snapped onto a dead end and the route goes in and
  comes back out along the same road.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

from .errors import PlannerError
from .geo import LatLng, cumulative, haversine_m, offset_point, overlap_ratio, resample
from .providers.routing import RawRoute, fetch_routes

logger = logging.getLogger(__name__)

TARGET_ROUTES = 3
MAX_DURATION_RATIO = 1.6
MAX_OVERLAP = 0.85
VIA_OFFSETS = (0.15, -0.15, 0.30, -0.30, 0.45, -0.45)
EXCLUDE_CLASSES = ("motorway", "toll")


def _samples(route: RawRoute, spacing_m: float) -> list[LatLng]:
    return resample(route.points, cumulative(route.seg_distance_m), spacing_m)


def has_spur(route: RawRoute, spacing_m: float = 1000.0, tolerance_m: float = 250.0) -> bool:
    """True if the route re-traverses its own path (an out-and-back detour)."""
    pts = _samples(route, spacing_m)
    cell = tolerance_m / 111_000.0
    grid: dict[tuple[int, int], list[int]] = {}
    repeated = 0
    min_gap = max(5, int(5000 / spacing_m))  # ignore neighbours within ~5 km along the route
    for idx, p in enumerate(pts):
        gx, gy = int(p[0] // cell), int(p[1] // cell)
        hit = False
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for j in grid.get((gx + dx, gy + dy), ()):
                    if idx - j > min_gap and haversine_m(p, pts[j]) <= tolerance_m:
                        hit = True
                        break
                if hit:
                    break
            if hit:
                break
        repeated += hit
        grid.setdefault((gx, gy), []).append(idx)
    return repeated > max(2, 0.01 * len(pts))


class _Selector:
    def __init__(self, spacing_m: float):
        self.spacing_m = spacing_m
        self.routes: list[RawRoute] = []
        self.samples: list[list[LatLng]] = []

    def try_add(self, route: RawRoute) -> bool:
        if len(self.routes) >= TARGET_ROUTES:
            return False
        if self.routes and route.car_duration_s > MAX_DURATION_RATIO * self.routes[0].car_duration_s:
            return False
        s = _samples(route, self.spacing_m)
        for existing in self.samples:
            # symmetric check: both "mostly contained" directions count as duplicate
            if overlap_ratio(s, existing) >= MAX_OVERLAP or overlap_ratio(existing, s) >= MAX_OVERLAP:
                return False
        if self.routes and has_spur(route):
            return False
        self.routes.append(route)
        self.samples.append(s)
        return True


def build_options(origin: LatLng, destination: LatLng) -> tuple[list[RawRoute], list[str]]:
    notes: list[str] = []
    if haversine_m(origin, destination) < 1000:
        raise PlannerError("Origin and destination are the same place.", code="same_endpoints")

    primary = sorted(fetch_routes([origin, destination], alternatives=3), key=lambda r: r.car_duration_s)
    spacing = max(1000.0, primary[0].distance_m / 400)
    sel = _Selector(spacing)
    for r in primary:
        sel.try_add(r)

    if len(sel.routes) < TARGET_ROUTES:
        def fetch_excluding(road_class):
            try:
                return fetch_routes([origin, destination], alternatives=0, exclude=road_class)[0]
            except PlannerError as exc:  # class not excludable here / nothing to avoid
                logger.info("exclude=%s rejected: %s", road_class, exc)
                return None

        with ThreadPoolExecutor(max_workers=len(EXCLUDE_CLASSES)) as pool:
            candidates = [c for c in pool.map(fetch_excluding, EXCLUDE_CLASSES) if c]
        for cand in sorted(candidates, key=lambda r: r.car_duration_s):
            sel.try_add(cand)

    if len(sel.routes) < TARGET_ROUTES:
        def fetch(via):
            try:
                routes = fetch_routes([origin, via, destination], alternatives=0)
                return routes[0] if routes else None
            except PlannerError as exc:  # unroutable via (e.g. in the sea) is expected
                logger.info("via %s rejected: %s", via, exc)
                return None

        # Symmetric pairs (left/right of the direct line), widening only if
        # needed: usually 1–2 extra calls, which keeps us polite to public OSRM.
        with ThreadPoolExecutor(max_workers=2) as pool:
            for k in range(0, len(VIA_OFFSETS), 2):
                pair = [offset_point(origin, destination, 0.5, f) for f in VIA_OFFSETS[k : k + 2]]
                candidates = [c for c in pool.map(fetch, pair) if c]
                for cand in sorted(candidates, key=lambda r: r.car_duration_s):
                    sel.try_add(cand)
                if len(sel.routes) >= TARGET_ROUTES:
                    break

    if len(sel.routes) < TARGET_ROUTES:
        notes.append(
            f"Only {len(sel.routes)} distinct route(s) exist within {MAX_DURATION_RATIO:.1f}× of the fastest time for this trip."
        )
    return sel.routes, notes

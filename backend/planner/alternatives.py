"""Produce three *genuinely different* route options, quickly.

OSRM's own ``alternatives`` often returns a single route (the public server
caps how far an alternative may deviate). We add candidates in two rounds:

1. the same trip avoiding motorways / tolls (when the server's profile
   supports it — the public demo doesn't, which is remembered), plus
   via-points placed *beside the fastest route* (perpendicular to it, at
   30 / 50 / 70 % of the way, a few percent of the trip length out), which
   is where parallel highways actually are (e.g. N-5 next to M-5);
2. only if still short: wider offsets.

Screening uses lightweight requests (encoded polyline, no annotations), all
in parallel. A candidate is dropped if it is slower than 1.6× the fastest,
shares ≥ 85 % of its path with a kept route, or re-traces its own path (a
via-point that snapped onto a dead end). Full detail — annotations for ETAs,
steps for road names — is then fetched in parallel for the winners only.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .errors import PlannerError
from .geo import LatLng, cumulative, haversine_m, overlap_ratio, resample, sideways_point
from .providers.routing import RawRoute, exclude_supported, fetch_routes

logger = logging.getLogger(__name__)

TARGET_ROUTES = 3
MAX_DURATION_RATIO = 1.6
MAX_OVERLAP = 0.85
WORKERS = 4
EXCLUDE_CLASSES = ("motorway", "toll")
# (fraction along the route, sideways offset as a fraction of trip length)
VIA_ROUNDS = (
    ((0.5, 0.05), (0.5, -0.05), (0.3, 0.06), (0.3, -0.06), (0.7, 0.06), (0.7, -0.06)),
    ((0.5, 0.12), (0.5, -0.12), (0.4, 0.20), (0.6, -0.20)),
)


@dataclass(frozen=True)
class Spec:
    """How to re-request a candidate route at full detail."""

    waypoints: tuple[LatLng, ...]
    alternatives: int = 0
    index: int = 0
    exclude: str | None = None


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
        self.kept: list[tuple[Spec, RawRoute]] = []
        self.samples: list[list[LatLng]] = []

    @property
    def full(self) -> bool:
        return len(self.kept) >= TARGET_ROUTES

    def try_add(self, spec: Spec, route: RawRoute) -> bool:
        if self.full:
            return False
        if self.kept and route.car_duration_s > MAX_DURATION_RATIO * self.kept[0][1].car_duration_s:
            return False
        s = _samples(route, self.spacing_m)
        for existing in self.samples:
            if overlap_ratio(s, existing) >= MAX_OVERLAP or overlap_ratio(existing, s) >= MAX_OVERLAP:
                return False
        if self.kept and has_spur(route):
            return False
        self.kept.append((spec, route))
        self.samples.append(s)
        return True


def _light(spec: Spec) -> list[tuple[Spec, RawRoute]]:
    try:
        routes = fetch_routes(list(spec.waypoints), spec.alternatives, spec.exclude, detail="light")
    except PlannerError as exc:  # unroutable via, unsupported exclude, ...
        logger.info("candidate %s rejected: %s", spec, exc)
        return []
    if spec.alternatives:
        return [(Spec(spec.waypoints, spec.alternatives, i, spec.exclude), r) for i, r in enumerate(routes)]
    return [(spec, routes[0])] if routes else []


def _full(spec: Spec) -> RawRoute:
    routes = fetch_routes(list(spec.waypoints), spec.alternatives, spec.exclude, detail="full")
    return routes[min(spec.index, len(routes) - 1)]


def build_options(origin: LatLng, destination: LatLng) -> tuple[list[RawRoute], list[str]]:
    if haversine_m(origin, destination) < 1000:
        raise PlannerError("Origin and destination are the same place.", code="same_endpoints")

    direct = (origin, destination)
    primary = sorted(_light(Spec(direct, alternatives=3)), key=lambda c: c[1].car_duration_s)
    if not primary:
        fetch_routes(list(direct), detail="light")  # re-raise the real reason (no route / upstream down)
    fastest = primary[0][1]
    sel = _Selector(spacing_m=max(1000.0, fastest.distance_m / 400))
    for spec, route in primary:
        sel.try_add(spec, route)

    cum = cumulative(fastest.seg_distance_m)
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for round_no, offsets in enumerate(VIA_ROUNDS):
            if sel.full:
                break
            specs = [
                Spec((origin, sideways_point(fastest.points, cum, f, k * fastest.distance_m), destination))
                for f, k in offsets
            ]
            if round_no == 0:
                specs = [Spec(direct, exclude=c) for c in EXCLUDE_CLASSES if exclude_supported(c)] + specs
            candidates = [c for batch in pool.map(_light, specs) for c in batch]
            for spec, route in sorted(candidates, key=lambda c: c[1].car_duration_s):
                sel.try_add(spec, route)

        # Full detail for the winners only, in parallel.
        routes = list(pool.map(_full, [spec for spec, _ in sel.kept]))

    notes = []
    if len(routes) < TARGET_ROUTES:
        notes.append(
            f"Only {len(routes)} distinct route(s) exist within {MAX_DURATION_RATIO:.1f}× of the fastest time for this trip."
        )
    return routes, notes

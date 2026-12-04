"""OSRM routing client (keyless public server by default, any OSRM v5 works).

We ask for per-segment ``annotations`` so every polyline vertex has a distance
and a duration — that is what lets us compute an ETA at an arbitrary mile
marker without a second API call.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from django.conf import settings

from ..errors import NoRouteError, UpstreamError
from ..geo import LatLng, haversine_m
from .http import cached, get_json

logger = logging.getLogger(__name__)
ROUTE_CACHE_TTL = 6 * 3600


@dataclass
class RawRoute:
    points: list[LatLng]
    seg_distance_m: list[float]  # len(points) - 1
    seg_car_seconds: list[float]  # len(points) - 1
    distance_m: float
    car_duration_s: float
    roads: list[dict] = field(default_factory=list)  # [{"name": "I 80", "miles": 412.3}]
    source: str = "osrm"

    def to_cache(self) -> dict:
        return self.__dict__.copy()

    @classmethod
    def from_cache(cls, d: dict) -> "RawRoute":
        d = dict(d)
        d["points"] = [tuple(p) for p in d["points"]]
        return cls(**d)


def _roads_from_steps(legs: list[dict]) -> list[dict]:
    totals: dict[str, float] = {}
    for leg in legs:
        for step in leg.get("steps") or []:
            label = (step.get("ref") or step.get("name") or "").split(";")[0].strip()
            if not label:
                continue
            totals[label] = totals.get(label, 0.0) + float(step.get("distance") or 0.0)
    grand = sum(totals.values()) or 1.0
    ranked = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    return [
        {"name": name, "miles": round(m / 1609.344, 1)}
        for name, m in ranked[:4]
        if m / grand >= 0.04
    ]


def _parse_route(route: dict) -> RawRoute:
    coords = route["geometry"]["coordinates"]
    points = [(float(lat), float(lng)) for lng, lat in coords]
    seg_d: list[float] = []
    seg_t: list[float] = []
    for leg in route.get("legs", []):
        ann = leg.get("annotation") or {}
        seg_d.extend(float(x) for x in ann.get("distance", []))
        seg_t.extend(float(x) for x in ann.get("duration", []))

    n = len(points) - 1
    if len(seg_d) != n or len(seg_t) != n:
        # Defensive fallback: derive distances, spread duration proportionally.
        seg_d = [haversine_m(points[i], points[i + 1]) for i in range(n)]
        total = sum(seg_d) or 1.0
        seg_t = [float(route["duration"]) * d / total for d in seg_d]

    return RawRoute(
        points=points,
        seg_distance_m=seg_d,
        seg_car_seconds=seg_t,
        distance_m=float(route["distance"]),
        car_duration_s=float(route["duration"]),
        roads=_roads_from_steps(route.get("legs", [])),
    )


def fetch_routes(waypoints: list[LatLng], alternatives: int = 0, exclude: str | None = None) -> list[RawRoute]:
    """Routes through ``waypoints`` (origin, [vias...], destination).
    ``exclude`` is an OSRM road class to avoid ("motorway", "toll", "ferry")."""
    key = {"wp": [(round(a, 5), round(b, 5)) for a, b in waypoints], "alt": alternatives, "ex": exclude}

    def produce():
        coord_str = ";".join(f"{lng:.6f},{lat:.6f}" for lat, lng in waypoints)
        url = f"{settings.OSRM_BASE_URL}/route/v1/driving/{coord_str}"
        params = {
            "overview": "full",
            "geometries": "geojson",
            "annotations": "distance,duration",
            "steps": "true",
            "alternatives": str(alternatives) if alternatives else "false",
        }
        if exclude:
            params["exclude"] = exclude
        _, data = get_json(url, params, provider="Routing service", ok_statuses=(200, 400))
        code = data.get("code")
        if code == "NoRoute" or code == "NoSegment":
            return {"no_route": True}
        if code != "Ok":
            raise UpstreamError(f"Routing service error: {data.get('message') or code}")
        return {"routes": [_parse_route(r).to_cache() for r in data.get("routes", [])]}

    result = cached("osrm", key, ROUTE_CACHE_TTL, produce)
    if result.get("no_route"):
        raise NoRouteError("No drivable route was found between these places.")
    return [RawRoute.from_cache(r) for r in result["routes"]]

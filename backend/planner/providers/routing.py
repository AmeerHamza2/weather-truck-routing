"""OSRM routing client (keyless public server by default, any OSRM v5 works).

Two levels of detail:

* ``light``: encoded polyline only (~20× smaller). Used to *screen* candidate
  routes: overlap, spurs, duration ratio.
* ``full``: GeoJSON plus per-segment ``annotations`` (every vertex has a
  distance and a duration, so we can compute an ETA at any mile marker) and
  steps (road names). Fetched only for the routes we actually keep.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from django.conf import settings

from ..errors import NoRouteError, UpstreamError
from django.core.cache import cache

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


def decode_polyline(encoded: str, precision: int = 5) -> list[LatLng]:
    """Google encoded-polyline decoder (OSRM ``geometries=polyline``)."""
    coords, index, lat, lng, factor = [], 0, 0, 0, 10**precision
    while index < len(encoded):
        for which in (0, 1):
            shift = result = 0
            while True:
                b = ord(encoded[index]) - 63
                index += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            delta = ~(result >> 1) if result & 1 else result >> 1
            if which == 0:
                lat += delta
            else:
                lng += delta
        coords.append((lat / factor, lng / factor))
    return coords


def _parse_light(route: dict) -> RawRoute:
    points = decode_polyline(route["geometry"])
    seg_d = [haversine_m(points[i], points[i + 1]) for i in range(len(points) - 1)]
    total = sum(seg_d) or 1.0
    return RawRoute(
        points=points,
        seg_distance_m=seg_d,
        seg_car_seconds=[float(route["duration"]) * d / total for d in seg_d],
        distance_m=float(route["distance"]),
        car_duration_s=float(route["duration"]),
        source="osrm-light",
    )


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


_EXCLUDE_UNSUPPORTED = "osrm:exclude-unsupported:"


def exclude_supported(road_class: str) -> bool:
    return not cache.get(_EXCLUDE_UNSUPPORTED + road_class)


def fetch_routes(
    waypoints: list[LatLng],
    alternatives: int = 0,
    exclude: str | None = None,
    detail: str = "full",
) -> list[RawRoute]:
    """Routes through ``waypoints`` (origin, [vias...], destination).
    ``exclude`` is an OSRM road class to avoid ("motorway", "toll", "ferry");
    servers whose profile can't exclude it are remembered for a day."""
    if exclude and not exclude_supported(exclude):
        raise NoRouteError(f"Routing server cannot exclude '{exclude}'.")
    key = {"wp": [(round(a, 5), round(b, 5)) for a, b in waypoints], "alt": alternatives, "ex": exclude, "d": detail}

    def produce():
        coord_str = ";".join(f"{lng:.6f},{lat:.6f}" for lat, lng in waypoints)
        url = f"{settings.OSRM_BASE_URL}/route/v1/driving/{coord_str}"
        params = {"overview": "full", "alternatives": str(alternatives) if alternatives else "false"}
        if detail == "full":
            params.update({"geometries": "geojson", "annotations": "distance,duration", "steps": "true"})
        else:
            params.update({"geometries": "polyline", "steps": "false"})
        if exclude:
            params["exclude"] = exclude
        _, data = get_json(url, params, provider="Routing service", ok_statuses=(200, 400))
        code = data.get("code")
        if code in ("NoRoute", "NoSegment"):
            return {"no_route": True}
        if code == "InvalidValue" and exclude:
            cache.set(_EXCLUDE_UNSUPPORTED + exclude, True, 24 * 3600)
            return {"no_route": True}
        if code != "Ok":
            raise UpstreamError(f"Routing service error: {data.get('message') or code}")
        parse = _parse_route if detail == "full" else _parse_light
        return {"routes": [parse(r).to_cache() for r in data.get("routes", [])]}

    result = cached("osrm", key, ROUTE_CACHE_TTL, produce)
    if result.get("no_route"):
        raise NoRouteError("No drivable route was found between these places.")
    return [RawRoute.from_cache(r) for r in result["routes"]]

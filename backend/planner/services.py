"""Orchestration: inputs → 3 routes → checkpoints → weather → risk → ranking."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone

from django.conf import settings

from . import planning
from .alternatives import build_options
from .providers import geocoding, weather
from .timing import hos_stops

logger = logging.getLogger(__name__)
ROUTE_NAMES = ["Route A", "Route B", "Route C"]


def plan_trip(origin, destination, departure: datetime, load_lb: float, interval_mi: float) -> dict:
    t0 = time.perf_counter()
    o = geocoding.resolve(origin)
    d = geocoding.resolve(destination)
    raw_routes, notes = build_options((o["lat"], o["lng"]), (d["lat"], d["lng"]))
    t_route = time.perf_counter()

    # Phase 1: timelines + checkpoint positions/ETAs for every route.
    staged = []
    for raw in raw_routes:
        tl = planning.build_timeline(raw, settings.TRUCK_MAX_SPEED_MPH, settings.APPLY_HOS_BREAKS)
        cps = planning.place_checkpoints(tl, interval_mi, departure)
        staged.append((raw, tl, cps))

    # Phase 2: one batched weather fetch covering every checkpoint of every route.
    all_cps = [cp for _, _, cps in staged for cp in cps]
    latest = max(cp.eta for cp in all_cps)
    series = weather.fetch_series([(cp.lat, cp.lng) for cp in all_cps], departure.timestamp(), latest.timestamp())
    t_wx = time.perf_counter()

    # Phase 3: assess, summarise, rank.
    routes = []
    for idx, (raw, tl, cps) in enumerate(staged):
        planning.apply_weather(cps, series, load_lb)
        summary = planning.summarise(cps)
        path, segments = planning.display_path(tl, cps, summary)
        total_elapsed = tl.elapsed_s[-1]
        routes.append(
            {
                "id": f"r{idx}",
                "name": ROUTE_NAMES[idx],
                "via": [r["name"] for r in raw.roads[:3]],
                "roads": raw.roads,
                "distance_mi": round(tl.total_miles, 1),
                "timing": {
                    "car_duration_s": round(raw.car_duration_s),
                    "truck_drive_s": round(tl.drive_s[-1]),
                    "total_elapsed_s": round(total_elapsed),
                    "arrival": (departure + timedelta(seconds=total_elapsed)).astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                    "hos": hos_stops(tl.drive_s[-1]) if settings.APPLY_HOS_BREAKS else {"rests_10h": 0, "breaks_30m": 0},
                },
                "risk": {k: v for k, v in summary.items() if k != "segments"},
                "checkpoints": [planning.serialize_checkpoint(cp) for cp in cps],
                "segments": segments,
                "path": path,  # [lat, lng, mile, elapsed_s]
                "_key": planning.ranking_key(summary, total_elapsed),
            }
        )

    ranked = sorted(routes, key=lambda r: r["_key"])
    for rank, r in enumerate(ranked, start=1):
        r["rank"] = rank
    best = ranked[0]
    recommendation = planning.explain(routes, best["id"])

    warnings = list(notes)
    if all(r["risk"]["miles_by_level"]["no_travel"] > 0 for r in routes):
        warnings.append("Every route crosses No-Travel conditions at this departure time. Consider delaying departure — use the forecast slider to find a weather window.")
    elif best["risk"]["miles_by_level"]["no_travel"] > 0:
        warnings.append("The recommended route still includes No-Travel conditions.")
    if any(r["risk"]["unknown_miles"] > 0 for r in routes):
        warnings.append("Part of the trip is beyond the available forecast window; those miles are shown grey and excluded from scoring.")

    for r in routes:
        r.pop("_key")

    timings = {
        "routing_ms": round((t_route - t0) * 1000),
        "weather_ms": round((t_wx - t_route) * 1000),
        "total_ms": round((time.perf_counter() - t0) * 1000),
    }
    logger.info("plan %s → %s: %s", o["label"], d["label"], timings)
    return {
        "origin": o,
        "destination": d,
        "departure": departure.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "load_lb": load_lb,
        "interval_mi": interval_mi,
        "routes": routes,
        "recommendation": recommendation,
        "warnings": warnings,
        "assumptions": {
            "truck_max_speed_mph": settings.TRUCK_MAX_SPEED_MPH,
            "hos_breaks": settings.APPLY_HOS_BREAKS,
            "wind_metric": "sustained 10 m wind",
            "segment_rule": "a stretch between checkpoints takes the worse of its two endpoints",
        },
        "timings": timings,
    }

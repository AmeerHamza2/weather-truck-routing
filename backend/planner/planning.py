"""Checkpoints, ETAs, per-route risk summary and the recommendation.

Pipeline per route (pure functions; weather is injected so tests need no HTTP):

  RawRoute ──► Timeline (cumulative miles + elapsed time per vertex)
           ──► checkpoints every N miles, each with an ETA
           ──► weather sampled at (checkpoint, ETA) ──► risk level
           ──► segments between checkpoints ──► miles per risk level
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from .geo import METERS_PER_MILE, LatLng, cumulative, decimate, interp_series, interpolate_along
from .providers.routing import RawRoute
from .providers.weather import Series, snap
from .risk import RISK_LABELS, Risk, assess
from .timing import hos_elapsed, hos_stops, truck_segment_seconds

LEVEL_KEYS = ["low", "moderate", "high", "severe", "no_travel"]


@dataclass
class Timeline:
    points: list[LatLng]
    miles: list[float]  # cumulative miles per vertex
    drive_s: list[float]  # cumulative truck driving seconds per vertex
    elapsed_s: list[float]  # cumulative wall-clock seconds (incl. HOS stops)

    @property
    def total_miles(self) -> float:
        return self.miles[-1]


def build_timeline(route: RawRoute, max_speed_mph: float, apply_hos: bool) -> Timeline:
    seg_t = truck_segment_seconds(route.seg_distance_m, route.seg_car_seconds, max_speed_mph)
    miles = [m / METERS_PER_MILE for m in cumulative(route.seg_distance_m)]
    drive = cumulative(seg_t)
    elapsed = [hos_elapsed(d) for d in drive] if apply_hos else list(drive)
    return Timeline(points=route.points, miles=miles, drive_s=drive, elapsed_s=elapsed)


@dataclass
class Checkpoint:
    index: int
    mile: float
    lat: float
    lng: float
    eta: datetime
    elapsed_s: float
    weather: dict | None = None
    level: Risk | None = None  # None = no forecast available
    factors: dict = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)


def checkpoint_miles(total_miles: float, interval: float) -> list[float]:
    marks = []
    m = 0.0
    while m < total_miles - 1e-6:
        marks.append(round(m, 4))
        m += interval
    # Always include the destination, so no gap ever exceeds the interval.
    # (A sliver under 0.25 mi before it is merged — it adds a forecast call, not information.)
    if len(marks) > 1 and total_miles - marks[-1] < 0.25:
        marks.pop()
    marks.append(round(total_miles, 4))
    return marks


def place_checkpoints(tl: Timeline, interval: float, departure: datetime) -> list[Checkpoint]:
    cps = []
    for i, mile in enumerate(checkpoint_miles(tl.total_miles, interval)):
        (lat, lng), _, _ = interpolate_along(tl.points, tl.miles, mile)
        elapsed = interp_series(tl.miles, tl.elapsed_s, mile)
        cps.append(Checkpoint(i, mile, lat, lng, departure + timedelta(seconds=elapsed), elapsed))
    return cps


def apply_weather(cps: list[Checkpoint], series: dict[tuple[float, float], Series], load_lb: float) -> None:
    for cp in cps:
        s = series.get(snap(cp.lat, cp.lng))
        wx = s.sample(cp.eta.timestamp()) if s else None
        cp.weather = wx
        if wx is None:
            continue
        a = assess(wx["wind_mph"], wx["rain_in_hr"], wx["snow_in_hr"], load_lb)
        cp.level, cp.factors, cp.reasons = a.level, a.factors, a.reasons


def summarise(cps: list[Checkpoint]) -> dict:
    """Miles per level. The stretch between two checkpoints takes the *worse* of
    its two endpoints (conservative: a truck passes both)."""
    miles = {k: 0.0 for k in LEVEL_KEYS}
    unknown = 0.0
    weighted = 0.0
    known = 0.0
    segments = []
    for a, b in zip(cps, cps[1:]):
        length = b.mile - a.mile
        if a.level is None or b.level is None:
            level = None
            unknown += length
        else:
            level = max(a.level, b.level)
            miles[LEVEL_KEYS[level]] += length
            weighted += int(level) * length
            known += length
        segments.append({"from_mile": a.mile, "to_mile": b.mile, "level": None if level is None else int(level)})
    levels = [cp.level for cp in cps if cp.level is not None]
    return {
        "miles_by_level": {k: round(v, 1) for k, v in miles.items()},
        "unknown_miles": round(unknown, 1),
        "avg_risk": round(weighted / known, 3) if known else None,
        "max_level": int(max(levels)) if levels else None,
        "segments": segments,
    }


def ranking_key(summary: dict, total_elapsed_s: float) -> tuple:
    """Assessment order: fewest Severe miles → fewest High miles → lowest average
    risk → shortest time. "No Travel" is worse than Severe, so it is compared
    first (a route that is legally/physically unsafe never wins on a tie-break).
    Miles are rounded to 0.1 and avg risk to 0.01 so float noise can't decide."""
    m = summary["miles_by_level"]
    avg = summary["avg_risk"] if summary["avg_risk"] is not None else 99
    return (round(m["no_travel"], 1), round(m["severe"], 1), round(m["high"], 1), round(avg, 2), round(total_elapsed_s))


CRITERIA = [
    ("no_travel", "No-Travel miles"),
    ("severe", "Severe miles"),
    ("high", "High miles"),
    ("avg", "average risk"),
    ("time", "travel time"),
]


def explain(routes: list[dict], best_id: str) -> dict:
    """Why the winner won: for every other route, the first criterion that
    separated them (mirrors the lexicographic ranking exactly)."""
    best = next(r for r in routes if r["id"] == best_id)
    bk = best["_key"]
    comparisons = []
    for r in routes:
        if r["id"] == best_id:
            continue
        k = r["_key"]
        idx = next((i for i in range(len(bk)) if bk[i] != k[i]), len(bk) - 1)
        crit, label = CRITERIA[idx]
        if crit == "time":
            diff = (k[4] - bk[4]) / 60
            text = f"Same weather exposure as {r['name']}, but {abs(diff):.0f} min faster." if diff > 0 else f"Ties {r['name']} on every criterion."
        elif crit == "avg":
            text = f"Lower average risk than {r['name']} ({bk[3]:.2f} vs {k[3]:.2f}) with equal Severe/High miles."
        else:
            text = f"{bk[idx]:.0f} {label} vs {k[idx]:.0f} on {r['name']}."
        comparisons.append({"route_id": r["id"], "decided_by": crit, "text": text})

    fastest = min(routes, key=lambda r: r["timing"]["total_elapsed_s"])
    extra_min = (best["timing"]["total_elapsed_s"] - fastest["timing"]["total_elapsed_s"]) / 60
    if best["id"] == fastest["id"]:
        headline = f"{best['name']} is both the safest and the fastest option."
    else:
        headline = f"{best['name']} trades {extra_min:.0f} extra minutes for lower weather exposure than {fastest['name']}."
    return {"route_id": best_id, "headline": headline, "comparisons": comparisons}


def display_path(tl: Timeline, cps: list[Checkpoint], summary: dict) -> tuple[list, list]:
    """Down-sampled geometry for the map, plus the same path split into
    risk-coloured segments at checkpoint boundaries."""
    spacing = min(2000.0, max(100.0, tl.total_miles * METERS_PER_MILE / 1500))
    keep = decimate(tl.points, spacing)
    path = [
        [round(tl.points[i][0], 5), round(tl.points[i][1], 5), round(tl.miles[i], 2), round(tl.elapsed_s[i])]
        for i in keep
    ]
    segs = []
    pi = 0
    for seg in summary["segments"]:
        a, b = seg["from_mile"], seg["to_mile"]
        start = interpolate_along(tl.points, tl.miles, a)[0]
        end = interpolate_along(tl.points, tl.miles, b)[0]
        coords = [[round(start[0], 5), round(start[1], 5)]]
        while pi < len(path) and path[pi][2] <= a:
            pi += 1
        j = pi
        while j < len(path) and path[j][2] < b:
            coords.append([path[j][0], path[j][1]])
            j += 1
        coords.append([round(end[0], 5), round(end[1], 5)])
        segs.append({**seg, "coords": coords})
    return path, segs


def serialize_checkpoint(cp: Checkpoint) -> dict:
    return {
        "index": cp.index,
        "mile": round(cp.mile, 1),
        "lat": round(cp.lat, 5),
        "lng": round(cp.lng, 5),
        "eta": cp.eta.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "elapsed_s": round(cp.elapsed_s),
        "weather": cp.weather,
        "level": None if cp.level is None else int(cp.level),
        "level_label": "No forecast" if cp.level is None else RISK_LABELS[cp.level],
        "factors": cp.factors,
        "reasons": cp.reasons,
    }

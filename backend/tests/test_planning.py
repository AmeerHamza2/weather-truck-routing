from datetime import datetime, timezone

import pytest

from planner import planning
from planner.alternatives import has_spur
from planner.providers.routing import RawRoute, _parse_route
from planner.risk import Risk

from .fakes import osrm_route


def raw(waypoints):
    return _parse_route(osrm_route(waypoints))


def test_checkpoint_miles_includes_destination_and_drops_slivers():
    assert planning.checkpoint_miles(100, 25) == [0, 25, 50, 75, 100]
    assert planning.checkpoint_miles(102, 25) == [0, 25, 50, 75, 100, 102]
    assert planning.checkpoint_miles(100.2, 25) == [0, 25, 50, 75, 100.2]  # tiny sliver merged
    assert planning.checkpoint_miles(110, 25) == [0, 25, 50, 75, 100, 110]
    assert planning.checkpoint_miles(5, 10) == [0, 5]


def test_checkpoints_are_spaced_and_etas_increase():
    r = raw([(41.88, -87.63), (39.10, -94.58)])
    tl = planning.build_timeline(r, 65, apply_hos=True)
    dep = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
    cps = planning.place_checkpoints(tl, 50, dep)
    miles = [c.mile for c in cps]
    assert miles[0] == 0 and miles[-1] == pytest.approx(tl.total_miles, abs=1e-3)
    assert all(b - a <= 50 + 1e-6 for a, b in zip(miles, miles[1:]))
    assert all(b.eta > a.eta for a, b in zip(cps, cps[1:]))
    # 60 mph car time is below the 65 mph cap → truck time == car time here
    assert tl.drive_s[-1] == pytest.approx(r.car_duration_s)


def _cp(mile, level):
    c = planning.Checkpoint(0, mile, 0, 0, datetime.now(timezone.utc), 0)
    c.level = None if level is None else Risk(level)
    return c


def test_summary_uses_worse_endpoint_and_tracks_unknown():
    cps = [_cp(0, 0), _cp(25, 3), _cp(50, 0), _cp(75, None), _cp(90, 0)]
    s = planning.summarise(cps)
    assert s["miles_by_level"]["severe"] == 50  # both stretches touching the severe point
    assert s["miles_by_level"]["low"] == 0
    assert s["unknown_miles"] == 40
    assert s["avg_risk"] == 3.0
    assert s["max_level"] == 3


def _summary(nt=0, sev=0, high=0, avg=0.0):
    return {"miles_by_level": {"low": 0, "moderate": 0, "high": high, "severe": sev, "no_travel": nt}, "avg_risk": avg}


def test_ranking_order_matches_spec():
    k = planning.ranking_key
    # fewer severe beats fewer high and faster time
    assert k(_summary(sev=10, high=0), 1000) > k(_summary(sev=0, high=200), 9000)
    # then fewer high
    assert k(_summary(high=30, avg=0.1), 1000) > k(_summary(high=5, avg=2.0), 9000)
    # then lower avg risk
    assert k(_summary(avg=1.2), 1000) > k(_summary(avg=0.4), 9000)
    # then time
    assert k(_summary(avg=0.4), 9000) > k(_summary(avg=0.4), 1000)
    # no-travel is worse than any amount of severe
    assert k(_summary(nt=1), 1000) > k(_summary(sev=500), 1000)


def test_explain_names_deciding_criterion():
    routes = [
        {"id": "r0", "name": "Route A", "_key": (0, 40.0, 0, 1.5, 3600), "timing": {"total_elapsed_s": 3600}},
        {"id": "r1", "name": "Route B", "_key": (0, 0.0, 25.0, 1.0, 4200), "timing": {"total_elapsed_s": 4200}},
    ]
    e = planning.explain(routes, "r1")
    assert e["comparisons"][0]["decided_by"] == "severe"
    assert "10 extra minutes" in e["headline"]


def test_spur_detection():
    straight = raw([(40.0, -90.0), (40.0, -88.0)])
    out_and_back = raw([(40.0, -90.0), (40.0, -89.0), (40.5, -89.0), (40.0, -89.0), (40.0, -88.0)])
    assert not has_spur(straight)
    assert has_spur(out_and_back)


def test_parse_route_fallback_when_annotations_missing():
    r = osrm_route([(40.0, -90.0), (40.0, -89.0)])
    r["legs"][0]["annotation"] = {}
    parsed = _parse_route(r)
    assert len(parsed.seg_distance_m) == len(parsed.points) - 1
    assert sum(parsed.seg_car_seconds) == pytest.approx(r["duration"])


def test_polyline_roundtrip_and_sideways_point():
    from planner.geo import cumulative, haversine_m, sideways_point
    from planner.providers.routing import decode_polyline

    from .fakes import encode_polyline

    pts = [(31.5497, 74.3436), (30.1575, 71.5249), (24.8607, 67.0099)]
    decoded = decode_polyline(encode_polyline(pts))
    assert [c for p in decoded for c in p] == pytest.approx([c for p in pts for c in p], abs=1e-5)

    line = [(40.0, -90.0), (40.0, -88.0)]  # due east
    cum = cumulative([haversine_m(*line)])
    left = sideways_point(line, cum, 0.5, 10_000)
    assert left[0] > 40.0 and abs(left[1] + 89.0) < 1e-6  # left of eastbound = north
    assert haversine_m(left, (40.0, -89.0)) == pytest.approx(10_000, rel=0.01)

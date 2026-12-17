from datetime import timedelta

import pytest
import responses
from django.utils import timezone
from rest_framework.test import APIClient

from planner.geo import haversine_m

from . import fakes

CHI = {"lat": 41.8781, "lng": -87.6298, "label": "Chicago, IL"}
KC = {"lat": 39.0997, "lng": -94.5786, "label": "Kansas City, MO"}
MID = ((CHI["lat"] + KC["lat"]) / 2, (CHI["lng"] + KC["lng"]) / 2)


def storm_near_midpoint(lat, lng, ts):
    """50 mph winds within ~20 km of the straight-line midpoint (a storm cell)."""
    if haversine_m((lat, lng), MID) < 20_000:
        return {"wind": 50.0, "rain_mm": 0.0, "snow_cm": 0.0}
    return {"wind": 12.0, "rain_mm": 0.0, "snow_cm": 0.0}


@pytest.fixture
def client():
    return APIClient()


def body(**over):
    b = {
        "origin": CHI,
        "destination": KC,
        "departure": (timezone.now() + timedelta(hours=1)).isoformat(),
        "load_weight_lb": 40_000,
        "interval_mi": 25,
    }
    b.update(over)
    return b


@responses.activate
def test_plan_avoids_storm_and_explains(client):
    fakes.install(responses, storm_near_midpoint)
    r = client.post("/api/plan/", body(), format="json")
    assert r.status_code == 200, r.content
    data = r.json()
    routes = data["routes"]
    assert len(routes) == 3
    direct = min(routes, key=lambda x: x["timing"]["total_elapsed_s"])
    assert direct["risk"]["miles_by_level"]["no_travel"] > 0  # 50 mph + 40k lb > 30k
    best = next(x for x in routes if x["id"] == data["recommendation"]["route_id"])
    assert best["rank"] == 1 and best["id"] != direct["id"]
    assert best["risk"]["miles_by_level"]["no_travel"] == 0
    assert any(c["decided_by"] == "no_travel" for c in data["recommendation"]["comparisons"] if c["route_id"] == direct["id"])

    cps = best["checkpoints"]
    gaps = [b["mile"] - a["mile"] for a, b in zip(cps, cps[1:])]
    assert max(gaps) <= 25.1
    assert all(cp["weather"] and cp["level"] is not None for cp in cps)
    assert len(best["segments"]) == len(cps) - 1
    assert all(len(s["coords"]) >= 2 for s in best["segments"])
    mb = best["risk"]["miles_by_level"]
    assert sum(mb.values()) == pytest.approx(best["distance_mi"], abs=0.5)


@responses.activate
def test_light_load_is_not_no_travel(client):
    fakes.install(responses, storm_near_midpoint)
    data = client.post("/api/plan/", body(load_weight_lb=20_000), format="json").json()
    direct = min(data["routes"], key=lambda x: x["timing"]["total_elapsed_s"])
    assert direct["risk"]["miles_by_level"]["no_travel"] == 0
    assert direct["risk"]["miles_by_level"]["severe"] > 0  # 50 mph is Severe on its own


@responses.activate
def test_interval_changes_checkpoint_count(client):
    fakes.install(responses)
    n10 = len(client.post("/api/plan/", body(interval_mi=10), format="json").json()["routes"][0]["checkpoints"])
    n50 = len(client.post("/api/plan/", body(interval_mi=50), format="json").json()["routes"][0]["checkpoints"])
    assert n10 > 4 * n50 - 5


@responses.activate
def test_free_text_place_is_geocoded(client):
    fakes.install(responses)
    r = client.post("/api/plan/", body(origin="Chicago"), format="json")
    assert r.status_code == 200
    assert r.json()["origin"]["label"].startswith("Chicago")


@responses.activate
def test_heatmap_frames(client):
    fakes.install(responses, storm_near_midpoint)
    plan = client.post("/api/plan/", body(), format="json").json()
    paths = [[[p[0], p[1]] for p in r["path"]] for r in plan["routes"]]
    r = client.post("/api/heatmap/", {"paths": paths, "departure": plan["departure"], "load_weight_lb": 40_000}, format="json")
    assert r.status_code == 200, r.content
    h = r.json()
    n = len(h["cells"])
    assert 0 < n <= 220
    for layer in ("risk", "wind", "rain", "snow"):
        assert len(h["layers"][layer]) == 49 * n
    assert max(h["layers"]["risk"]) == 4.0  # the storm cell (load escalation → No Travel)


@pytest.mark.parametrize(
    "override,field",
    [
        ({"load_weight_lb": 0}, "load_weight_lb"),
        ({"interval_mi": 15}, "interval_mi"),
        ({"departure": "2000-01-01T00:00:00Z"}, "departure"),
        ({"origin": ""}, "origin"),
    ],
)
def test_validation_errors(client, override, field):
    r = client.post("/api/plan/", body(**override), format="json")
    assert r.status_code == 400
    err = r.json()["error"]
    assert err["code"] == "invalid_input" and field in err["details"]


def test_same_endpoints_rejected(client):
    r = client.post("/api/plan/", body(destination=CHI), format="json")
    assert r.status_code == 400 and r.json()["error"]["code"] == "same_endpoints"


@responses.activate
def test_no_route(client):
    import re

    responses.add(responses.GET, re.compile(r"https://router\.project-osrm\.org/.*"), status=400, json={"code": "NoRoute", "message": "Impossible route"})
    r = client.post("/api/plan/", body(), format="json")
    assert r.status_code == 422 and r.json()["error"]["code"] == "no_route"


@responses.activate
def test_upstream_down_is_502(client):
    import re

    responses.add(responses.GET, re.compile(r"https://router\.project-osrm\.org/.*"), status=503)
    r = client.post("/api/plan/", body(), format="json")
    assert r.status_code == 502 and r.json()["error"]["code"] == "upstream_unavailable"


@responses.activate
def test_geocode_prefers_cities_over_same_named_villages(client):
    import re

    village = {"geometry": {"coordinates": [72.9, 32.1]}, "properties": {"name": "Karachi", "state": "Punjab", "countrycode": "PK", "osm_key": "place", "osm_value": "village"}}
    city = {"geometry": {"coordinates": [67.01, 24.86]}, "properties": {"name": "Karachi", "state": "Sindh", "countrycode": "PK", "osm_key": "place", "osm_value": "city"}}
    responses.add(responses.GET, re.compile(r"https://photon\.komoot\.io/api/.*"), json={"features": [village, city]})
    results = client.get("/api/geocode/?q=Karachi").json()["results"]
    assert results[0]["label"] == "Karachi, Sindh, PK"
    assert results[0]["lat"] == 24.86


@responses.activate
def test_motorway_free_route_is_offered_and_bad_exclude_is_tolerated(client):
    fakes.install(responses)
    r = client.post("/api/plan/", body(), format="json")
    assert r.status_code == 200
    assert len(r.json()["routes"]) == 3
    urls = [c.request.url for c in responses.calls if "router.project-osrm.org" in c.request.url]
    assert any("exclude=motorway" in u for u in urls)
    assert any("exclude=toll" in u for u in urls)  # fake rejects it; planning still succeeds
    # screening is light (encoded polyline); only the 3 winners are fetched with annotations
    assert sum("annotations=" in u for u in urls) == 3


@responses.activate
def test_unsupported_exclude_is_remembered(client):
    fakes.install(responses)
    client.post("/api/plan/", body(), format="json")
    responses.calls.reset()
    client.post("/api/plan/", body(destination={"lat": 38.6, "lng": -90.2, "label": "St. Louis"}), format="json")
    urls = [c.request.url for c in responses.calls if "router.project-osrm.org" in c.request.url]
    assert not any("exclude=toll" in u for u in urls)


@responses.activate
def test_geocode_falls_back_to_nominatim_with_english_names(client):
    import re

    responses.add(responses.GET, re.compile(r"https://photon\.komoot\.io/api/.*"), status=404)
    responses.add(
        responses.GET,
        "https://nominatim.openstreetmap.org/search",
        json=[{"display_name": "Karachi Division, Sindh, Pakistan", "lat": "24.85", "lon": "67.02"}],
        match=[responses.matchers.query_param_matcher({"accept-language": "en"}, strict_match=False)],
    )
    results = client.get("/api/geocode/?q=Karachi").json()["results"]
    assert results == [{"label": "Karachi Division, Sindh, Pakistan", "lat": 24.85, "lng": 67.02}]


def test_referrer_policy_lets_map_tiles_identify_the_site(client):
    # "same-origin" makes OpenStreetMap serve "Access blocked" tiles.
    assert client.get("/api/health/").headers["Referrer-Policy"] == "strict-origin-when-cross-origin"

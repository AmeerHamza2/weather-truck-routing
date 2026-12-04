"""Deterministic stand-ins for OSRM and Open-Meteo, wired in with `responses`."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from urllib.parse import parse_qs, unquote, urlparse, urlsplit

import responses

from planner.geo import haversine_m

CAR_MPS = 60 * 1609.344 / 3600  # 60 mph


def _line(a, b, step_m=3000):
    d = haversine_m(a, b)
    n = max(1, int(d // step_m))
    return [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n) for k in range(n + 1)]


def osrm_route(waypoints):
    pts = []
    for a, b in zip(waypoints, waypoints[1:]):
        seg = _line(a, b)
        pts.extend(seg if not pts else seg[1:])
    dist = [haversine_m(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
    dur = [d / CAR_MPS for d in dist]
    return {
        "geometry": {"type": "LineString", "coordinates": [[lng, lat] for lat, lng in pts]},
        "legs": [{"annotation": {"distance": dist, "duration": dur}, "steps": [{"name": "Main St", "ref": "I 80", "distance": sum(dist)}]}],
        "distance": sum(dist),
        "duration": sum(dur),
    }


def encode_polyline(points, precision=5):
    out, plat, plng, f = [], 0, 0, 10**precision
    for lat, lng in points:
        ilat, ilng = round(lat * f), round(lng * f)
        for d in (ilat - plat, ilng - plng):
            v = ~(d << 1) if d < 0 else d << 1
            while v >= 0x20:
                out.append(chr((0x20 | (v & 0x1F)) + 63))
                v >>= 5
            out.append(chr(v + 63))
        plat, plng = ilat, ilng
    return "".join(out)


def _light(route):
    pts = [(lat, lng) for lng, lat in route["geometry"]["coordinates"]]
    return {"geometry": encode_polyline(pts), "legs": [{}], "distance": route["distance"], "duration": route["duration"]}


def _osrm_callback(request):
    parts = urlsplit(request.url)
    coord_str = unquote(parts.path.rsplit("/", 1)[-1])
    wps = [(float(c.split(",")[1]), float(c.split(",")[0])) for c in coord_str.split(";")]
    exclude = parse_qs(parts.query).get("exclude", [None])[0]
    if exclude == "motorway" and len(wps) == 2:
        # "old national highway": bows ~0.6° north of the direct line
        (a, b) = wps
        wps = [a, ((a[0] + b[0]) / 2 + 0.6, (a[1] + b[1]) / 2), b]
    elif exclude:
        return 400, {}, json.dumps({"code": "InvalidValue", "message": "Exclude flag combination is not supported."})
    route = osrm_route(wps)
    if parse_qs(parts.query).get("geometries", ["geojson"])[0] == "polyline":
        route = _light(route)
    return 200, {}, json.dumps({"code": "Ok", "routes": [route]})


def default_weather(lat, lng, ts):
    return {"wind": 10.0, "rain_mm": 0.0, "snow_cm": 0.0}


def make_weather_callback(fn=default_weather):
    def cb(request):
        q = parse_qs(urlparse(request.url).query)
        lats = [float(x) for x in q["latitude"][0].split(",")]
        lngs = [float(x) for x in q["longitude"][0].split(",")]
        start = datetime.strptime(q["start_hour"][0], "%Y-%m-%dT%H:%M").replace(tzinfo=timezone.utc).timestamp()
        end = datetime.strptime(q["end_hour"][0], "%Y-%m-%dT%H:%M").replace(tzinfo=timezone.utc).timestamp()
        times = list(range(int(start), int(end) + 1, 3600))
        out = []
        for lat, lng in zip(lats, lngs):
            rows = [fn(lat, lng, t) for t in times]
            out.append(
                {
                    "latitude": lat,
                    "longitude": lng,
                    "hourly": {
                        "time": times,
                        "wind_speed_10m": [r["wind"] for r in rows],
                        "wind_gusts_10m": [r["wind"] * 1.4 for r in rows],
                        "rain": [r["rain_mm"] for r in rows],
                        "showers": [0.0 for _ in rows],
                        "snowfall": [r["snow_cm"] for r in rows],
                        "temperature_2m": [40.0 for _ in rows],
                        "weather_code": [0 for _ in rows],
                    },
                }
            )
        body = out if len(out) > 1 else out[0]
        return 200, {}, json.dumps(body)

    return cb


def install(rsps: responses.RequestsMock, weather_fn=default_weather):
    rsps.add_callback(responses.GET, re.compile(r"https://router\.project-osrm\.org/route/v1/driving/.*"), callback=_osrm_callback)
    rsps.add_callback(responses.GET, re.compile(r"https://api\.open-meteo\.com/v1/forecast.*"), callback=make_weather_callback(weather_fn))
    rsps.add(
        responses.GET,
        re.compile(r"https://photon\.komoot\.io/api/.*"),
        json={"features": [{"geometry": {"coordinates": [-87.6298, 41.8781]}, "properties": {"name": "Chicago", "state": "Illinois", "countrycode": "US"}}]},
    )

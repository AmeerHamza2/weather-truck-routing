"""Run the API with *synthetic* providers (no internet needed).

    python -m tests.offline_server  [port]

Routes are straight-line polylines through OSRM-style via points, and the
weather is a storm system that drifts east over 48 h, so the heatmap slider,
risk colouring and recommendation can all be demoed / screenshot offline.
"""

from __future__ import annotations

import math
import os
import sys
import time

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ.setdefault("CACHE_BACKEND", "django.core.cache.backends.locmem.LocMemCache")

import django  # noqa: E402

django.setup()

import responses  # noqa: E402
from django.core.servers.basehttp import run  # noqa: E402
from django.core.wsgi import get_wsgi_application  # noqa: E402

from planner.geo import haversine_m  # noqa: E402

from . import fakes  # noqa: E402

T_START = time.time()


def drifting_storm(lat, lng, ts):
    hours = (ts - T_START) / 3600
    center = (40.3 + 0.02 * hours, -101.5 + 0.22 * hours)  # drifts ENE ~12 mph
    d_km = haversine_m((lat, lng), center) / 1000
    core = math.exp(-((d_km / 170) ** 2))
    band = math.exp(-(((d_km - 260) / 90) ** 2))  # rain band ahead of the core
    wind = 12 + 46 * core + 10 * band
    rain_mm = 3 * band * 25.4 * 0.3 + (8 * core if lat < 40.5 else 0)
    snow_cm = (5.5 * core) if lat >= 40.5 else 0.0
    return {"wind": round(wind, 1), "rain_mm": round(rain_mm, 2), "snow_cm": round(snow_cm, 2)}


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    mock = responses.RequestsMock(assert_all_requests_are_fired=False)
    mock.start()
    fakes.install(mock, drifting_storm)
    print(f"Offline API on http://127.0.0.1:{port} (synthetic routing + weather)")
    run("127.0.0.1", port, get_wsgi_application(), threading=True)


if __name__ == "__main__":
    main()

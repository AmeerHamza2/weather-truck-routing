"""Open-Meteo hourly forecast client.

* Many locations per request (Open-Meteo accepts comma-separated lat/lng lists),
  chunked and fetched in parallel.
* Only the hours we need are requested (``start_hour``/``end_hour``, UTC).
* Locations are snapped to a 0.05° grid (~5 km, finer than the forecast models'
  native resolution) so nearby checkpoints on different routes share one
  forecast, and so the per-location cache gets hits across requests.
* Units are requested as metric and converted here, explicitly:
  rain/showers mm → in, snowfall cm → in. Wind is requested in mph.

Precipitation semantics: Open-Meteo's ``rain``/``snowfall`` at hour H is the sum
over the *preceding* hour (H-1 → H) — i.e. already an "in/hr" rate. For a truck
passing at time t we therefore read the bucket that *contains* t (the first
hour >= t). Wind/gust/temperature are instantaneous and are linearly
interpolated between the two surrounding hours.
"""

from __future__ import annotations

import logging
import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone

from django.conf import settings
from django.core.cache import cache

from .http import cache_key, get_json

logger = logging.getLogger(__name__)

GRID_DEG = 0.05
CHUNK = 50
WORKERS = 4
WEATHER_TTL = 30 * 60
HOURLY_VARS = "wind_speed_10m,wind_gusts_10m,rain,showers,snowfall,temperature_2m,weather_code"
MM_PER_IN = 25.4
CM_PER_IN = 2.54


def snap(lat: float, lng: float) -> tuple[float, float]:
    return (round(round(lat / GRID_DEG) * GRID_DEG, 4), round(round(lng / GRID_DEG) * GRID_DEG, 4))


@dataclass
class Series:
    times: list[int]  # unix seconds, hourly
    wind: list[float]  # mph sustained
    gust: list[float]  # mph
    rain: list[float]  # in/hr (rain + showers)
    snow: list[float]  # in/hr snowfall
    temp: list[float]  # °F
    code: list[int]  # WMO weather code

    def to_cache(self) -> dict:
        return self.__dict__

    @classmethod
    def from_payload(cls, hourly: dict) -> "Series":
        def col(name, default=0.0):
            return [default if v is None else v for v in hourly.get(name, [])]

        rain_mm = [a + b for a, b in zip(col("rain"), col("showers"))]
        return cls(
            times=[int(t) for t in hourly.get("time", [])],
            wind=[float(v) for v in col("wind_speed_10m")],
            gust=[float(v) for v in col("wind_gusts_10m")],
            rain=[round(v / MM_PER_IN, 4) for v in rain_mm],
            snow=[round(v / CM_PER_IN, 4) for v in col("snowfall")],
            temp=[float(v) for v in col("temperature_2m")],
            code=[int(v) for v in col("weather_code", 0)],
        )

    def sample(self, t: float) -> dict | None:
        """Conditions at unix time ``t`` or None if outside the forecast window."""
        if not self.times or t < self.times[0] - 1800 or t > self.times[-1]:
            return None
        # Precip bucket containing t: first hour >= t.
        k = next((i for i, ht in enumerate(self.times) if ht >= t), len(self.times) - 1)
        # Instantaneous fields: linear interpolation between hours.
        j = max(0, min(len(self.times) - 2, k - 1)) if len(self.times) > 1 else 0
        if len(self.times) > 1:
            t0, t1 = self.times[j], self.times[j + 1]
            f = min(1.0, max(0.0, (t - t0) / (t1 - t0)))
        else:
            f = 0.0

        def lerp(arr):
            return arr[j] if len(arr) < 2 else arr[j] + (arr[j + 1] - arr[j]) * f

        return {
            "wind_mph": round(lerp(self.wind), 1),
            "gust_mph": round(lerp(self.gust), 1),
            "temp_f": round(lerp(self.temp), 1),
            "rain_in_hr": round(self.rain[k], 3),
            "snow_in_hr": round(self.snow[k], 2),
            "weather_code": self.code[k],
            "forecast_hour": self.times[k],
        }


def _window(start_ts: float, end_ts: float) -> tuple[str, str]:
    """Normalise the window (hour-aligned, end rounded up to 6 h) for cache hits."""
    start = int(start_ts // 3600) * 3600 - 3600
    end = int(math.ceil(end_ts / 21600.0)) * 21600 + 3600
    fmt = lambda ts: datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:00")  # noqa: E731
    return fmt(start), fmt(end)


def _base_url() -> tuple[str, dict]:
    if settings.OPEN_METEO_API_KEY:
        base = settings.OPEN_METEO_BASE_URL.replace("://api.", "://customer-api.")
        return base, {"apikey": settings.OPEN_METEO_API_KEY}
    return settings.OPEN_METEO_BASE_URL, {}


def _fetch_chunk(locs: list[tuple[float, float]], start_hour: str, end_hour: str) -> list[dict]:
    base, extra = _base_url()
    params = {
        "latitude": ",".join(f"{a:.4f}" for a, _ in locs),
        "longitude": ",".join(f"{b:.4f}" for _, b in locs),
        "hourly": HOURLY_VARS,
        "wind_speed_unit": "mph",
        "temperature_unit": "fahrenheit",
        "timezone": "GMT",
        "timeformat": "unixtime",
        "start_hour": start_hour,
        "end_hour": end_hour,
        **extra,
    }
    _, data = get_json(f"{base}/v1/forecast", params, provider="Weather service")
    items = data if isinstance(data, list) else [data]
    return [Series.from_payload(item.get("hourly", {})).to_cache() for item in items]


def fetch_series(locations: list[tuple[float, float]], start_ts: float, end_ts: float) -> dict[tuple[float, float], Series]:
    """Forecast series for each *snapped* location. Returns {snapped: Series}."""
    start_hour, end_hour = _window(start_ts, end_ts)
    unique = sorted({snap(*p) for p in locations})
    keys = {loc: cache_key("wx", [loc, start_hour, end_hour]) for loc in unique}
    hits = cache.get_many(list(keys.values()))
    result: dict[tuple[float, float], Series] = {}
    missing = []
    for loc in unique:
        cached_val = hits.get(keys[loc])
        if cached_val is not None:
            result[loc] = Series(**cached_val)
        else:
            missing.append(loc)

    if missing:
        chunks = [missing[i : i + CHUNK] for i in range(0, len(missing), CHUNK)]
        with ThreadPoolExecutor(max_workers=min(WORKERS, len(chunks))) as pool:
            fetched = list(pool.map(lambda c: _fetch_chunk(c, start_hour, end_hour), chunks))
        to_cache = {}
        for chunk, series_list in zip(chunks, fetched):
            for loc, s in zip(chunk, series_list):
                result[loc] = Series(**s)
                to_cache[keys[loc]] = s
        cache.set_many(to_cache, WEATHER_TTL)
        logger.info("weather: %d cached, %d fetched in %d request(s)", len(unique) - len(missing), len(missing), len(chunks))
    return result

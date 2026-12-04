"""Geocoding: Photon (typo-tolerant, good for autocomplete) with Nominatim as
fallback. Both are OpenStreetMap based and keyless. Results are cached."""

from __future__ import annotations

import logging
import re

from django.conf import settings

from ..errors import GeocodeError, UpstreamError
from .http import cached, get_json

logger = logging.getLogger(__name__)
GEOCODE_TTL = 7 * 24 * 3600
_LATLNG = re.compile(r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)\s*$")


def parse_latlng(text: str) -> tuple[float, float] | None:
    m = _LATLNG.match(text or "")
    if not m:
        return None
    lat, lng = float(m.group(1)), float(m.group(2))
    if -90 <= lat <= 90 and -180 <= lng <= 180:
        return lat, lng
    return None


def _photon_label(p: dict) -> str:
    parts = [p.get("name"), p.get("city") if p.get("city") != p.get("name") else None, p.get("state"), p.get("countrycode")]
    return ", ".join(x for x in parts if x)


def _photon(query: str, limit: int) -> list[dict]:
    _, data = get_json(
        f"{settings.PHOTON_BASE_URL}/api/",
        {"q": query, "limit": limit, "lang": "en"},
        provider="Geocoder",
    )
    out = []
    for f in data.get("features", []):
        lng, lat = f["geometry"]["coordinates"][:2]
        out.append({"label": _photon_label(f.get("properties", {})), "lat": float(lat), "lng": float(lng)})
    return out


def _nominatim(query: str, limit: int) -> list[dict]:
    _, data = get_json(
        f"{settings.NOMINATIM_BASE_URL}/search",
        {"q": query, "format": "jsonv2", "limit": limit, "addressdetails": 0},
        provider="Geocoder",
    )
    return [{"label": r.get("display_name", query), "lat": float(r["lat"]), "lng": float(r["lon"])} for r in data]


def search(query: str, limit: int = 5) -> list[dict]:
    query = (query or "").strip()
    if len(query) < 2:
        return []
    coords = parse_latlng(query)
    if coords:
        return [{"label": f"{coords[0]:.5f}, {coords[1]:.5f}", "lat": coords[0], "lng": coords[1]}]

    def produce():
        try:
            hits = _photon(query, limit)
            if hits:
                return hits
        except UpstreamError:
            logger.info("Photon failed, falling back to Nominatim")
        return _nominatim(query, limit)

    return cached("geo", {"q": query.lower(), "n": limit}, GEOCODE_TTL, produce) or []


def resolve(value) -> dict:
    """Accept {"lat","lng"[,"label"]} or free text; return {"label","lat","lng"}."""
    if isinstance(value, dict) and "lat" in value and "lng" in value:
        lat, lng = float(value["lat"]), float(value["lng"])
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            raise GeocodeError("Coordinates are out of range.")
        return {"label": value.get("label") or f"{lat:.4f}, {lng:.4f}", "lat": lat, "lng": lng}
    text = str(value or "").strip()
    hits = search(text, limit=1)
    if not hits:
        raise GeocodeError(f"Could not find '{text}'. Try 'City, State' or 'lat,lng'.")
    return hits[0]

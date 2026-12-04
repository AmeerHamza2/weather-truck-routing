"""Shared HTTP session: connection pooling, UA header, bounded retries on
transient upstream failures (429/5xx), and a response cache helper."""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from typing import Any, Callable

import requests
from django.conf import settings
from django.core.cache import cache
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from ..errors import UpstreamError

logger = logging.getLogger(__name__)
_local = threading.local()


def session() -> requests.Session:
    s = getattr(_local, "session", None)
    if s is None:
        s = requests.Session()
        retry = Retry(
            total=2,
            backoff_factor=0.6,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset({"GET"}),
            respect_retry_after_header=True,
        )
        adapter = HTTPAdapter(max_retries=retry, pool_connections=8, pool_maxsize=16)
        s.mount("https://", adapter)
        s.mount("http://", adapter)
        s.headers["User-Agent"] = settings.HTTP_USER_AGENT
        _local.session = s
    return s


def get_json(url: str, params: dict[str, Any] | None = None, *, provider: str, ok_statuses=(200,)) -> tuple[int, Any]:
    try:
        resp = session().get(url, params=params, timeout=settings.HTTP_TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        logger.warning("%s request failed: %s", provider, exc)
        raise UpstreamError(f"{provider} is unreachable right now. Please try again.") from exc
    if resp.status_code not in ok_statuses:
        logger.warning("%s returned HTTP %s: %s", provider, resp.status_code, resp.text[:300])
        raise UpstreamError(f"{provider} returned an error (HTTP {resp.status_code}).")
    try:
        return resp.status_code, resp.json()
    except ValueError as exc:
        raise UpstreamError(f"{provider} returned an unreadable response.") from exc


def cache_key(prefix: str, payload: Any) -> str:
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[:32]
    return f"{prefix}:{digest}"


def cached(prefix: str, payload: Any, ttl: int, producer: Callable[[], Any]) -> Any:
    key = cache_key(prefix, payload)
    hit = cache.get(key)
    if hit is not None:
        return hit
    value = producer()
    if value is not None:
        cache.set(key, value, ttl)
    return value

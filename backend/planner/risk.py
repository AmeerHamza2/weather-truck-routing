"""Weather risk classification — the assessment's rule table, as pure functions.

Levels are ordered integers so "worst of" is just ``max``:

    0 Low · 1 Moderate · 2 High · 3 Severe · 4 No Travel

Boundary convention: every band is half-open ``[lower, upper)`` so a value that
sits exactly on a shared boundary (e.g. 35 mph, 0.25 in/hr) is placed in the
*higher-risk* band. That is the conservative reading of an ambiguous table, with
one exception the table states explicitly: "No Travel" for rain/snow is
*strictly greater than* 1.00 / 3.0, so exactly 1.00 in/hr rain is Severe.

Wind uses the sustained 10 m wind speed (gusts are reported alongside but not
classified, because the table thresholds are sustained-wind thresholds).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum


class Risk(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self) -> str:
        return RISK_LABELS[self]


RISK_LABELS = {
    Risk.LOW: "Low",
    Risk.MODERATE: "Moderate",
    Risk.HIGH: "High",
    Risk.SEVERE: "Severe",
    Risk.NO_TRAVEL: "No Travel",
}

# Lower bound (inclusive) of Moderate, High, Severe for each condition.
WIND_MPH = (25.0, 35.0, 45.0)
WIND_NO_TRAVEL_MPH = 55.0  # >= 55
RAIN_IN_HR = (0.10, 0.25, 0.50)
RAIN_NO_TRAVEL_IN_HR = 1.00  # > 1.00
SNOW_IN_HR = (0.5, 1.0, 2.0)
SNOW_NO_TRAVEL_IN_HR = 3.0  # > 3.0

# Load rules
LOAD_NO_TRAVEL_WIND_MPH = 45.0  # 45–54 mph with load > 30,000 lb
LOAD_NO_TRAVEL_LB = 30_000
LOAD_SEVERE_WIND_MPH = 35.0  # 35–44 mph with load > 40,000 lb
LOAD_SEVERE_LB = 40_000


def _band(value: float, bounds: tuple[float, float, float]) -> Risk:
    moderate, high, severe = bounds
    if value >= severe:
        return Risk.SEVERE
    if value >= high:
        return Risk.HIGH
    if value >= moderate:
        return Risk.MODERATE
    return Risk.LOW


def classify_wind(mph: float) -> Risk:
    if mph >= WIND_NO_TRAVEL_MPH:
        return Risk.NO_TRAVEL
    return _band(mph, WIND_MPH)


def classify_rain(in_per_hr: float) -> Risk:
    if in_per_hr > RAIN_NO_TRAVEL_IN_HR:
        return Risk.NO_TRAVEL
    return _band(in_per_hr, RAIN_IN_HR)


def classify_snow(in_per_hr: float) -> Risk:
    if in_per_hr > SNOW_NO_TRAVEL_IN_HR:
        return Risk.NO_TRAVEL
    return _band(in_per_hr, SNOW_IN_HR)


def load_adjusted_wind(mph: float, load_lb: float) -> Risk:
    """Wind risk after the load rules. Load can only *raise* risk."""
    base = classify_wind(mph)
    if mph >= WIND_NO_TRAVEL_MPH:
        return Risk.NO_TRAVEL  # any load
    if mph >= LOAD_NO_TRAVEL_WIND_MPH and load_lb > LOAD_NO_TRAVEL_LB:
        return Risk.NO_TRAVEL
    if mph >= LOAD_SEVERE_WIND_MPH and load_lb > LOAD_SEVERE_LB:
        return max(base, Risk.SEVERE)
    return base


@dataclass
class Assessment:
    level: Risk
    factors: dict[str, int]  # condition -> level it produced
    reasons: list[str] = field(default_factory=list)
    load_escalated: bool = False


def assess(wind_mph: float, rain_in_hr: float, snow_in_hr: float, load_lb: float) -> Assessment:
    """Overall checkpoint risk = worst of (load-adjusted wind, rain, snow)."""
    wind_base = classify_wind(wind_mph)
    wind = load_adjusted_wind(wind_mph, load_lb)
    rain = classify_rain(rain_in_hr)
    snow = classify_snow(snow_in_hr)
    level = max(wind, rain, snow)

    reasons: list[str] = []
    if wind > Risk.LOW:
        msg = f"Wind {wind_mph:.0f} mph → {wind.label}"
        if wind > wind_base:
            msg += f" (load {load_lb:,.0f} lb raised it from {wind_base.label})"
        reasons.append(msg)
    if rain > Risk.LOW:
        reasons.append(f"Rain {rain_in_hr:.2f} in/hr → {rain.label}")
    if snow > Risk.LOW:
        reasons.append(f"Snow {snow_in_hr:.1f} in/hr → {snow.label}")

    return Assessment(
        level=level,
        factors={"wind": int(wind), "rain": int(rain), "snow": int(snow)},
        reasons=reasons,
        load_escalated=wind > wind_base,
    )


# ---------------------------------------------------------------------------
# Continuous score for the heatmap: same bands, but interpolated inside each
# band so the map shows gradients instead of hard steps. floor(score) always
# equals the discrete level, so colours never disagree with the rules.
# ---------------------------------------------------------------------------

def _continuous(value: float, edges: tuple[float, ...], level: Risk) -> float:
    """edges = (moderate, high, severe, no_travel). Interpolate inside the band."""
    if level == Risk.NO_TRAVEL:
        return 4.0
    lo = 0.0 if level == Risk.LOW else edges[int(level) - 1]
    hi = edges[int(level)]
    frac = 0.0 if hi <= lo else (value - lo) / (hi - lo)
    return int(level) + min(max(frac, 0.0), 0.999)


def continuous_score(wind_mph: float, rain_in_hr: float, snow_in_hr: float, load_lb: float) -> float:
    wind_level = load_adjusted_wind(wind_mph, load_lb)
    if wind_level > classify_wind(wind_mph):
        wind_score = float(wind_level)  # load escalation: snap to the escalated level
    else:
        wind_score = _continuous(wind_mph, (*WIND_MPH, WIND_NO_TRAVEL_MPH), wind_level)
    rain_score = _continuous(rain_in_hr, (*RAIN_IN_HR, RAIN_NO_TRAVEL_IN_HR), classify_rain(rain_in_hr))
    snow_score = _continuous(snow_in_hr, (*SNOW_IN_HR, SNOW_NO_TRAVEL_IN_HR), classify_snow(snow_in_hr))
    return round(max(wind_score, rain_score, snow_score), 3)

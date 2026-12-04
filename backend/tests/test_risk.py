import math

import pytest

from planner.risk import Risk, assess, classify_rain, classify_snow, classify_wind, continuous_score, load_adjusted_wind

L, M, H, S, N = Risk.LOW, Risk.MODERATE, Risk.HIGH, Risk.SEVERE, Risk.NO_TRAVEL


@pytest.mark.parametrize("mph,expected", [(0, L), (24.9, L), (25, M), (34.9, M), (35, H), (44.9, H), (45, S), (54.9, S), (55, N), (80, N)])
def test_wind_bands(mph, expected):
    assert classify_wind(mph) == expected


@pytest.mark.parametrize("rate,expected", [(0, L), (0.099, L), (0.10, M), (0.249, M), (0.25, H), (0.49, H), (0.50, S), (1.00, S), (1.001, N)])
def test_rain_bands(rate, expected):
    assert classify_rain(rate) == expected


@pytest.mark.parametrize("rate,expected", [(0, L), (0.49, L), (0.5, M), (0.99, M), (1.0, H), (1.99, H), (2.0, S), (3.0, S), (3.01, N)])
def test_snow_bands(rate, expected):
    assert classify_snow(rate) == expected


@pytest.mark.parametrize(
    "mph,load,expected",
    [
        (55, 1_000, N),          # >=55 → No Travel for any load
        (50, 30_000, S),         # 45–54 needs > 30,000 lb (strict)
        (50, 30_001, N),
        (45, 35_000, N),
        (40, 40_000, H),         # 35–44 needs > 40,000 lb (strict)
        (40, 40_001, S),
        (35, 80_000, S),
        (34.9, 80_000, M),       # below 35 → load rules don't apply
    ],
)
def test_load_rules(mph, load, expected):
    assert load_adjusted_wind(mph, load) == expected


def test_overall_is_worst_factor_and_explains_load():
    a = assess(wind_mph=40, rain_in_hr=0.3, snow_in_hr=0, load_lb=45_000)
    assert a.level == S and a.load_escalated
    assert a.factors == {"wind": 3, "rain": 2, "snow": 0}
    assert any("raised it from High" in r for r in a.reasons)


def test_calm_weather_is_low_with_no_reasons():
    a = assess(5, 0, 0, 80_000)
    assert a.level == L and a.reasons == []


@pytest.mark.parametrize("wind", [0, 10, 25, 30, 35, 44.9, 45, 54, 55, 70])
@pytest.mark.parametrize("rain", [0, 0.05, 0.1, 0.3, 0.75, 1.5])
@pytest.mark.parametrize("load", [10_000, 35_000, 45_000])
def test_continuous_score_never_disagrees_with_discrete_level(wind, rain, load):
    level = assess(wind, rain, 0, load).level
    assert math.floor(continuous_score(wind, rain, 0, load)) == int(level)

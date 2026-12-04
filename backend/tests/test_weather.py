from planner.providers.weather import Series

T0 = 1_800_000_000 - (1_800_000_000 % 3600)


def make():
    return Series.from_payload(
        {
            "time": [T0, T0 + 3600, T0 + 7200],
            "wind_speed_10m": [10, 30, 50],
            "wind_gusts_10m": [20, 40, 60],
            "rain": [0, 5.08, 25.4],  # mm
            "showers": [0, 1.27, None],
            "snowfall": [0, 2.54, 0],  # cm
            "temperature_2m": [30, 32, 34],
            "weather_code": [0, 61, 65],
        }
    )


def test_unit_conversion():
    s = make()
    assert s.rain == [0, 0.25, 1.0]  # (5.08 + 1.27) mm = 0.25 in
    assert s.snow == [0, 1.0, 0]


def test_precip_uses_bucket_containing_time_and_wind_interpolates():
    s = make()
    w = s.sample(T0 + 1800)  # halfway hour 0 → 1
    assert w["wind_mph"] == 20.0  # linear
    assert w["rain_in_hr"] == 0.25  # bucket ending at T0+3600
    assert w["snow_in_hr"] == 1.0
    assert s.sample(T0 + 3600)["rain_in_hr"] == 0.25


def test_out_of_window_returns_none():
    s = make()
    assert s.sample(T0 + 3 * 3600) is None
    assert s.sample(T0 - 7200) is None

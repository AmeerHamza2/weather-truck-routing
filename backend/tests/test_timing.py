import pytest

from planner.timing import HOUR, hos_elapsed, hos_stops, truck_segment_seconds


def test_speed_cap_only_slows_down():
    # 1609.344 m in 30 s = 120 mph car time → capped to 65 mph; slow segment unchanged
    out = truck_segment_seconds([1609.344, 1609.344], [30.0, 120.0], 65)
    assert out[0] == pytest.approx(3600 / 65)
    assert out[1] == 120.0


@pytest.mark.parametrize(
    "drive_h,elapsed_h",
    [
        (0, 0),
        (8, 8),             # break is taken *after* 8 h
        (9, 9.5),           # + 30 min break
        (11, 11.5),         # end of shift, rest not yet taken
        (12, 12 + 0.5 + 10),  # one full shift (break + 10 h rest) then 1 h
        (22, 22 + 0.5 + 10 + 0.5),
        (23, 23 + 2 * (0.5 + 10)),
    ],
)
def test_hos_elapsed(drive_h, elapsed_h):
    assert hos_elapsed(drive_h * HOUR) == pytest.approx(elapsed_h * HOUR)


def test_hos_stops():
    assert hos_stops(5 * HOUR) == {"rests_10h": 0, "breaks_30m": 0}
    assert hos_stops(10 * HOUR) == {"rests_10h": 0, "breaks_30m": 1}
    assert hos_stops(20 * HOUR) == {"rests_10h": 1, "breaks_30m": 2}

"""Truck travel-time model.

Routing APIs return passenger-car durations. A loaded truck is slower and a
driver must stop, so ETAs at checkpoints — and therefore *which forecast hour*
we read — would be wrong if we used the raw car time. Two adjustments:

1. Speed cap: each road segment takes at least ``distance / TRUCK_MAX_SPEED``
   (default 65 mph; many states cap trucks at 55–70).
2. FMCSA Hours-of-Service (simplified, property-carrying driver):
   - 30-minute break once 8 h of cumulative driving is reached,
   - 10-hour off-duty rest after 11 h of driving.
   The 14-hour on-duty window and the 70 h/8-day cap are ignored (they only
   matter for multi-day planning beyond the 48 h forecast horizon this app
   targets).
"""

from __future__ import annotations

from .geo import METERS_PER_MILE

HOUR = 3600.0
DRIVE_LIMIT_S = 11 * HOUR
BREAK_AFTER_S = 8 * HOUR
BREAK_S = 0.5 * HOUR
REST_S = 10 * HOUR


def truck_segment_seconds(distances_m: list[float], car_seconds: list[float], max_speed_mph: float) -> list[float]:
    max_mps = max_speed_mph * METERS_PER_MILE / 3600.0
    return [max(t, d / max_mps) for d, t in zip(distances_m, car_seconds)]


def hos_elapsed(drive_seconds: float) -> float:
    """Wall-clock seconds since departure after ``drive_seconds`` of driving."""
    if drive_seconds <= 0:
        return 0.0
    shifts_done = int(drive_seconds // DRIVE_LIMIT_S)
    in_shift = drive_seconds - shifts_done * DRIVE_LIMIT_S
    if in_shift == 0:  # arriving exactly at the end of a shift: no rest yet
        shifts_done -= 1
        in_shift = DRIVE_LIMIT_S
    elapsed = drive_seconds + shifts_done * (BREAK_S + REST_S)
    if in_shift > BREAK_AFTER_S:
        elapsed += BREAK_S
    return elapsed


def hos_stops(total_drive_seconds: float) -> dict[str, int]:
    shifts = int(total_drive_seconds // DRIVE_LIMIT_S)
    rem = total_drive_seconds - shifts * DRIVE_LIMIT_S
    if rem == 0 and shifts:
        shifts -= 1
        rem = DRIVE_LIMIT_S
    return {"rests_10h": shifts, "breaks_30m": shifts + (1 if rem > BREAK_AFTER_S else 0)}

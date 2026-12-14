"""Pure helpers shared by the integration and unit tests."""
from __future__ import annotations

from collections import deque

from .const import ETA_MIN_SAMPLES, ETA_SMOOTH_ALPHA, PROFILE_REMAINING_NONE


def linear_regression_rate(samples: deque[tuple[float, float]]) -> float | None:
    """Compute rate of change (units per minute) via linear regression."""
    n = len(samples)
    if n < ETA_MIN_SAMPLES:
        return None

    t0 = samples[0][0]
    sum_x = sum_y = sum_xx = sum_xy = 0.0
    for ts, val in samples:
        x = (ts - t0) / 60.0
        sum_x += x
        sum_y += val
        sum_xx += x * x
        sum_xy += x * val

    denom = n * sum_xx - sum_x * sum_x
    if abs(denom) < 1e-9:
        return None

    return (n * sum_xy - sum_x * sum_y) / denom


def smooth_value(
    previous: float | None,
    new: float,
    *,
    alpha: float = ETA_SMOOTH_ALPHA,
) -> float:
    """Exponentially smooth a numeric estimate."""
    if previous is None:
        return new
    return previous * (1.0 - alpha) + new * alpha


def probe_target_reached(
    current: float | int | None,
    target: float | int | None,
) -> bool:
    """Return True when a probe has a target and has reached/exceeded it."""
    if current is None or target is None:
        return False
    try:
        current_f = float(current)
        target_f = float(target)
    except (TypeError, ValueError):
        return False
    return target_f > 0 and current_f >= target_f


def normalize_profile_remaining(raw: int | float | None) -> int | None:
    """Convert GMG profileRemainingTime to seconds, or None if unset."""
    if raw is None:
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    if value <= 0 or value == PROFILE_REMAINING_NONE:
        return None
    return value

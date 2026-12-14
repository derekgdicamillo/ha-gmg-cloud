"""Pure helpers shared by the integration and unit tests."""
from __future__ import annotations

from collections import deque

from .const import ETA_MIN_SAMPLES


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

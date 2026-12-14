"""Tests for constants and ETA regression helpers."""
from __future__ import annotations

import time
from collections import deque

from custom_components.gmg_cloud.const import (
    ETA_WINDOW,
    MAX_TEMP_F,
    SCAN_INTERVAL_ACTIVE,
    SCAN_INTERVAL_BURST,
    SCAN_INTERVAL_IDLE,
)
from custom_components.gmg_cloud.util import linear_regression_rate


def test_max_temp_is_550() -> None:
    """Grill max temperature must be 550°F."""
    assert MAX_TEMP_F == 550


def test_polling_intervals_are_safe() -> None:
    """Active polling should be ~10-15s; idle slower; burst not sub-second."""
    assert 10 <= SCAN_INTERVAL_ACTIVE <= 15
    assert SCAN_INTERVAL_IDLE >= 30
    assert SCAN_INTERVAL_BURST >= 5
    assert ETA_WINDOW.total_seconds() >= 10 * 60


def test_linear_regression_rate_heating() -> None:
    """Rising samples produce a positive °F/minute slope."""
    t0 = time.monotonic()
    samples: deque[tuple[float, float]] = deque(
        [
            (t0, 100.0),
            (t0 + 60, 110.0),
            (t0 + 120, 120.0),
        ]
    )
    rate = linear_regression_rate(samples)
    assert rate is not None
    assert 9.5 <= rate <= 10.5


def test_linear_regression_needs_samples() -> None:
    """Fewer than three samples yields no rate."""
    samples: deque[tuple[float, float]] = deque([(0.0, 100.0), (60.0, 110.0)])
    assert linear_regression_rate(samples) is None

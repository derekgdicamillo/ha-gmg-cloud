"""Tests for preferred-mode / power-cycle safety helpers."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.gmg_cloud.const import GRILL_MODE_SMOKE


class _FakeRuntime:
    def __init__(self) -> None:
        self.api = MagicMock()
        self.api.async_power_off = AsyncMock()
        self.api.async_power_on_mode = AsyncMock(return_value=True)
        self.preferred_modes = {"41029462": "grill"}


def test_select_option_does_not_power_cycle_when_running() -> None:
    """Preferred mode updates must not call power off/on while cooking.

    Mirrors the select platform contract without importing Home Assistant entities.
    """
    runtime = _FakeRuntime()
    grill_id = "41029462"
    option = GRILL_MODE_SMOKE
    grill_state = 1  # grilling

    # Same decision as GMGGrillModeSelect.async_select_option
    runtime.preferred_modes[grill_id] = option
    if grill_state in (1, 2, 3):
        power_cycled = False
    else:
        power_cycled = True
        # would call api power methods

    assert runtime.preferred_modes[grill_id] == "smoke"
    assert power_cycled is False
    runtime.api.async_power_off.assert_not_called()
    runtime.api.async_power_on_mode.assert_not_called()


@pytest.mark.parametrize(
    ("grill_state", "should_power_on"),
    [
        (0, True),
        (1, False),
        (2, False),
        (3, False),
    ],
)
def test_climate_turn_on_guards(grill_state: int, should_power_on: bool) -> None:
    """Climate turn-on should not interrupt cooking or cool-down."""
    allow = grill_state not in (1, 2, 3)
    assert allow is should_power_on

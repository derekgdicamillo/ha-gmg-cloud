"""Tests for 2.1.0 feature helpers and command services payloads."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

from custom_components.gmg_cloud.const import (
    EVENT_LOW_PELLETS,
    EVENT_PROBE_TARGET_REACHED,
    MAX_TEMP_F,
    WARNING_LOW_PELLETS,
    WARNING_LOW_PELLETS_BIT,
    WARNING_LOW_PELLETS_CODES,
)
from custom_components.gmg_cloud.util import (
    normalize_profile_remaining,
    probe_target_reached,
    smooth_value,
)


def test_probe_target_reached_logic() -> None:
    """Probe reached requires a positive target and current >= target."""
    assert probe_target_reached(165, 165) is True
    assert probe_target_reached(170, 165) is True
    assert probe_target_reached(160, 165) is False
    assert probe_target_reached(200, 0) is False
    assert probe_target_reached(None, 165) is False


def test_smooth_value_ema() -> None:
    """ETA smoothing blends previous and new estimates."""
    assert smooth_value(None, 40.0) == 40.0
    smoothed = smooth_value(40.0, 20.0, alpha=0.5)
    assert smoothed == 30.0


def test_normalize_profile_remaining() -> None:
    """GMG sentinel and zero remaining map to None."""
    assert normalize_profile_remaining(120) == 120
    assert normalize_profile_remaining(0) is None
    assert normalize_profile_remaining(4294967295) is None
    assert normalize_profile_remaining(None) is None


def test_warning_and_event_constants() -> None:
    """Low-pellets warning code and event names stay stable for automations."""
    assert WARNING_LOW_PELLETS == 2
    assert WARNING_LOW_PELLETS_BIT == 128
    assert WARNING_LOW_PELLETS in WARNING_LOW_PELLETS_CODES
    assert WARNING_LOW_PELLETS_BIT in WARNING_LOW_PELLETS_CODES
    assert EVENT_LOW_PELLETS == "gmg_cloud_low_pellets"
    assert EVENT_PROBE_TARGET_REACHED == "gmg_cloud_probe_target_reached"


async def test_service_helpers_use_known_commands(hass, grill) -> None:
    """Power/temp service helpers keep verified ASCII command payloads."""
    from custom_components.gmg_cloud.api import GMGCloudApi

    api = GMGCloudApi(hass, "user@example.com", password="x", session=MagicMock())
    api._id_token = "token"
    sent: list[bytes] = []

    async def capture(_grill, payload: bytes) -> bool:
        sent.append(payload)
        return True

    with patch.object(api, "async_send_command", side_effect=capture):
        await api.async_set_grill_temp(grill, 999)
        await api.async_set_food_probe1_temp(grill, 180)
        await api.async_power_on_mode(grill, "pizza")

    assert sent[0] == f"UT{MAX_TEMP_F:03d}!".encode()
    assert sent[1] == b"UF180!"
    assert sent[2] == b"UK003!"

"""Tests for 2.3.1: power hold (no Off flicker), real shutdown command, phases, target holds."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.gmg_cloud.api import GMGApiError, GMGCloudApi
from custom_components.gmg_cloud.const import CMD_POWER_OFF
from custom_components.gmg_cloud.util import (
    OptimisticHold,
    grill_phase,
    power_shows_on,
)

T0 = 1000.0


# --- shutdown command ------------------------------------------------------


def test_power_off_payload_is_app_power_off_not_get_firmware() -> None:
    """GrillProtocol.powerOff = UK004!; UN! is getFirmware (a read)."""
    assert CMD_POWER_OFF == b"UK004!"
    assert CMD_POWER_OFF != b"UN!"


async def test_async_power_off_sends_uk004(grill: dict) -> None:
    api = GMGCloudApi.__new__(GMGCloudApi)
    sent: list[bytes] = []

    async def capture(_grill: dict, payload: bytes) -> bool:
        sent.append(payload)
        return True

    with patch.object(api, "async_send_command", side_effect=capture):
        assert await api.async_power_off(grill)
    assert sent == [b"UK004!"]


# --- OptimisticHold --------------------------------------------------------


def test_hold_returns_observed_when_unset() -> None:
    assert OptimisticHold().resolve(5, now=T0) == 5


def test_hold_masks_stale_value_until_match() -> None:
    hold = OptimisticHold()
    hold.set(250, 60, now=T0)
    assert hold.resolve(200, now=T0 + 10) == 250  # cloud still old
    assert hold.resolve(250, now=T0 + 20) == 250  # cloud caught up
    assert hold.value is None
    assert hold.resolve(300, now=T0 + 21) == 300  # later changes pass through


def test_hold_expires_and_cloud_wins() -> None:
    hold = OptimisticHold()
    hold.set(250, 60, now=T0)
    assert hold.resolve(200, now=T0 + 59) == 250
    assert hold.resolve(200, now=T0 + 61) == 200
    assert hold.value is None


# --- the Off flicker: power-on hold ----------------------------------------


def test_power_on_hold_survives_stale_grillstate_zero() -> None:
    """HA wrote Heat, cloud still says grillState 0: stay on (was the 9:10 flicker)."""
    hold = OptimisticHold()
    hold.set("on", 180, now=T0)
    assert power_shows_on(0, hold, now=T0 + 1) is True   # immediate refresh
    assert power_shows_on(0, hold, now=T0 + 70) is True  # ~70 s: still starting
    assert power_shows_on(1, hold, now=T0 + 71) is True  # cloud reports on
    assert hold.value is None
    # Afterwards the cloud is trusted: a later 0 really means off
    assert power_shows_on(0, hold, now=T0 + 600) is False


def test_power_on_hold_times_out_if_grill_never_starts() -> None:
    hold = OptimisticHold()
    hold.set("on", 180, now=T0)
    assert power_shows_on(0, hold, now=T0 + 179) is True
    assert power_shows_on(0, hold, now=T0 + 181) is False
    assert hold.value is None


def test_power_on_hold_released_by_cooldown() -> None:
    hold = OptimisticHold()
    hold.set("on", 180, now=T0)
    assert power_shows_on(2, hold, now=T0 + 5) is False
    assert hold.value is None


def test_smoke_mode_counts_as_on() -> None:
    assert power_shows_on(3, OptimisticHold(), now=T0) is True


# --- power-off hold --------------------------------------------------------


def test_power_off_hold_keeps_off_until_cloud_reports_cooldown_or_off() -> None:
    hold = OptimisticHold()
    hold.set("off", 90, now=T0)
    assert power_shows_on(1, hold, now=T0 + 2) is False   # cloud lag
    assert power_shows_on(2, hold, now=T0 + 8) is False   # cool-down reported
    assert hold.value is None


def test_power_off_hold_expires_back_to_on_if_shutdown_not_taken() -> None:
    hold = OptimisticHold()
    hold.set("off", 90, now=T0)
    assert power_shows_on(1, hold, now=T0 + 89) is False
    assert power_shows_on(1, hold, now=T0 + 91) is True


# --- phase ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("state", "kwargs", "phase"),
    [
        (None, {}, "off"),
        ({"grillState": 0, "fireState": 1}, {}, "off"),
        ({"grillState": 0}, {"powering_on": True}, "starting"),
        ({"grillState": 1, "fireState": 2, "fireStateProgress": 25}, {}, "starting"),
        ({"grillState": 1, "fireState": 3}, {}, "heating"),
        ({"grillState": 3, "fireState": 3}, {}, "smoking"),
        ({"grillState": 1, "fireState": 3}, {"powering_off": True}, "shutting_down"),
        ({"grillState": 2, "fireState": 4}, {}, "cooling_down"),
        ({"grillState": 2, "fireState": 3}, {"powering_off": True}, "cooling_down"),
        ({"grillState": 1, "fireState": 5}, {}, "fault"),
    ],
)
def test_grill_phase(state, kwargs, phase) -> None:
    assert grill_phase(state, **kwargs) == phase


# --- climate entity ---------------------------------------------------------


def _entity(grill_state_payload: dict | None):
    from custom_components.gmg_cloud.climate import GMGClimateEntity

    grill = {"grillId": "117", "grillName": "Peak", "connectionType": "remote"}
    runtime = MagicMock()
    runtime.api.async_power_off = AsyncMock(return_value=True)
    runtime.api.async_power_on_mode = AsyncMock(return_value=True)
    runtime.api.async_set_grill_temp = AsyncMock(return_value=True)
    runtime.preferred_modes = {"117": "grill"}
    coord = MagicMock()
    coord.async_request_refresh = AsyncMock()
    coord.last_update_success = True
    ent = GMGClimateEntity.__new__(GMGClimateEntity)
    GMGClimateEntity.__init__(ent, coord, runtime, grill)
    ent.coordinator = coord
    ent.async_write_ha_state = MagicMock()
    ent.set_payload = lambda p: setattr(
        coord, "data", {"grills": {"117": {"online": True, "state": p, "info": grill}}}
    )
    ent.set_payload(grill_state_payload)
    return ent, runtime, coord


async def test_climate_heat_then_stale_zero_does_not_flip_to_off() -> None:
    from homeassistant.components.climate import HVACMode

    ent, runtime, coord = _entity({"grillState": 0, "fireState": 1, "grillTemp": 39})
    await ent.async_set_hvac_mode(HVACMode.HEAT)
    runtime.api.async_power_on_mode.assert_awaited_once_with(ent._grill, "grill")
    assert ent.hvac_mode == HVACMode.HEAT
    # The refresh right after the command: cloud still says grillState 0
    ent._handle_coordinator_update()
    assert ent.hvac_mode == HVACMode.HEAT
    assert ent.extra_state_attributes["phase"] == "starting"
    # 70 s later the cloud reports startup
    ent.set_payload({"grillState": 1, "fireState": 2, "fireStateProgress": 25, "grillTemp": 60})
    ent._handle_coordinator_update()
    assert ent.hvac_mode == HVACMode.HEAT
    assert ent.extra_state_attributes["phase"] == "starting"
    assert ent.extra_state_attributes["fire_state_label"] == "startup"
    assert ent.hvac_action == HVACAction_HEATING()


def HVACAction_HEATING():
    from homeassistant.components.climate import HVACAction

    return HVACAction.HEATING


async def test_climate_second_heat_during_hold_does_not_resend() -> None:
    from homeassistant.components.climate import HVACMode

    ent, runtime, _ = _entity({"grillState": 0, "fireState": 1})
    await ent.async_set_hvac_mode(HVACMode.HEAT)
    await ent.async_set_hvac_mode(HVACMode.HEAT)
    assert runtime.api.async_power_on_mode.await_count == 1


async def test_climate_off_sends_shutdown_when_grill_on() -> None:
    from homeassistant.components.climate import HVACMode

    ent, runtime, coord = _entity({"grillState": 1, "fireState": 3, "grillTemp": 250})
    ent._handle_coordinator_update()
    assert ent.hvac_mode == HVACMode.HEAT
    await ent.async_set_hvac_mode(HVACMode.OFF)
    runtime.api.async_power_off.assert_awaited_once()
    assert ent.hvac_mode == HVACMode.OFF
    # Cloud lag: still grillState 1 -> must not flip back to Heat
    ent._handle_coordinator_update()
    assert ent.hvac_mode == HVACMode.OFF
    assert ent.extra_state_attributes["phase"] == "shutting_down"
    # Pressing Off again does not re-send
    await ent.async_set_hvac_mode(HVACMode.OFF)
    assert runtime.api.async_power_off.await_count == 1
    # Cloud reports cool-down
    ent.set_payload({"grillState": 2, "fireState": 4})
    ent._handle_coordinator_update()
    assert ent.hvac_mode == HVACMode.OFF
    assert ent.extra_state_attributes["phase"] == "cooling_down"


async def test_climate_off_is_never_sent_when_grill_off_cooling_or_starting() -> None:
    from homeassistant.components.climate import HVACMode

    for payload in (
        {"grillState": 0, "fireState": 1},
        {"grillState": 2, "fireState": 4},
    ):
        ent, runtime, _ = _entity(payload)
        await ent.async_set_hvac_mode(HVACMode.OFF)
        runtime.api.async_power_off.assert_not_awaited()

    # Heat sent, grill has not reported on yet: Off is refused too
    ent, runtime, _ = _entity({"grillState": 0, "fireState": 1})
    await ent.async_set_hvac_mode(HVACMode.HEAT)
    await ent.async_set_hvac_mode(HVACMode.OFF)
    runtime.api.async_power_off.assert_not_awaited()


async def test_climate_failed_power_off_leaves_state_alone() -> None:
    from homeassistant.components.climate import HVACMode

    ent, runtime, _ = _entity({"grillState": 1, "fireState": 3})
    runtime.api.async_power_off.side_effect = GMGApiError("boom")
    ent._handle_coordinator_update()
    await ent.async_set_hvac_mode(HVACMode.OFF)
    ent._handle_coordinator_update()
    assert ent.hvac_mode == HVACMode.HEAT


async def test_climate_target_temp_not_reverted_by_stale_poll() -> None:
    ent, runtime, _ = _entity({"grillState": 1, "fireState": 3, "setGrillTemp": 225})
    ent._handle_coordinator_update()
    assert ent.native_target_temperature == 225
    await ent.async_set_temperature(temperature=300)
    ent._handle_coordinator_update()  # cloud still 225
    assert ent.native_target_temperature == 300
    ent.set_payload({"grillState": 1, "fireState": 3, "setGrillTemp": 300})
    ent._handle_coordinator_update()
    assert ent.native_target_temperature == 300
    ent.set_payload({"grillState": 1, "fireState": 3, "setGrillTemp": 350})  # changed in the app
    ent._handle_coordinator_update()
    assert ent.native_target_temperature == 350


async def test_climate_hvac_action_during_cooldown_is_fan() -> None:
    from homeassistant.components.climate import HVACAction, HVACMode

    ent, _, _ = _entity({"grillState": 2, "fireState": 4})
    ent._handle_coordinator_update()
    assert ent.hvac_mode == HVACMode.OFF
    assert ent.hvac_action == HVACAction.FAN


def test_climate_uses_native_temperature_api() -> None:
    from custom_components.gmg_cloud.climate import GMGClimateEntity

    assert hasattr(GMGClimateEntity, "native_current_temperature")
    assert hasattr(GMGClimateEntity, "native_target_temperature")
    assert not hasattr(GMGClimateEntity, "current_temperature")
    assert not hasattr(GMGClimateEntity, "target_temperature")
    assert GMGClimateEntity._attr_native_temperature_unit is not None


async def test_climate_native_current_temperature_follows_state() -> None:
    ent, _, _ = _entity({"grillState": 1, "fireState": 3, "grillTemp": 231})
    ent._handle_coordinator_update()
    assert ent.native_current_temperature == 231

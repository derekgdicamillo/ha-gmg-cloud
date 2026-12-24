"""Tests for 2.4.1: warningCode 128 (0x80) as low-pellets cloud alias."""
from __future__ import annotations

import json
import threading
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from custom_components.gmg_cloud.const import (
    EVENT_LOW_PELLETS,
    KNOWN_ENUM_VALUES,
    WARNING_CODES,
    WARNING_FAN_DISCONNECT,
    WARNING_LOW_PELLETS,
    WARNING_LOW_PELLETS_BIT,
    WARNING_LOW_PELLETS_CODES,
)
from custom_components.gmg_cloud.discovery import FieldDiscovery

GRILL = {"grillId": "117", "grillName": "Peak", "connectionType": "remote"}
COMP = Path(__file__).resolve().parents[1] / "custom_components" / "gmg_cloud"


def _coord(state):
    coord = MagicMock()
    coord.last_update_success = True
    coord.data = {"grills": {"117": {"online": True, "state": state, "info": GRILL}}}
    return coord


def _make_warning_binary(state, *, warning_codes, event_type=None, event_warning_code=None):
    from custom_components.gmg_cloud.binary_sensor import GMGWarningBinarySensor

    coord = _coord(state)
    ent = GMGWarningBinarySensor.__new__(GMGWarningBinarySensor)
    GMGWarningBinarySensor.__init__(
        ent,
        coord,
        GRILL,
        key="low_pellets",
        translation_key="low_pellets",
        warning_codes=warning_codes,
        device_class=MagicMock(),
        icon_on="mdi:fire-alert",
        icon_off="mdi:fire",
        event_type=event_type,
        event_warning_code=event_warning_code,
    )
    ent.coordinator = coord
    ent.hass = MagicMock()
    ent.hass.bus.async_fire = MagicMock()
    ent.async_write_ha_state = MagicMock()
    return ent


def _make_warning_sensor(state):
    from custom_components.gmg_cloud.sensor import GMGWarningSensor

    coord = _coord(state)
    ent = GMGWarningSensor.__new__(GMGWarningSensor)
    GMGWarningSensor.__init__(ent, coord, GRILL)
    ent.coordinator = coord
    ent.async_write_ha_state = MagicMock()
    return ent


def test_manifest_version() -> None:
    assert json.loads((COMP / "manifest.json").read_text())["version"] == "2.4.1"


def test_warning_128_constants() -> None:
    """128 is the local low-pellets bit alias, mapped like enum 2."""
    assert WARNING_LOW_PELLETS_BIT == 128
    assert WARNING_LOW_PELLETS_BIT == 0x80
    assert WARNING_CODES[WARNING_LOW_PELLETS] == "low_pellets"
    assert WARNING_CODES[WARNING_LOW_PELLETS_BIT] == "low_pellets"
    assert WARNING_LOW_PELLETS_CODES == frozenset({2, 128})
    assert 128 in KNOWN_ENUM_VALUES["warningCode"]
    assert 2 in KNOWN_ENUM_VALUES["warningCode"]


@pytest.mark.parametrize(
    ("code", "label"),
    [
        (0, "none"),
        (2, "low_pellets"),
        (128, "low_pellets"),
        (5, "fan_disconnect"),
        (99, "unknown_99"),
    ],
)
def test_warning_sensor_maps_128(code, label) -> None:
    ent = _make_warning_sensor({"warningCode": code})
    ent._handle_coordinator_update()
    assert ent._attr_native_value == label
    assert ent.extra_state_attributes["warning_code"] == code


@pytest.mark.parametrize(
    ("code", "expected_on"),
    [
        (0, False),
        (2, True),
        (128, True),
        (3, False),
        (5, False),
        (130, False),  # not treated as a bitmask (2|128)
    ],
)
def test_low_pellets_binary_accepts_2_and_128(code, expected_on) -> None:
    """Cloud warningCode is enum/alias matching, not bit masking."""
    ent = _make_warning_binary(
        {"warningCode": code},
        warning_codes=WARNING_LOW_PELLETS_CODES,
        event_type=EVENT_LOW_PELLETS,
        event_warning_code=WARNING_LOW_PELLETS,
    )
    ent._handle_coordinator_update()
    assert ent._attr_is_on is expected_on


def test_low_pellets_event_fires_for_128_with_canonical_code() -> None:
    ent = _make_warning_binary(
        {"warningCode": 0},
        warning_codes=WARNING_LOW_PELLETS_CODES,
        event_type=EVENT_LOW_PELLETS,
        event_warning_code=WARNING_LOW_PELLETS,
    )
    ent._handle_coordinator_update()
    ent.hass.bus.async_fire.assert_not_called()

    ent.coordinator = _coord({"warningCode": 128})
    ent._handle_coordinator_update()
    ent.hass.bus.async_fire.assert_called_once()
    args, kwargs = ent.hass.bus.async_fire.call_args
    assert args[0] == EVENT_LOW_PELLETS
    payload = args[1] if len(args) > 1 else kwargs.get("event_data") or kwargs
    if not isinstance(payload, dict):
        payload = args[1]
    assert payload["warning_code"] == WARNING_LOW_PELLETS
    assert payload["raw_warning_code"] == 128
    assert payload["grill_id"] == "117"


def test_other_warning_binaries_still_exact_match() -> None:
    ent = _make_warning_binary(
        {"warningCode": WARNING_FAN_DISCONNECT},
        warning_codes=frozenset({WARNING_FAN_DISCONNECT}),
    )
    ent._handle_coordinator_update()
    assert ent._attr_is_on is True

    ent.coordinator = _coord({"warningCode": 128})
    ent._handle_coordinator_update()
    assert ent._attr_is_on is False


def test_discovery_does_not_flag_warning_128() -> None:
    hass = MagicMock()
    hass.loop_thread_id = threading.get_ident()
    discovery = FieldDiscovery(hass, "entry1")
    with patch("custom_components.gmg_cloud.discovery.ir") as ir_mock:
        ir_mock.IssueSeverity = MagicMock(WARNING="warning")
        ir_mock.async_create_issue = MagicMock()
        discovery.observe_state({"warningCode": 128, "grillTemp": 225})
        assert "warningCode" not in discovery.unknown_enums
        ir_mock.async_create_issue.assert_not_called()


def test_cleanup_deletes_unknown_enum_warning_128() -> None:
    hass = MagicMock()
    discovery = FieldDiscovery(hass, "e1")
    with patch("custom_components.gmg_cloud.discovery.ir") as ir_mock:
        registry = MagicMock()
        registry.issues = {}
        ir_mock.async_get.return_value = registry
        discovery.async_cleanup_resolved_issues()
        deleted = {c.args[2] for c in ir_mock.async_delete_issue.call_args_list}
    assert "unknown_enum_warningCode_128" in deleted
    assert "unknown_enum_warningCode_2" in deleted

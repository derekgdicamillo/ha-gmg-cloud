"""Tests for 2.4.0: Fire progress sensor and Cook profile paused binary sensor."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from custom_components.gmg_cloud.util import fire_progress, profile_paused

GRILL = {"grillId": "117", "grillName": "Peak", "connectionType": "remote"}
COMP = Path(__file__).resolve().parents[1] / "custom_components" / "gmg_cloud"


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        (None, None),
        ({}, None),
        ({"grillState": 0, "fireStateProgress": 40}, None),  # off -> unknown
        ({"grillState": 1, "fireState": 2, "fireStateProgress": 25}, 25),
        ({"grillState": 2, "fireState": 4, "fireStateProgress": 60}, 60),
        ({"grillState": 1, "fireState": 3, "fireStateProgress": 0}, 0),
        ({"grillState": 1, "fireStateProgress": 150}, 100),
        ({"grillState": 1, "fireStateProgress": -5}, 0),
        ({"grillState": 1, "fireStateProgress": 33.7}, 33),
        ({"grillState": 1}, None),
        ({"grillState": 1, "fireStateProgress": "x"}, None),
        ({"grillState": 1, "fireStateProgress": True}, None),
    ],
)
def test_fire_progress(state, expected) -> None:
    assert fire_progress(state) == expected


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        (None, None),
        ({"curProfilePaused": 0}, False),
        ({"curProfilePaused": 1}, True),
        ({"curProfilePaused": True}, True),
        ({"grillState": 1}, False),
        ({"curProfilePaused": "bad"}, None),
    ],
)
def test_profile_paused(state, expected) -> None:
    assert profile_paused(state) == expected


def _coord(state):
    coord = MagicMock()
    coord.last_update_success = True
    coord.data = {"grills": {"117": {"online": True, "state": state, "info": GRILL}}}
    return coord


def _make(cls, state):
    ent = cls.__new__(cls)
    cls.__init__(ent, _coord(state), GRILL)
    ent.coordinator = _coord(state)
    ent.async_write_ha_state = MagicMock()
    return ent


def test_fire_progress_sensor_entity() -> None:
    from custom_components.gmg_cloud.sensor import GMGFireProgressSensor

    ent = _make(GMGFireProgressSensor, {"grillState": 1, "fireState": 2, "fireStateProgress": 25})
    ent._handle_coordinator_update()
    assert ent._attr_native_value == 25
    assert ent._attr_native_unit_of_measurement == "%"
    assert ent._attr_unique_id == "gmg_cloud_117_fire_progress"
    assert ent._attr_translation_key == "fire_progress"
    # Normal entity, enabled by default
    assert getattr(GMGFireProgressSensor, "_attr_entity_category", None) is None
    assert getattr(GMGFireProgressSensor, "_attr_entity_registry_enabled_default", True) is True

    ent.coordinator = _coord({"grillState": 0, "fireStateProgress": 25})
    ent._handle_coordinator_update()
    assert ent._attr_native_value is None


def test_profile_paused_binary_sensor_entity() -> None:
    from custom_components.gmg_cloud.binary_sensor import GMGProfilePausedSensor

    ent = _make(GMGProfilePausedSensor, {"curProfilePaused": 1, "curProfileId": 4})
    ent._handle_coordinator_update()
    assert ent._attr_is_on is True
    assert ent.icon == "mdi:pause-circle"
    assert ent._attr_unique_id == "gmg_cloud_117_profile_paused"
    assert ent._attr_translation_key == "cook_profile_paused"
    assert getattr(GMGProfilePausedSensor, "_attr_entity_category", None) is None
    assert getattr(GMGProfilePausedSensor, "_attr_entity_registry_enabled_default", True) is True

    ent.coordinator = _coord({"curProfilePaused": 0})
    ent._handle_coordinator_update()
    assert ent._attr_is_on is False
    assert ent.icon == "mdi:play-circle-outline"


@pytest.mark.parametrize("fname", ["strings.json", "translations/en.json"])
def test_new_entity_names_translated(fname) -> None:
    data = json.loads((COMP / fname).read_text())
    assert data["entity"]["sensor"]["fire_progress"]["name"] == "Fire progress"
    assert data["entity"]["binary_sensor"]["cook_profile_paused"]["name"] == "Cook profile paused"


def test_manifest_version_at_least_2_4_0() -> None:
    # Current cut version is asserted in test_2_4_1; keep a floor check here.
    version = json.loads((COMP / "manifest.json").read_text())["version"]
    major, minor, *_ = (int(p) for p in version.split("."))
    assert (major, minor) >= (2, 4)

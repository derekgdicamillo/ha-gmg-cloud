"""Shared fixtures for GMG Cloud tests."""
from __future__ import annotations

import sys
from collections.abc import Callable
from typing import Any
from unittest.mock import MagicMock

import pytest

# Stub Home Assistant before any integration import.
for _name in (
    "homeassistant",
    "homeassistant.components",
    "homeassistant.components.binary_sensor",
    "homeassistant.components.climate",
    "homeassistant.components.diagnostics",
    "homeassistant.components.number",
    "homeassistant.components.select",
    "homeassistant.components.sensor",
    "homeassistant.config_entries",
    "homeassistant.const",
    "homeassistant.core",
    "homeassistant.data_entry_flow",
    "homeassistant.exceptions",
    "homeassistant.helpers",
    "homeassistant.helpers.aiohttp_client",
    "homeassistant.helpers.config_validation",
    "homeassistant.helpers.device_registry",
    "homeassistant.helpers.entity",
    "homeassistant.helpers.entity_platform",
    "homeassistant.helpers.issue_registry",
    "homeassistant.helpers.update_coordinator",
):
    sys.modules.setdefault(_name, MagicMock())

# Concrete values needed by integration imports.
_const = sys.modules["homeassistant.const"]
_const.CONF_EMAIL = "email"
_const.CONF_PASSWORD = "password"
_const.ATTR_TEMPERATURE = "temperature"
_const.UnitOfTemperature = MagicMock(FAHRENHEIT="°F")
_const.UnitOfTime = MagicMock(MINUTES="min")
_const.Platform = MagicMock(
    BINARY_SENSOR="binary_sensor",
    CLIMATE="climate",
    NUMBER="number",
    SELECT="select",
    SENSOR="sensor",
)
_const.EntityCategory = MagicMock(DIAGNOSTIC="diagnostic")

_exc = sys.modules["homeassistant.exceptions"]
_exc.ConfigEntryAuthFailed = type("ConfigEntryAuthFailed", (Exception,), {})
_exc.ConfigEntryNotReady = type("ConfigEntryNotReady", (Exception,), {})
_exc.ConfigEntryError = type("ConfigEntryError", (Exception,), {})
_exc.HomeAssistantError = type("HomeAssistantError", (Exception,), {})

_ir = sys.modules["homeassistant.helpers.issue_registry"]
_ir.IssueSeverity = MagicMock(WARNING="warning", ERROR="error")
_ir.create_issue = MagicMock()
_ir.async_create_issue = MagicMock()
_ir.async_delete_issue = MagicMock()

class _DataUpdateCoordinator:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    def __class_getitem__(cls, item):  # noqa: ANN001
        return cls


class _CoordinatorEntity:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    def __class_getitem__(cls, item):  # noqa: ANN001
        return cls


_coord = sys.modules["homeassistant.helpers.update_coordinator"]
_coord.UpdateFailed = type("UpdateFailed", (Exception,), {})
_coord.DataUpdateCoordinator = _DataUpdateCoordinator
_coord.CoordinatorEntity = _CoordinatorEntity

_core = sys.modules["homeassistant.core"]
_core.HomeAssistant = type("HomeAssistant", (), {})
_core.callback = lambda f: f

class _ConfigEntry:
    """Subscriptable ConfigEntry stand-in for typing aliases."""

    def __class_getitem__(cls, item):  # noqa: ANN001
        return cls


_ce = sys.modules["homeassistant.config_entries"]
_ce.ConfigEntry = _ConfigEntry
_ce.SOURCE_IMPORT = "import"


class _ClimateEntity:
    """Plain stand-in for the HA ClimateEntity base."""

    def async_write_ha_state(self) -> None:
        pass


class _HVACMode:
    OFF = "off"
    HEAT = "heat"


class _HVACAction:
    OFF = "off"
    HEATING = "heating"
    FAN = "fan"
    IDLE = "idle"


class _SensorEntity:
    """Plain stand-in for SensorEntity."""

    def async_write_ha_state(self) -> None:
        pass


class _BinarySensorEntity:
    """Plain stand-in for BinarySensorEntity."""

    def async_write_ha_state(self) -> None:
        pass


_const.PERCENTAGE = "%"
_sensor = sys.modules["homeassistant.components.sensor"]
_sensor.SensorEntity = _SensorEntity
_bsensor = sys.modules["homeassistant.components.binary_sensor"]
_bsensor.BinarySensorEntity = _BinarySensorEntity

_climate = sys.modules["homeassistant.components.climate"]
_climate.ClimateEntity = _ClimateEntity
_climate.HVACMode = _HVACMode
_climate.HVACAction = _HVACAction
_climate.ClimateEntityFeature = MagicMock(TARGET_TEMPERATURE=1, TURN_ON=2, TURN_OFF=4)


class FakeHass:
    """Minimal Home Assistant stand-in for API executor jobs."""

    async def async_add_executor_job(
        self, func: Callable[..., Any], *args: Any
    ) -> Any:
        """Run the callable inline."""
        return func(*args)


@pytest.fixture
def hass() -> FakeHass:
    """Return a fake hass object."""
    return FakeHass()


@pytest.fixture
def grill() -> dict[str, Any]:
    """Sample grill metadata."""
    return {
        "grillId": "41029462",
        "grillName": "Peak",
        "connectionType": "remote",
        "bleName": "GMG Peak",
    }


@pytest.fixture
def grill_state() -> dict[str, Any]:
    """Sample online grill state payload."""
    return {
        "grillTemp": 225,
        "setGrillTemp": 250,
        "foodTemp": 140,
        "foodTemp2": 0,
        "setFoodTemp": 165,
        "setFoodTemp2": 0,
        "grillState": 1,
        "grillMode": 1,
        "fireState": 3,
        "fireStateProgress": 0,
        "warningCode": 0,
        "firmwareVersion": "1.2.3",
        "lastUpdated": "2026-02-08T06:36:20.744505113Z",
        "curProfileId": 0,
        "curProfilePaused": 0,
    }

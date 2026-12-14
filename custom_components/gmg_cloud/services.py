"""Domain services for GMG Cloud."""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr

from .const import (
    DOMAIN,
    GRILL_MODE_OFF,
    GRILL_MODES,
    MAX_PROBE_TEMP_F,
    MAX_TEMP_F,
    MIN_PROBE_TEMP_F,
    MIN_TEMP_F,
)

_LOGGER = logging.getLogger(__name__)

ATTR_TEMPERATURE = "temperature"
ATTR_PROBE = "probe"
ATTR_MODE = "mode"

SERVICE_SET_GRILL_TEMPERATURE = "set_grill_temperature"
SERVICE_SET_PROBE_TARGET = "set_probe_target"
SERVICE_SET_POWER_MODE = "set_power_mode"
SERVICE_REFRESH = "refresh"
SERVICE_EXPORT_CAPTURE = "export_capture"

# Device-targeted services use device_id lists from the UI target selector.
_DEVICE_IDS = {vol.Required("device_id"): vol.All(cv.ensure_list, [cv.string])}

SET_GRILL_TEMP_SCHEMA = vol.Schema(
    {
        **_DEVICE_IDS,
        vol.Required(ATTR_TEMPERATURE): vol.All(
            vol.Coerce(int), vol.Range(min=MIN_TEMP_F, max=MAX_TEMP_F)
        ),
    }
)

SET_PROBE_TARGET_SCHEMA = vol.Schema(
    {
        **_DEVICE_IDS,
        vol.Required(ATTR_PROBE): vol.All(vol.Coerce(int), vol.In([1, 2])),
        vol.Required(ATTR_TEMPERATURE): vol.All(
            vol.Coerce(int), vol.Range(min=MIN_PROBE_TEMP_F, max=MAX_PROBE_TEMP_F)
        ),
    }
)

SET_POWER_MODE_SCHEMA = vol.Schema(
    {
        **_DEVICE_IDS,
        vol.Required(ATTR_MODE): vol.In([*GRILL_MODES, GRILL_MODE_OFF]),
    }
)

REFRESH_SCHEMA = vol.Schema(dict(_DEVICE_IDS))

# Entry-level service (no device required); falls back to the only loaded entry.
EXPORT_CAPTURE_SCHEMA = vol.Schema(
    {vol.Optional("config_entry_id"): cv.string}
)


def _runtime_for_device(hass: HomeAssistant, device_id: str) -> tuple[Any, dict[str, Any]]:
    """Resolve runtime data and grill dict for a device_id."""
    from . import GMGCloudData

    device = dr.async_get(hass).async_get(device_id)
    if device is None:
        raise HomeAssistantError(f"Unknown device_id: {device_id}")

    grill_id: str | None = None
    for domain, identifier in device.identifiers:
        if domain == DOMAIN:
            grill_id = identifier
            break
    if not grill_id:
        raise HomeAssistantError(f"Device {device_id} is not a GMG grill")

    data: GMGCloudData | None = None
    for config_entry_id in device.config_entries:
        candidate = hass.config_entries.async_get_entry(config_entry_id)
        if (
            candidate
            and candidate.domain == DOMAIN
            and getattr(candidate, "runtime_data", None) is not None
        ):
            data = candidate.runtime_data
            break
    if data is None:
        raise HomeAssistantError("GMG Cloud entry is not loaded for this device")

    for grill in data.grills:
        if grill.get("grillId") == grill_id:
            return data, grill
    raise HomeAssistantError(f"Grill {grill_id} not found in config entry")


async def _async_set_grill_temperature(hass: HomeAssistant, call: ServiceCall) -> None:
    """Set grill target temperature via UT{NNN}!."""
    temp = call.data[ATTR_TEMPERATURE]
    for device_id in call.data["device_id"]:
        data, grill = _runtime_for_device(hass, device_id)
        await data.api.async_set_grill_temp(grill, temp)
        data.coordinator.trigger_burst()
        await data.coordinator.async_request_refresh()


async def _async_set_probe_target(hass: HomeAssistant, call: ServiceCall) -> None:
    """Set food probe target via UF/Uf commands."""
    probe = call.data[ATTR_PROBE]
    temp = call.data[ATTR_TEMPERATURE]
    for device_id in call.data["device_id"]:
        data, grill = _runtime_for_device(hass, device_id)
        if probe == 1:
            await data.api.async_set_food_probe1_temp(grill, temp)
        else:
            await data.api.async_set_food_probe2_temp(grill, temp)
        data.coordinator.trigger_burst()
        await data.coordinator.async_request_refresh()


async def _async_set_power_mode(hass: HomeAssistant, call: ServiceCall) -> None:
    """Power on in a mode, or power off — without fighting cool-down."""
    mode = call.data[ATTR_MODE]
    for device_id in call.data["device_id"]:
        data, grill = _runtime_for_device(hass, device_id)
        grill_id = grill.get("grillId")
        state = None
        if data.coordinator.data:
            live = data.coordinator.data.get("grills", {}).get(grill_id)
            if live:
                state = live.get("state")
        grill_state = int((state or {}).get("grillState", 0) or 0)

        if mode == GRILL_MODE_OFF:
            if grill_state == 0:
                continue
            if grill_state == 2:
                _LOGGER.info(
                    "Grill %s already cooling down; not sending power off again",
                    grill_id,
                )
                continue
            await data.api.async_power_off(grill)
        else:
            if grill_state in (1, 3):
                _LOGGER.info(
                    "Grill %s already running; updating preferred mode only", grill_id
                )
                if grill_id:
                    data.preferred_modes[grill_id] = mode
                continue
            if grill_state == 2:
                raise HomeAssistantError(
                    f"Grill {grill_id} is cooling down; refusing power on"
                )
            if grill_id:
                data.preferred_modes[grill_id] = mode
            await data.api.async_power_on_mode(grill, mode)

        data.coordinator.trigger_burst()
        await data.coordinator.async_request_refresh()


async def _async_refresh(hass: HomeAssistant, call: ServiceCall) -> None:
    """Force an immediate coordinator refresh for the device's entry."""
    seen: set[int] = set()
    for device_id in call.data["device_id"]:
        data, _grill = _runtime_for_device(hass, device_id)
        coord_id = id(data.coordinator)
        if coord_id in seen:
            continue
        seen.add(coord_id)
        await data.coordinator.async_request_refresh()


def _runtime_for_entry(hass: HomeAssistant, entry_id: str | None) -> Any:
    """Resolve runtime data for a config entry id (or the sole loaded entry)."""
    if entry_id:
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.domain != DOMAIN or entry.runtime_data is None:
            raise HomeAssistantError(f"GMG Cloud entry not loaded: {entry_id}")
        return entry.runtime_data

    loaded = [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if getattr(entry, "runtime_data", None) is not None
    ]
    if not loaded:
        raise HomeAssistantError("No loaded GMG Cloud config entry")
    if len(loaded) > 1:
        raise HomeAssistantError(
            "Multiple GMG Cloud entries loaded; pass config_entry_id"
        )
    return loaded[0].runtime_data


async def _async_export_capture(hass: HomeAssistant, call: ServiceCall) -> None:
    """Copy the current capture JSONL to a timestamped snapshot under config."""
    data = _runtime_for_entry(hass, call.data.get("config_entry_id"))
    capture = data.capture
    if capture is None:
        raise HomeAssistantError("Capture recorder is not available")

    path = await hass.async_add_executor_job(capture.export_snapshot)
    _LOGGER.info("Exported GMG capture snapshot to %s", path)


@callback
def async_register_services(hass: HomeAssistant) -> None:
    """Register domain services once."""
    if hass.services.has_service(DOMAIN, SERVICE_SET_GRILL_TEMPERATURE):
        return

    async def handle_set_grill_temperature(call: ServiceCall) -> None:
        await _async_set_grill_temperature(hass, call)

    async def handle_set_probe_target(call: ServiceCall) -> None:
        await _async_set_probe_target(hass, call)

    async def handle_set_power_mode(call: ServiceCall) -> None:
        await _async_set_power_mode(hass, call)

    async def handle_refresh(call: ServiceCall) -> None:
        await _async_refresh(hass, call)

    async def handle_export_capture(call: ServiceCall) -> None:
        await _async_export_capture(hass, call)

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_GRILL_TEMPERATURE,
        handle_set_grill_temperature,
        schema=SET_GRILL_TEMP_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_PROBE_TARGET,
        handle_set_probe_target,
        schema=SET_PROBE_TARGET_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_POWER_MODE,
        handle_set_power_mode,
        schema=SET_POWER_MODE_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_REFRESH,
        handle_refresh,
        schema=REFRESH_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_EXPORT_CAPTURE,
        handle_export_capture,
        schema=EXPORT_CAPTURE_SCHEMA,
    )

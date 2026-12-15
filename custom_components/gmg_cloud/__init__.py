"""The GMG Cloud integration."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryError,
    ConfigEntryNotReady,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import GMGApiError, GMGAuthError, GMGCloudApi
from .capture import CaptureRecorder
from .const import (
    CONF_CAPTURE_MODE,
    CONF_PREFERRED_MODE,
    CONF_REFRESH_TOKEN,
    DOMAIN,
    GRILL_MODE_GRILL,
)
from .coordinator import GMGCloudCoordinator
from .discovery import FieldDiscovery

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.CLIMATE,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
]


@dataclass
class GMGCloudData:
    """Runtime data for a GMG Cloud config entry."""

    api: GMGCloudApi
    coordinator: GMGCloudCoordinator
    grills: list[dict]
    preferred_modes: dict[str, str] = field(default_factory=dict)
    capture: CaptureRecorder | None = None
    discovery: FieldDiscovery | None = None


type GMGConfigEntry = ConfigEntry[GMGCloudData]


async def async_setup_entry(hass: HomeAssistant, entry: GMGConfigEntry) -> bool:
    """Set up GMG Cloud from a config entry."""
    email = entry.data[CONF_EMAIL]
    password = entry.data.get(CONF_PASSWORD)
    refresh_token = entry.data.get(CONF_REFRESH_TOKEN)

    if not password and not refresh_token:
        raise ConfigEntryAuthFailed("Missing GMG credentials; reauthentication required")

    capture = CaptureRecorder(
        hass,
        entry.entry_id,
        enabled=bool(entry.options.get(CONF_CAPTURE_MODE, False)),
    )
    discovery = FieldDiscovery(hass, entry.entry_id)
    discovery.async_cleanup_resolved_issues()

    api = GMGCloudApi(
        hass,
        email,
        password=password,
        refresh_token=refresh_token,
        session=async_get_clientsession(hass),
    )
    api.set_capture(capture)

    try:
        await api.async_authenticate()
    except GMGAuthError as err:
        raise ConfigEntryAuthFailed(f"GMG authentication failed: {err}") from err
    except Exception as err:
        raise ConfigEntryNotReady(f"Unable to reach GMG cloud: {err}") from err

    # Persist refresh token and drop plaintext password when possible
    new_data = {**entry.data}
    token = api.refresh_token
    data_changed = False
    if token and entry.data.get(CONF_REFRESH_TOKEN) != token:
        new_data[CONF_REFRESH_TOKEN] = token
        data_changed = True
    if password and token and CONF_PASSWORD in new_data:
        new_data.pop(CONF_PASSWORD, None)
        data_changed = True
        _LOGGER.debug("Removed plaintext password from config entry after token store")
    if data_changed:
        hass.config_entries.async_update_entry(entry, data=new_data)

    try:
        grills = await api.async_get_grills()
    except GMGAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except GMGApiError as err:
        raise ConfigEntryNotReady(f"Unable to list grills: {err}") from err

    if not grills:
        raise ConfigEntryError(f"No grills found for account {email}")

    for grill in grills:
        discovery.observe_grill_info(grill)

    _LOGGER.info("Found %d grill(s) for account %s", len(grills), email)
    for grill in grills:
        _LOGGER.info(
            "  - %s (ID: %s, Type: %s)",
            grill.get("grillName"),
            grill.get("grillId"),
            grill.get("connectionType"),
        )

    default_mode = entry.options.get(CONF_PREFERRED_MODE, GRILL_MODE_GRILL)
    preferred_modes = {
        grill.get("grillId", "unknown"): default_mode for grill in grills
    }

    coordinator = GMGCloudCoordinator(
        hass,
        entry,
        api,
        capture=capture,
        discovery=discovery,
    )
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = GMGCloudData(
        api=api,
        coordinator=coordinator,
        grills=grills,
        preferred_modes=preferred_modes,
        capture=capture,
        discovery=discovery,
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    from .services import async_register_services

    async_register_services(hass)
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: GMGConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_reload_entry(hass: HomeAssistant, entry: GMGConfigEntry) -> None:
    """Reload when options change."""
    await hass.config_entries.async_reload(entry.entry_id)

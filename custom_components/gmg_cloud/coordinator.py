"""Data update coordinator for GMG Cloud."""
from __future__ import annotations

import logging
import time
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import GMGApiError, GMGAuthError, GMGCloudApi
from .const import (
    DOMAIN,
    SCAN_BURST_DURATION,
    SCAN_INTERVAL,
    SCAN_INTERVAL_ACTIVE,
    SCAN_INTERVAL_BURST,
    SCAN_INTERVAL_IDLE,
)

_LOGGER = logging.getLogger(__name__)


class GMGCloudCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator that polls GMG cloud state with adaptive intervals."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        api: GMGCloudApi,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=SCAN_INTERVAL),
        )
        self.api = api
        self._burst_until = 0.0

    def trigger_burst(self) -> None:
        """Briefly poll faster after a command so the UI catches up."""
        self._burst_until = time.monotonic() + SCAN_BURST_DURATION
        self.update_interval = timedelta(seconds=SCAN_INTERVAL_BURST)
        _LOGGER.debug(
            "Burst polling activated for %ds at %ds interval",
            SCAN_BURST_DURATION,
            SCAN_INTERVAL_BURST,
        )

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch state for all known grills."""
        try:
            data: dict[str, Any] = {"grills": {}}
            any_active = False
            grills = self.api.get_cached_grills()
            for grill in grills:
                grill_id = grill.get("grillId")
                if not grill_id:
                    continue
                state = await self.api.async_get_grill_state(grill)
                data["grills"][grill_id] = {
                    "info": grill,
                    "state": state,
                    "online": state is not None,
                }
                if state and state.get("grillState", 0) > 0:
                    any_active = True

            now = time.monotonic()
            if now < self._burst_until:
                new_interval = SCAN_INTERVAL_BURST
                mode_label = "burst"
            elif any_active:
                new_interval = SCAN_INTERVAL_ACTIVE
                mode_label = "active"
            else:
                new_interval = SCAN_INTERVAL_IDLE
                mode_label = "idle"

            desired = timedelta(seconds=new_interval)
            if self.update_interval != desired:
                _LOGGER.debug(
                    "Adjusting polling interval to %ds (%s)",
                    new_interval,
                    mode_label,
                )
                self.update_interval = desired

            return data
        except GMGAuthError as err:
            raise ConfigEntryAuthFailed("GMG authentication failed") from err
        except GMGApiError as err:
            raise UpdateFailed(f"Error communicating with API: {err}") from err

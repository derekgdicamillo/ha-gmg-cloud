"""Select platform for GMG Cloud integration -- grill mode selector."""
from __future__ import annotations

import logging

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import GMGCloudData, GMGConfigEntry
from .const import GRILL_MODE_GRILL, GRILL_MODES
from .coordinator import GMGCloudCoordinator
from .entity import GMGBaseEntity

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GMGConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up GMG select entities."""
    data = entry.runtime_data
    async_add_entities(
        GMGGrillModeSelect(data.coordinator, data, grill) for grill in data.grills
    )


class GMGGrillModeSelect(GMGBaseEntity, SelectEntity):
    """Select preferred power-on mode without interrupting an active cook.

    Changing the selection while the grill is running only updates the
    preferred mode used the next time climate turn-on is called.
    """

    _attr_translation_key = "grill_mode"
    _attr_options = list(GRILL_MODES)

    def __init__(
        self,
        coordinator: GMGCloudCoordinator,
        runtime: GMGCloudData,
        grill: dict,
    ) -> None:
        """Initialize the select entity."""
        super().__init__(coordinator, grill)
        self._runtime = runtime
        self._attr_unique_id = f"gmg_cloud_{self._grill_id}_grill_mode"
        self._attr_current_option = runtime.preferred_modes.get(
            self._grill_id, GRILL_MODE_GRILL
        )

    @property
    def icon(self) -> str:
        """Return icon based on current mode."""
        mode = self._attr_current_option
        if mode == "smoke":
            return "mdi:smoke"
        if mode == "pizza":
            return "mdi:pizza"
        return "mdi:grill"

    @property
    def available(self) -> bool:
        """Mode preference remains usable even when the grill is offline."""
        return self.coordinator.last_update_success

    @callback
    def _handle_coordinator_update(self) -> None:
        """Reflect live mode while running; keep preference while off."""
        state = self.grill_state
        if state:
            grill_state = state.get("grillState", 0)
            grill_mode = state.get("grillMode", 0)
            if grill_state == 3:
                self._attr_current_option = "smoke"
            elif grill_mode == 3 and grill_state in (1, 2):
                self._attr_current_option = "pizza"
            elif grill_state in (1, 2):
                self._attr_current_option = "grill"
            # When off, keep the last selected / preferred mode
            self._runtime.preferred_modes[self._grill_id] = self._attr_current_option
        self.async_write_ha_state()

    async def async_select_option(self, option: str) -> None:
        """Update preferred mode without power-cycling a running grill."""
        self._attr_current_option = option
        self._runtime.preferred_modes[self._grill_id] = option

        state = self.grill_state
        grill_state = state.get("grillState", 0) if state else 0
        if grill_state in (1, 2, 3):
            _LOGGER.info(
                "Updated preferred mode for %s to %s; not restarting active/cooling grill",
                self._grill_id,
                option,
            )

        self.async_write_ha_state()

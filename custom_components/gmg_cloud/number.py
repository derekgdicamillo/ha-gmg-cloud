"""Number platform for GMG Cloud integration -- food probe target temperatures."""
from __future__ import annotations

import logging

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberMode,
)
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import GMGCloudData, GMGConfigEntry
from .api import GMGApiError
from .const import TEMP_HOLD_SECONDS
from .coordinator import GMGCloudCoordinator
from .entity import GMGBaseEntity
from .util import OptimisticHold

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GMGConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up GMG number entities."""
    data = entry.runtime_data
    entities: list[GMGProbeTargetNumber] = []
    for grill in data.grills:
        entities.append(GMGProbeTargetNumber(data.coordinator, data, grill, probe=1))
        entities.append(GMGProbeTargetNumber(data.coordinator, data, grill, probe=2))
    async_add_entities(entities)


class GMGProbeTargetNumber(GMGBaseEntity, NumberEntity):
    """Number entity for setting food probe target temperature."""

    _attr_device_class = NumberDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.FAHRENHEIT
    _attr_mode = NumberMode.SLIDER
    _attr_native_min_value = 100
    _attr_native_max_value = 250
    _attr_native_step = 1
    _attr_icon = "mdi:thermometer-lines"

    def __init__(
        self,
        coordinator: GMGCloudCoordinator,
        runtime: GMGCloudData,
        grill: dict,
        probe: int,
    ) -> None:
        """Initialize the number entity."""
        super().__init__(coordinator, grill)
        self._api = runtime.api
        self._probe = probe
        self._attr_unique_id = f"gmg_cloud_{self._grill_id}_probe{probe}_target"
        self._attr_translation_key = f"probe_{probe}_target"
        self._attr_native_value = None
        self._api_field = "setFoodTemp" if probe == 1 else "setFoodTemp2"
        # A just-written target is held until the lagging cloud echoes it back
        self._hold = OptimisticHold()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        state = self.grill_state
        if state:
            val = state.get(self._api_field, 0)
            observed = val if val and val > 0 else None
            self._attr_native_value = self._hold.resolve(observed)
        else:
            self._attr_native_value = None
        self.async_write_ha_state()

    async def async_set_native_value(self, value: float) -> None:
        """Set the probe target temperature."""
        temp = int(value)
        try:
            if self._probe == 1:
                await self._api.async_set_food_probe1_temp(self._grill, temp)
            else:
                await self._api.async_set_food_probe2_temp(self._grill, temp)
        except GMGApiError as err:
            _LOGGER.error("Failed to set probe %s target: %s", self._probe, err)
            return

        self._attr_native_value = temp
        self._hold.set(temp, TEMP_HOLD_SECONDS)
        self.async_write_ha_state()
        self.coordinator.trigger_burst()
        await self.coordinator.async_request_refresh()

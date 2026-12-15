"""Climate platform for GMG Cloud integration."""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import GMGConfigEntry
from .api import GMGApiError
from .const import (
    GRILL_MODE_GRILL,
    MAX_TEMP_F,
    MIN_TEMP_F,
)
from .coordinator import GMGCloudCoordinator
from .entity import GMGBaseEntity

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GMGConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up GMG climate entities."""
    data = entry.runtime_data
    async_add_entities(
        GMGClimateEntity(data.coordinator, data, grill)
        for grill in data.grills
    )


class GMGClimateEntity(GMGBaseEntity, ClimateEntity):
    """GMG Grill climate entity."""

    # Primary entity: use the device name only (avoids doubled names).
    _attr_name = None
    # Native temperature API (HA 2026.x+): the old temperature_unit /
    # current_temperature / target_temperature members stop working in 2027.11.
    _attr_native_temperature_unit = UnitOfTemperature.FAHRENHEIT
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _attr_min_temp = MIN_TEMP_F
    _attr_max_temp = MAX_TEMP_F
    _attr_target_temperature_step = 5

    def __init__(
        self,
        coordinator: GMGCloudCoordinator,
        runtime: Any,
        grill: dict,
    ) -> None:
        """Initialize the climate entity."""
        super().__init__(coordinator, grill)
        self._runtime = runtime
        self._api = runtime.api
        self._attr_unique_id = f"gmg_cloud_{self._grill_id}"
        self._target_temp: float | None = None
        self._current_temp: float | None = None
        self._hvac_mode = HVACMode.OFF

    @property
    def hvac_mode(self) -> HVACMode:
        """Return current HVAC mode."""
        return self._hvac_mode

    @property
    def native_current_temperature(self) -> float | None:
        """Return the current grill temperature in °F."""
        return self._current_temp

    @property
    def native_target_temperature(self) -> float | None:
        """Return the grill setpoint in °F."""
        return self._target_temp

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        attrs: dict[str, Any] = {
            "grill_id": self._grill_id,
            "connection_type": self._grill.get("connectionType"),
            "preferred_mode": self._runtime.preferred_modes.get(
                self._grill_id, GRILL_MODE_GRILL
            ),
        }
        state = self.grill_state
        if state:
            attrs.update(
                {
                    "fire_state": state.get("fireState"),
                    "grill_state": state.get("grillState"),
                    "grill_mode": state.get("grillMode"),
                    "warning_code": state.get("warningCode"),
                    "firmware_version": state.get("firmwareVersion"),
                    "last_updated": state.get("lastUpdated"),
                }
            )
        return attrs

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        state = self.grill_state
        if state:
            self._current_temp = state.get("grillTemp")
            target = state.get("setGrillTemp")
            if target and target > 0:
                self._target_temp = target
            else:
                self._target_temp = None

            # grillState: 0=off, 1=grillMode, 2=fanMode (cool-down), 3=smokeMode
            grill_state = state.get("grillState", 0)
            if grill_state in (1, 3):
                self._hvac_mode = HVACMode.HEAT
            else:
                # Off and cool-down both report OFF (fan-only is not controllable)
                self._hvac_mode = HVACMode.OFF
        else:
            self._current_temp = None
            self._target_temp = None
            self._hvac_mode = HVACMode.OFF

        self.async_write_ha_state()

    def _preferred_mode(self) -> str:
        """Return the preferred power-on mode for this grill."""
        return self._runtime.preferred_modes.get(self._grill_id, GRILL_MODE_GRILL)

    def _grill_operating_state(self) -> int:
        """Return current grillState code, or 0 if unknown."""
        state = self.grill_state
        if not state:
            return 0
        return int(state.get("grillState", 0) or 0)

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set HVAC mode (power on/off) without fighting cool-down."""
        grill_state = self._grill_operating_state()

        if hvac_mode == HVACMode.OFF:
            if grill_state == 0:
                return
            if grill_state == 2:
                _LOGGER.info(
                    "Grill %s is already in cool-down; not sending power off again",
                    self._grill_id,
                )
                return
            try:
                await self._api.async_power_off(self._grill)
            except GMGApiError as err:
                _LOGGER.error("Failed to power off grill: %s", err)
                return
            self._hvac_mode = HVACMode.OFF
            self.async_write_ha_state()
            self.coordinator.trigger_burst()
            await self.coordinator.async_request_refresh()
            return

        if hvac_mode == HVACMode.HEAT:
            if grill_state in (1, 3):
                _LOGGER.debug("Grill %s already running; ignoring turn on", self._grill_id)
                return
            if grill_state == 2:
                _LOGGER.warning(
                    "Grill %s is cooling down; refusing power on to avoid interrupting shutdown",
                    self._grill_id,
                )
                return
            mode = self._preferred_mode()
            try:
                await self._api.async_power_on_mode(self._grill, mode)
            except GMGApiError as err:
                _LOGGER.error("Failed to power on grill: %s", err)
                return
            self._hvac_mode = HVACMode.HEAT
            self.async_write_ha_state()
            self.coordinator.trigger_burst()
            await self.coordinator.async_request_refresh()

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set grill target temperature (150-550°F)."""
        if ATTR_TEMPERATURE not in kwargs:
            return
        temp = int(kwargs[ATTR_TEMPERATURE])
        try:
            await self._api.async_set_grill_temp(self._grill, temp)
        except GMGApiError as err:
            _LOGGER.error("Failed to set grill temperature: %s", err)
            return
        self._target_temp = temp
        self.async_write_ha_state()
        self.coordinator.trigger_burst()
        await self.coordinator.async_request_refresh()

    async def async_turn_on(self) -> None:
        """Turn the grill on using the preferred mode."""
        await self.async_set_hvac_mode(HVACMode.HEAT)

    async def async_turn_off(self) -> None:
        """Turn the grill off."""
        await self.async_set_hvac_mode(HVACMode.OFF)

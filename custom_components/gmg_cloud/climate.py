"""Climate platform for GMG Cloud integration."""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import GMGConfigEntry
from .api import GMGApiError
from .const import (
    FIRE_STATES,
    GRILL_MODE_GRILL,
    GRILL_STATES,
    MAX_TEMP_F,
    MIN_TEMP_F,
    PHASE_COOLING_DOWN,
    PHASE_OFF,
    POWER_OFF_HOLD_SECONDS,
    POWER_ON_HOLD_SECONDS,
    TEMP_HOLD_SECONDS,
)
from .coordinator import GMGCloudCoordinator
from .entity import GMGBaseEntity
from .util import OptimisticHold, grill_is_on, grill_phase, power_shows_on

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
        self._phase = PHASE_OFF
        # Optimistic writes held until the (lagging) cloud reports them.
        self._power_hold = OptimisticHold()  # "on" / "off"
        self._temp_hold = OptimisticHold()  # target temperature

    @property
    def hvac_mode(self) -> HVACMode:
        """Return current HVAC mode."""
        return self._hvac_mode

    @property
    def hvac_action(self) -> HVACAction:
        """Return what the grill is doing right now."""
        if self._phase == PHASE_OFF:
            return HVACAction.OFF
        if self._phase == PHASE_COOLING_DOWN:
            return HVACAction.FAN
        return HVACAction.HEATING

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
            "phase": self._phase,
        }
        state = self.grill_state
        if state:
            attrs.update(
                {
                    "fire_state": state.get("fireState"),
                    "fire_state_label": FIRE_STATES.get(state.get("fireState", 0)),
                    "fire_state_progress": state.get("fireStateProgress"),
                    "grill_state": state.get("grillState"),
                    "grill_state_label": GRILL_STATES.get(state.get("grillState", 0)),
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
            observed_target = target if target and target > 0 else None
            # Keep a just-written target until the cloud echoes it back
            self._target_temp = self._temp_hold.resolve(observed_target)

            # grillState: 0=off, 1=grillMode, 2=fanMode (cool-down), 3=smokeMode
            grill_state = self._grill_operating_state()
            if power_shows_on(grill_state, self._power_hold):
                self._hvac_mode = HVACMode.HEAT
            else:
                # Off and cool-down both report OFF (fan-only is not controllable)
                self._hvac_mode = HVACMode.OFF
            self._phase = grill_phase(
                state,
                powering_on=self._power_hold.value == "on",
                powering_off=self._power_hold.value == "off",
            )
        else:
            self._current_temp = None
            self._target_temp = None
            self._hvac_mode = HVACMode.OFF
            self._phase = PHASE_OFF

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
        """Set HVAC mode: Heat powers on, Off sends the grill's shutdown command.

        Off is only sent while the grill is on (grillState 1 or 3). The grill
        then runs its own cool-down; HA never cuts power.
        """
        grill_state = self._grill_operating_state()

        if hvac_mode == HVACMode.OFF:
            if grill_state == 0:
                if self._power_hold.value == "on":
                    _LOGGER.warning(
                        "Grill %s has not reported that it started yet; not sending "
                        "shutdown (use the GMG app if it really is starting)",
                        self._grill_id,
                    )
                return
            if grill_state == 2:
                _LOGGER.info(
                    "Grill %s is already in cool-down; not sending power off again",
                    self._grill_id,
                )
                return
            if self._power_hold.value == "off" and self._power_hold.active():
                _LOGGER.debug("Shutdown already sent to grill %s", self._grill_id)
                return
            try:
                await self._api.async_power_off(self._grill)
            except GMGApiError as err:
                _LOGGER.error("Failed to power off grill: %s", err)
                return
            # Show Off straight away, and keep showing it while the cloud lags
            self._power_hold.set("off", POWER_OFF_HOLD_SECONDS)
            self._hvac_mode = HVACMode.OFF
            self._phase = grill_phase(
                self.grill_state, powering_off=True
            )
            self.async_write_ha_state()
            self.coordinator.trigger_burst(POWER_OFF_HOLD_SECONDS)
            await self.coordinator.async_request_refresh()
            return

        if hvac_mode == HVACMode.HEAT:
            if grill_is_on(grill_state):
                _LOGGER.debug("Grill %s already running; ignoring turn on", self._grill_id)
                return
            if self._power_hold.value == "on" and self._power_hold.active():
                _LOGGER.debug(
                    "Power on already sent to grill %s; waiting for it to report in",
                    self._grill_id,
                )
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
            # The grill takes tens of seconds to report grillState 1; hold Heat
            self._power_hold.set("on", POWER_ON_HOLD_SECONDS)
            self._hvac_mode = HVACMode.HEAT
            self._phase = grill_phase(self.grill_state, powering_on=True)
            self.async_write_ha_state()
            self.coordinator.trigger_burst(POWER_ON_HOLD_SECONDS)
            await self.coordinator.async_request_refresh()

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set grill target temperature (150-550°F)."""
        if ATTR_TEMPERATURE not in kwargs:
            return
        temp = max(MIN_TEMP_F, min(MAX_TEMP_F, int(kwargs[ATTR_TEMPERATURE])))
        try:
            await self._api.async_set_grill_temp(self._grill, temp)
        except GMGApiError as err:
            _LOGGER.error("Failed to set grill temperature: %s", err)
            return
        self._target_temp = temp
        self._temp_hold.set(temp, TEMP_HOLD_SECONDS)
        self.async_write_ha_state()
        self.coordinator.trigger_burst()
        await self.coordinator.async_request_refresh()

    async def async_turn_on(self) -> None:
        """Turn the grill on using the preferred mode."""
        await self.async_set_hvac_mode(HVACMode.HEAT)

    async def async_turn_off(self) -> None:
        """Turn the grill off."""
        await self.async_set_hvac_mode(HVACMode.OFF)

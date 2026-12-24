"""Binary sensor platform for GMG Cloud integration."""
from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import GMGConfigEntry
from .const import (
    EVENT_LOW_PELLETS,
    EVENT_PROBE_TARGET_REACHED,
    WARNING_AUGER_DISCONNECT,
    WARNING_FAN_DISCONNECT,
    WARNING_IGNITOR_DISCONNECT,
    WARNING_LOW_PELLETS,
    WARNING_LOW_PELLETS_CODES,
)
from .coordinator import GMGCloudCoordinator
from .entity import GMGBaseEntity
from .util import probe_value, probe_target_reached, profile_paused


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GMGConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up GMG binary sensor entities."""
    data = entry.runtime_data
    entities: list[BinarySensorEntity] = []
    for grill in data.grills:
        entities.append(
            GMGWarningBinarySensor(
                data.coordinator,
                grill,
                key="low_pellets",
                translation_key="low_pellets",
                warning_codes=WARNING_LOW_PELLETS_CODES,
                event_warning_code=WARNING_LOW_PELLETS,
                device_class=BinarySensorDeviceClass.PROBLEM,
                icon_on="mdi:fire-alert",
                icon_off="mdi:fire",
                event_type=EVENT_LOW_PELLETS,
            )
        )
        entities.append(
            GMGWarningBinarySensor(
                data.coordinator,
                grill,
                key="fan_problem",
                translation_key="fan_problem",
                warning_codes=frozenset({WARNING_FAN_DISCONNECT}),
                device_class=BinarySensorDeviceClass.PROBLEM,
                icon_on="mdi:fan-alert",
                icon_off="mdi:fan",
            )
        )
        entities.append(
            GMGWarningBinarySensor(
                data.coordinator,
                grill,
                key="auger_problem",
                translation_key="auger_problem",
                warning_codes=frozenset({WARNING_AUGER_DISCONNECT}),
                device_class=BinarySensorDeviceClass.PROBLEM,
                icon_on="mdi:cog-off",
                icon_off="mdi:cog",
            )
        )
        entities.append(
            GMGWarningBinarySensor(
                data.coordinator,
                grill,
                key="ignitor_problem",
                translation_key="ignitor_problem",
                warning_codes=frozenset({WARNING_IGNITOR_DISCONNECT}),
                device_class=BinarySensorDeviceClass.PROBLEM,
                icon_on="mdi:fire-off",
                icon_off="mdi:fire",
            )
        )
        entities.append(GMGConnectivitySensor(data.coordinator, grill))
        entities.append(GMGProfilePausedSensor(data.coordinator, grill))
        entities.append(
            GMGProbeConnectedSensor(data.coordinator, grill, probe=1, field="foodTemp")
        )
        entities.append(
            GMGProbeConnectedSensor(data.coordinator, grill, probe=2, field="foodTemp2")
        )
        entities.append(
            GMGProbeTargetReachedSensor(
                data.coordinator,
                grill,
                probe=1,
                temp_field="foodTemp",
                target_field="setFoodTemp",
            )
        )
        entities.append(
            GMGProbeTargetReachedSensor(
                data.coordinator,
                grill,
                probe=2,
                temp_field="foodTemp2",
                target_field="setFoodTemp2",
            )
        )
    async_add_entities(entities)


class GMGWarningBinarySensor(GMGBaseEntity, BinarySensorEntity):
    """Binary sensor for one or more warning-code values (canonical + aliases)."""

    def __init__(
        self,
        coordinator: GMGCloudCoordinator,
        grill: dict,
        *,
        key: str,
        translation_key: str,
        warning_codes: frozenset[int],
        device_class: BinarySensorDeviceClass,
        icon_on: str,
        icon_off: str,
        event_type: str | None = None,
        event_warning_code: int | None = None,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, grill)
        self._warning_codes = warning_codes
        # Automations expect the Prime enum (e.g. 2), not firmware aliases.
        self._event_warning_code = (
            event_warning_code if event_warning_code is not None else min(warning_codes)
        )
        self._icon_on = icon_on
        self._icon_off = icon_off
        self._event_type = event_type
        self._attr_unique_id = f"gmg_cloud_{self._grill_id}_{key}"
        self._attr_translation_key = translation_key
        self._attr_device_class = device_class
        self._attr_is_on = False

    @property
    def icon(self) -> str:
        """Return icon."""
        return self._icon_on if self._attr_is_on else self._icon_off

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        state = self.grill_state
        previous = bool(self._attr_is_on)
        raw_code = 0
        if state:
            try:
                raw_code = int(state.get("warningCode", 0) or 0)
            except (TypeError, ValueError):
                raw_code = 0
            self._attr_is_on = raw_code in self._warning_codes
        else:
            self._attr_is_on = False

        if self._event_type and self._attr_is_on and not previous:
            self.hass.bus.async_fire(
                self._event_type,
                {
                    "grill_id": self._grill_id,
                    "grill_name": self._grill.get("grillName"),
                    "warning_code": self._event_warning_code,
                    "raw_warning_code": raw_code,
                },
            )
        self.async_write_ha_state()


class GMGProfilePausedSensor(GMGBaseEntity, BinarySensorEntity):
    """On while the running cook profile is paused (curProfilePaused)."""

    _attr_translation_key = "cook_profile_paused"

    def __init__(self, coordinator: GMGCloudCoordinator, grill: dict) -> None:
        """Initialize the profile paused sensor."""
        super().__init__(coordinator, grill)
        self._attr_unique_id = f"gmg_cloud_{self._grill_id}_profile_paused"
        self._attr_is_on = None

    @property
    def icon(self) -> str:
        """Pause icon while paused."""
        return "mdi:pause-circle" if self._attr_is_on else "mdi:play-circle-outline"

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        self._attr_is_on = profile_paused(self.grill_state)
        self.async_write_ha_state()


class GMGConnectivitySensor(GMGBaseEntity, BinarySensorEntity):
    """Binary sensor for grill cloud connectivity."""

    _attr_translation_key = "connectivity"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: GMGCloudCoordinator, grill: dict) -> None:
        """Initialize the connectivity sensor."""
        super().__init__(coordinator, grill)
        self._attr_unique_id = f"gmg_cloud_{self._grill_id}_connectivity"
        self._attr_is_on = False

    @property
    def available(self) -> bool:
        """Connectivity itself reports based on last successful coordinator update."""
        return self.coordinator.last_update_success

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        data = self._grill_data
        # "online" is already False while the grill is still pending
        self._attr_is_on = bool(data and data.get("online"))
        self.async_write_ha_state()


class GMGProbeConnectedSensor(GMGBaseEntity, BinarySensorEntity):
    """Binary sensor indicating whether a food probe appears connected.

    GMG reports unplugged/absent probes as a sentinel near absolute zero
    (<= 0) or a high sentinel (>= 600, e.g. 613). Anything else is connected.
    """

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(
        self,
        coordinator: GMGCloudCoordinator,
        grill: dict,
        *,
        probe: int,
        field: str,
    ) -> None:
        """Initialize the probe connected sensor."""
        super().__init__(coordinator, grill)
        self._field = field
        self._attr_unique_id = f"gmg_cloud_{self._grill_id}_probe{probe}_connected"
        self._attr_translation_key = f"probe_{probe}_connected"
        self._attr_is_on = False

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        state = self.grill_state
        if state:
            self._attr_is_on = probe_value(state.get(self._field)) is not None
        else:
            self._attr_is_on = False
        self.async_write_ha_state()


class GMGProbeTargetReachedSensor(GMGBaseEntity, BinarySensorEntity):
    """Binary sensor that turns on when a probe reaches its target temperature."""

    def __init__(
        self,
        coordinator: GMGCloudCoordinator,
        grill: dict,
        *,
        probe: int,
        temp_field: str,
        target_field: str,
    ) -> None:
        """Initialize the probe target reached sensor."""
        super().__init__(coordinator, grill)
        self._probe = probe
        self._temp_field = temp_field
        self._target_field = target_field
        self._attr_unique_id = f"gmg_cloud_{self._grill_id}_probe{probe}_target_reached"
        self._attr_translation_key = f"probe_{probe}_target_reached"
        self._attr_icon = "mdi:target"
        self._attr_is_on = False

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        state = self.grill_state
        previous = bool(self._attr_is_on)
        if state:
            current = state.get(self._temp_field)
            target = state.get(self._target_field)
            self._attr_is_on = probe_target_reached(current, target)
        else:
            current = target = None
            self._attr_is_on = False

        if self._attr_is_on and not previous:
            self.hass.bus.async_fire(
                EVENT_PROBE_TARGET_REACHED,
                {
                    "grill_id": self._grill_id,
                    "grill_name": self._grill.get("grillName"),
                    "probe": self._probe,
                    "current_temp": current,
                    "target_temp": target,
                },
            )
        self.async_write_ha_state()

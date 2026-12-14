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
from .coordinator import GMGCloudCoordinator
from .entity import GMGBaseEntity

# warningCode from app decompilation
WARNING_LOW_PELLETS = 2
WARNING_IGNITOR_DISCONNECT = 3
WARNING_AUGER_DISCONNECT = 4
WARNING_FAN_DISCONNECT = 5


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
                warning_code=WARNING_LOW_PELLETS,
                device_class=BinarySensorDeviceClass.PROBLEM,
                icon_on="mdi:fire-alert",
                icon_off="mdi:fire",
            )
        )
        entities.append(
            GMGWarningBinarySensor(
                data.coordinator,
                grill,
                key="fan_problem",
                translation_key="fan_problem",
                warning_code=WARNING_FAN_DISCONNECT,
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
                warning_code=WARNING_AUGER_DISCONNECT,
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
                warning_code=WARNING_IGNITOR_DISCONNECT,
                device_class=BinarySensorDeviceClass.PROBLEM,
                icon_on="mdi:fire-off",
                icon_off="mdi:fire",
            )
        )
        entities.append(GMGConnectivitySensor(data.coordinator, grill))
        entities.append(
            GMGProbeConnectedSensor(data.coordinator, grill, probe=1, field="foodTemp")
        )
        entities.append(
            GMGProbeConnectedSensor(data.coordinator, grill, probe=2, field="foodTemp2")
        )
    async_add_entities(entities)


class GMGWarningBinarySensor(GMGBaseEntity, BinarySensorEntity):
    """Binary sensor for a specific warning code."""

    def __init__(
        self,
        coordinator: GMGCloudCoordinator,
        grill: dict,
        *,
        key: str,
        translation_key: str,
        warning_code: int,
        device_class: BinarySensorDeviceClass,
        icon_on: str,
        icon_off: str,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, grill)
        self._warning_code = warning_code
        self._icon_on = icon_on
        self._icon_off = icon_off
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
        if state:
            self._attr_is_on = state.get("warningCode", 0) == self._warning_code
        else:
            self._attr_is_on = False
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
        self._attr_is_on = bool(data and data.get("online"))
        self.async_write_ha_state()


class GMGProbeConnectedSensor(GMGBaseEntity, BinarySensorEntity):
    """Binary sensor indicating whether a food probe appears connected.

    GMG reports unplugged/absent probes as a sentinel near absolute zero
    (commonly <= 0). Values above that are treated as connected.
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
            value = state.get(self._field)
            self._attr_is_on = value is not None and value > 0
        else:
            self._attr_is_on = False
        self.async_write_ha_state()

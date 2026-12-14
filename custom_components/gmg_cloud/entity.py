"""Shared entity helpers for GMG Cloud."""
from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import GMGCloudCoordinator


def gmg_device_info(grill: dict) -> DeviceInfo:
    """Return shared device info for a grill."""
    grill_id = grill.get("grillId", "unknown")
    return DeviceInfo(
        identifiers={(DOMAIN, grill_id)},
        name=grill.get("grillName", "GMG Grill"),
        manufacturer=MANUFACTURER,
        model=grill.get("bleName") or grill.get("model") or "GMG Grill",
    )


class GMGBaseEntity(CoordinatorEntity[GMGCloudCoordinator]):
    """Base entity with shared availability and grill helpers."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: GMGCloudCoordinator,
        grill: dict,
    ) -> None:
        """Initialize the base entity."""
        super().__init__(coordinator)
        self._grill = grill
        self._grill_id = grill.get("grillId", "unknown")
        self._attr_device_info = gmg_device_info(grill)

    @property
    def available(self) -> bool:
        """Return True when coordinator succeeded and grill is online."""
        if not self.coordinator.last_update_success:
            return False
        grill_data = self._grill_data
        return bool(grill_data and grill_data.get("online"))

    @property
    def _grill_data(self) -> dict[str, Any] | None:
        """Return coordinator payload for this grill."""
        if not self.coordinator.data:
            return None
        return self.coordinator.data.get("grills", {}).get(self._grill_id)

    @property
    def grill_state(self) -> dict[str, Any] | None:
        """Return the live state dict for this grill, if any."""
        data = self._grill_data
        if not data:
            return None
        return data.get("state")

    async def async_added_to_hass(self) -> None:
        """Populate state immediately from the first coordinator refresh."""
        await super().async_added_to_hass()
        if self.coordinator.data:
            self._handle_coordinator_update()

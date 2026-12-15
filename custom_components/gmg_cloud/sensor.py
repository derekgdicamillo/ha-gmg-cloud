"""Sensor platform for GMG Cloud integration."""
from __future__ import annotations

import time
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import GMGConfigEntry
from .const import (
    ETA_RATE_FLOOR,
    ETA_WINDOW,
    CALIBRATION_KEYS,
    FIRE_STATES,
    GRILL_STATES,
    KNOWN_STATE_KEYS,
    STATUS_WAITING_FOR_GRILL,
    WARNING_CODES,
)
from .coordinator import GMGCloudCoordinator
from .entity import GMGBaseEntity
from .util import (
    fire_progress,
    probe_value,
    decode_app_commands,
    linear_regression_rate,
    normalize_profile_remaining,
    redact_secrets,
    smooth_value,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GMGConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up GMG sensor entities."""
    data = entry.runtime_data
    coordinator = data.coordinator
    entities: list[SensorEntity] = []
    known_dynamic: set[str] = set()

    for grill in data.grills:
        entities.extend(
            [
                GMGProbeSensor(
                    coordinator, grill, "grill_temp", "grill_temp", "grillTemp"
                ),
                GMGProbeSensor(
                    coordinator, grill, "probe1", "food_probe_1", "foodTemp"
                ),
                GMGProbeSensor(
                    coordinator, grill, "probe2", "food_probe_2", "foodTemp2"
                ),
                GMGProbeSensor(
                    coordinator,
                    grill,
                    "target_grill",
                    "target_grill_temp",
                    "setGrillTemp",
                ),
                GMGProbeSensor(
                    coordinator,
                    grill,
                    "target_probe1",
                    "target_probe_1_temp",
                    "setFoodTemp",
                ),
                GMGProbeSensor(
                    coordinator,
                    grill,
                    "target_probe2",
                    "target_probe_2_temp",
                    "setFoodTemp2",
                ),
                GMGStatusSensor(coordinator, grill),
                GMGWarningSensor(coordinator, grill),
                GMGFireStateSensor(coordinator, grill),
                GMGFireProgressSensor(coordinator, grill),
                GMGProfileSensor(coordinator, grill),
                GMGProfileIdSensor(coordinator, grill),
                GMGProfileStepSensor(coordinator, grill),
                GMGProfileRemainingSensor(coordinator, grill),
                GMGFirmwareSensor(coordinator, grill),
                GMGLastUpdatedSensor(coordinator, grill),
                GMGProbeETASensor(coordinator, grill, 1, "foodTemp", "setFoodTemp"),
                GMGProbeETASensor(coordinator, grill, 2, "foodTemp2", "setFoodTemp2"),
                GMGRawStateSensor(coordinator, grill),
            ]
        )

    async_add_entities(entities)

    @callback
    def _discover_dynamic_fields() -> None:
        """Create disabled diagnostic sensors for unmapped state keys."""
        new_entities: list[SensorEntity] = []
        for grill in data.grills:
            grill_id = grill.get("grillId")
            if not grill_id or not coordinator.data:
                continue
            live = coordinator.data.get("grills", {}).get(grill_id) or {}
            state = live.get("state") or {}
            for key in state:
                if key in KNOWN_STATE_KEYS:
                    continue
                unique = f"gmg_cloud_{grill_id}_field_{key}"
                if unique in known_dynamic:
                    continue
                known_dynamic.add(unique)
                new_entities.append(
                    GMGDynamicFieldSensor(coordinator, grill, key)
                )
        if new_entities:
            async_add_entities(new_entities)

    entry.async_on_unload(coordinator.async_add_listener(_discover_dynamic_fields))
    _discover_dynamic_fields()


class GMGProbeSensor(GMGBaseEntity, SensorEntity):
    """GMG temperature sensor for grill/probe/target temps."""

    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTemperature.FAHRENHEIT

    def __init__(
        self,
        coordinator: GMGCloudCoordinator,
        grill: dict,
        key: str,
        translation_key: str,
        api_field: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, grill)
        self._api_field = api_field
        self._is_food_probe = api_field in ("foodTemp", "foodTemp2")
        self._attr_unique_id = f"gmg_cloud_{self._grill_id}_{key}"
        self._attr_translation_key = translation_key
        self._attr_native_value = None

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        state = self.grill_state
        if state:
            val = state.get(self._api_field)
            if self._api_field.startswith("set") and (val is None or val == 0):
                self._attr_native_value = None
            elif self._is_food_probe:
                # Unplugged probe (613 / 0): no reading rather than a fake temp
                self._attr_native_value = probe_value(val)
            else:
                self._attr_native_value = val
        else:
            self._attr_native_value = None
        self.async_write_ha_state()


    @property
    def available(self) -> bool:
        """Food probe sensors are unavailable while the probe is unplugged."""
        if not super().available:
            return False
        if self._is_food_probe:
            return probe_value((self.grill_state or {}).get(self._api_field)) is not None
        return True


class GMGStatusSensor(GMGBaseEntity, SensorEntity):
    """GMG grill operating status sensor."""

    _attr_translation_key = "status"

    def __init__(self, coordinator: GMGCloudCoordinator, grill: dict) -> None:
        """Initialize the status sensor."""
        super().__init__(coordinator, grill)
        self._attr_unique_id = f"gmg_cloud_{self._grill_id}_status"
        self._attr_native_value = "offline"
        self._pending_message: str | None = None
        self._other_records: list[dict[str, Any]] = []

    @property
    def available(self) -> bool:
        """Status remains available so offline can be reported."""
        return self.coordinator.last_update_success

    @property
    def icon(self) -> str:
        """Return icon for current status."""
        val = self._attr_native_value
        if val in ("grilling", "smoking"):
            return "mdi:fire"
        if val == "fan_mode":
            return "mdi:fan"
        if val == STATUS_WAITING_FOR_GRILL:
            return "mdi:timer-sand"
        if val == "online":
            return "mdi:grill"
        return "mdi:grill-outline"

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        data = self._grill_data
        self._pending_message = None
        self._other_records = (data or {}).get("other_records", [])
        if data and data.get("pending"):
            # Cloud knows the grill but it has not reported in yet
            self._attr_native_value = STATUS_WAITING_FOR_GRILL
            self._pending_message = data.get("pending_message")
        elif data and data.get("online"):
            state = data.get("state") or {}
            grill_state = state.get("grillState", 0)
            self._attr_native_value = GRILL_STATES.get(grill_state, "active")
        else:
            self._attr_native_value = "offline"
        self.async_write_ha_state()

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Show the cloud's own message while waiting for the grill."""
        if not self._pending_message:
            return None
        attrs: dict[str, Any] = {"cloud_message": self._pending_message}
        queued = [
            cmd
            for rec in self._other_records
            for cmd in rec.get("queued_commands", [])
        ]
        if queued:
            attrs["queued_commands_on_other_record"] = queued
        attrs["commands_blocked"] = True
        auth = (self._grill_data or {}).get("account_auth_type")
        if auth:
            attrs["account_sign_in_type"] = auth
            attrs["hint"] = (
                "Server Mode grills report to the GMG account that last set them up "
                "in the Prime app. If the app is signed in with Google or Apple (or "
                "another email), add this integration with that same account."
            )
        return attrs


class GMGWarningSensor(GMGBaseEntity, SensorEntity):
    """GMG active warning sensor."""

    _attr_translation_key = "warning"

    def __init__(self, coordinator: GMGCloudCoordinator, grill: dict) -> None:
        """Initialize the warning sensor."""
        super().__init__(coordinator, grill)
        self._attr_unique_id = f"gmg_cloud_{self._grill_id}_warning"
        self._attr_native_value = "none"

    @property
    def icon(self) -> str:
        """Return icon for warning state."""
        val = self._attr_native_value
        if val == "none":
            return "mdi:check-circle-outline"
        if val == "low_pellets":
            return "mdi:fire-alert"
        if val in ("fan_mode", "fan_disconnect"):
            return "mdi:fan-alert"
        if val == "ignitor_disconnect":
            return "mdi:fire-off"
        if val == "auger_disconnect":
            return "mdi:cog-off"
        return "mdi:alert-circle"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return warning code attribute."""
        state = self.grill_state
        if state:
            return {"warning_code": state.get("warningCode", 0)}
        return {}

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        state = self.grill_state
        if state:
            code = state.get("warningCode", 0)
            self._attr_native_value = WARNING_CODES.get(code, f"unknown_{code}")
        else:
            self._attr_native_value = None
        self.async_write_ha_state()


class GMGFireStateSensor(GMGBaseEntity, SensorEntity):
    """GMG fire/ignitor state sensor."""

    _attr_translation_key = "fire_state"

    def __init__(self, coordinator: GMGCloudCoordinator, grill: dict) -> None:
        """Initialize the fire state sensor."""
        super().__init__(coordinator, grill)
        self._attr_unique_id = f"gmg_cloud_{self._grill_id}_fire_state"
        self._attr_native_value = None

    @property
    def icon(self) -> str:
        """Return icon for fire state."""
        val = self._attr_native_value
        if val == "running":
            return "mdi:fire"
        if val == "startup":
            return "mdi:fire-alert"
        if val in ("cool_down", "cooldown"):
            return "mdi:fan"
        if val == "cold_smoke":
            return "mdi:smoke"
        if val == "fail":
            return "mdi:alert-circle"
        return "mdi:fire-off"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return raw fire state attributes."""
        state = self.grill_state
        if state:
            return {
                "fire_state_code": state.get("fireState", 0),
                "fire_state_progress": state.get("fireStateProgress", 0),
            }
        return {}

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        state = self.grill_state
        if state:
            code = state.get("fireState", 0)
            self._attr_native_value = FIRE_STATES.get(code, f"unknown_{code}")
        else:
            self._attr_native_value = None
        self.async_write_ha_state()


class GMGProfileSensor(GMGBaseEntity, SensorEntity):
    """GMG cook profile status sensor."""

    _attr_translation_key = "cook_profile"

    def __init__(self, coordinator: GMGCloudCoordinator, grill: dict) -> None:
        """Initialize the profile sensor."""
        super().__init__(coordinator, grill)
        self._attr_unique_id = f"gmg_cloud_{self._grill_id}_profile"
        self._attr_native_value = "none"

    @property
    def icon(self) -> str:
        """Return icon for profile status."""
        if self._attr_native_value != "none":
            return "mdi:playlist-play"
        return "mdi:playlist-remove"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return profile attributes."""
        state = self.grill_state
        if state:
            return {
                "profile_id": state.get("curProfileId", 0),
                "profile_step": state.get("curProfileStepId", 0),
                "num_steps": state.get("numProfileSteps", 0),
                "paused": bool(state.get("curProfilePaused", 0)),
                "remaining_seconds": normalize_profile_remaining(
                    state.get("profileRemainingTime")
                ),
                "end_mode": state.get("profileEndMode", 0),
            }
        return {}

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        state = self.grill_state
        if state:
            profile_id = state.get("curProfileId", 0)
            paused = state.get("curProfilePaused", 0)
            if profile_id > 0:
                self._attr_native_value = "paused" if paused else "active"
            else:
                self._attr_native_value = "none"
        else:
            self._attr_native_value = None
        self.async_write_ha_state()


class GMGFireProgressSensor(GMGBaseEntity, SensorEntity):
    """Startup / cool-down progress (fireStateProgress, 0-100 %)."""

    _attr_translation_key = "fire_progress"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:progress-clock"

    def __init__(self, coordinator: GMGCloudCoordinator, grill: dict) -> None:
        """Initialize the fire progress sensor."""
        super().__init__(coordinator, grill)
        self._attr_unique_id = f"gmg_cloud_{self._grill_id}_fire_progress"
        self._attr_native_value = None

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        # Unknown while the grill is off; otherwise the cloud's percentage
        self._attr_native_value = fire_progress(self.grill_state)
        self.async_write_ha_state()


class GMGProfileIdSensor(GMGBaseEntity, SensorEntity):
    """Numeric cook profile id from the cloud state payload."""

    _attr_translation_key = "cook_profile_id"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:identifier"

    def __init__(self, coordinator: GMGCloudCoordinator, grill: dict) -> None:
        """Initialize the profile id sensor."""
        super().__init__(coordinator, grill)
        self._attr_unique_id = f"gmg_cloud_{self._grill_id}_profile_id"
        self._attr_native_value = None

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        state = self.grill_state
        if state:
            profile_id = state.get("curProfileId", 0)
            self._attr_native_value = profile_id if profile_id else None
        else:
            self._attr_native_value = None
        self.async_write_ha_state()


class GMGProfileStepSensor(GMGBaseEntity, SensorEntity):
    """Current cook profile step id."""

    _attr_translation_key = "cook_profile_step"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:stairs"

    def __init__(self, coordinator: GMGCloudCoordinator, grill: dict) -> None:
        """Initialize the profile step sensor."""
        super().__init__(coordinator, grill)
        self._attr_unique_id = f"gmg_cloud_{self._grill_id}_profile_step"
        self._attr_native_value = None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return step count attribute."""
        state = self.grill_state
        if state:
            return {"num_steps": state.get("numProfileSteps", 0)}
        return {}

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        state = self.grill_state
        if state and state.get("curProfileId", 0):
            self._attr_native_value = state.get("curProfileStepId", 0)
        else:
            self._attr_native_value = None
        self.async_write_ha_state()


class GMGProfileRemainingSensor(GMGBaseEntity, SensorEntity):
    """Seconds remaining for the current profile step/profile."""

    _attr_translation_key = "cook_profile_remaining"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:timer-outline"

    def __init__(self, coordinator: GMGCloudCoordinator, grill: dict) -> None:
        """Initialize the profile remaining sensor."""
        super().__init__(coordinator, grill)
        self._attr_unique_id = f"gmg_cloud_{self._grill_id}_profile_remaining"
        self._attr_native_value = None

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        state = self.grill_state
        if state and state.get("curProfileId", 0):
            self._attr_native_value = normalize_profile_remaining(
                state.get("profileRemainingTime")
            )
        else:
            self._attr_native_value = None
        self.async_write_ha_state()


class GMGFirmwareSensor(GMGBaseEntity, SensorEntity):
    """GMG firmware version sensor."""

    _attr_translation_key = "firmware_version"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:chip"

    def __init__(self, coordinator: GMGCloudCoordinator, grill: dict) -> None:
        """Initialize the firmware sensor."""
        super().__init__(coordinator, grill)
        self._attr_unique_id = f"gmg_cloud_{self._grill_id}_firmware"
        self._attr_native_value = None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return software path attribute."""
        state = self.grill_state
        if not state:
            return {}
        attrs: dict[str, Any] = {
            "software_path": state.get("softwarePath"),
            "grill_type": state.get("grillType"),
            "api_version": state.get("apiVersion"),
        }
        for key in CALIBRATION_KEYS:
            if key in state:
                attrs[key] = state.get(key)
        return attrs

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        state = self.grill_state
        self._attr_native_value = state.get("firmwareVersion") if state else None
        self.async_write_ha_state()


class GMGLastUpdatedSensor(GMGBaseEntity, SensorEntity):
    """GMG last updated timestamp sensor."""

    _attr_translation_key = "last_updated"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: GMGCloudCoordinator, grill: dict) -> None:
        """Initialize the last updated sensor."""
        super().__init__(coordinator, grill)
        self._attr_unique_id = f"gmg_cloud_{self._grill_id}_last_updated"
        self._attr_native_value = None

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        state = self.grill_state
        if state:
            ts = state.get("lastUpdated")
            if ts:
                try:
                    if "." in ts:
                        base, frac = ts.split(".", 1)
                        frac = frac.rstrip("Z")[:6]
                        ts = f"{base}.{frac}+00:00"
                    else:
                        ts = ts.rstrip("Z") + "+00:00"
                    self._attr_native_value = datetime.fromisoformat(ts)
                except (ValueError, TypeError):
                    self._attr_native_value = None
            else:
                self._attr_native_value = None
        else:
            self._attr_native_value = None
        self.async_write_ha_state()


class GMGProbeETASensor(GMGBaseEntity, SensorEntity):
    """Estimate minutes until a food probe reaches its target temperature."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0
    _MAX_ETA_MINUTES = 1440

    def __init__(
        self,
        coordinator: GMGCloudCoordinator,
        grill: dict,
        probe_num: int,
        temp_field: str,
        target_field: str,
    ) -> None:
        """Initialize the ETA sensor."""
        super().__init__(coordinator, grill)
        self._probe_num = probe_num
        self._temp_field = temp_field
        self._target_field = target_field
        self._samples: deque[tuple[float, float]] = deque()
        self._attr_unique_id = f"gmg_cloud_{self._grill_id}_probe_{probe_num}_eta"
        self._attr_translation_key = f"probe_{probe_num}_eta"
        self._attr_native_value = None
        self._rate_per_minute: float | None = None
        self._raw_eta: float | None = None

    @property
    def icon(self) -> str:
        """Return icon for ETA."""
        if self._attr_native_value is not None:
            return "mdi:timer-sand"
        return "mdi:timer-off-outline"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return ETA attributes."""
        attrs: dict[str, Any] = {}
        state = self.grill_state
        if state:
            attrs["current_temp"] = probe_value(state.get(self._temp_field))
            target = state.get(self._target_field, 0)
            attrs["target_temp"] = target if target and target > 0 else None
        attrs["rate_per_minute"] = (
            round(self._rate_per_minute, 2)
            if self._rate_per_minute is not None
            else None
        )
        attrs["raw_eta_minutes"] = (
            round(self._raw_eta, 1) if self._raw_eta is not None else None
        )
        attrs["samples_collected"] = len(self._samples)
        if self._attr_native_value is not None and self._attr_native_value > 0:
            eta_time = datetime.now(timezone.utc) + timedelta(
                minutes=self._attr_native_value
            )
            attrs["eta_timestamp"] = eta_time.isoformat()
        else:
            attrs["eta_timestamp"] = None
        return attrs

    def _prune_samples(self, now: float) -> None:
        """Keep only samples inside the ETA regression window."""
        cutoff = now - ETA_WINDOW.total_seconds()
        while self._samples and self._samples[0][0] < cutoff:
            self._samples.popleft()

    def _reset_estimate(self) -> None:
        """Clear smoothed ETA state."""
        self._attr_native_value = None
        self._rate_per_minute = None
        self._raw_eta = None

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        state = self.grill_state
        if not state:
            self._reset_estimate()
            self.async_write_ha_state()
            return

        current_temp = probe_value(state.get(self._temp_field))
        target_temp = state.get(self._target_field, 0)
        now = time.monotonic()

        if current_temp is None:
            # Probe unplugged: no samples, no estimate
            self._samples.clear()
            self._reset_estimate()
            self.async_write_ha_state()
            return

        self._samples.append((now, float(current_temp)))
        self._prune_samples(now)

        if not target_temp or target_temp <= 0:
            self._reset_estimate()
            self.async_write_ha_state()
            return

        if current_temp is not None and current_temp >= target_temp:
            self._attr_native_value = 0
            self._rate_per_minute = None
            self._raw_eta = 0
            self.async_write_ha_state()
            return

        rate = linear_regression_rate(self._samples)
        if rate is not None:
            rate = smooth_value(self._rate_per_minute, rate)
        self._rate_per_minute = rate

        if rate is None or rate <= ETA_RATE_FLOOR:
            # Keep the last smoothed ETA briefly when rate dips, but clear if none.
            if self._attr_native_value is None:
                self._raw_eta = None
            self.async_write_ha_state()
            return

        remaining = (target_temp - current_temp) / rate
        if remaining > self._MAX_ETA_MINUTES:
            self._reset_estimate()
        else:
            self._raw_eta = remaining
            previous = (
                float(self._attr_native_value)
                if self._attr_native_value not in (None, 0)
                else None
            )
            smoothed = smooth_value(previous, remaining)
            self._attr_native_value = round(max(0.0, smoothed), 1)

        self.async_write_ha_state()


class GMGRawStateSensor(GMGBaseEntity, SensorEntity):
    """Diagnostic sensor exposing the full cloud state payload as attributes."""

    _attr_translation_key = "raw_state"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:code-json"

    def __init__(self, coordinator: GMGCloudCoordinator, grill: dict) -> None:
        """Initialize the raw state sensor."""
        super().__init__(coordinator, grill)
        self._attr_unique_id = f"gmg_cloud_{self._grill_id}_raw_state"
        self._attr_native_value = "offline"
        self._payload: dict[str, Any] = {}
        self._unmapped_keys: list[str] = []
        self._app_commands: list[str] | None = None

    @property
    def available(self) -> bool:
        """Remain available so offline/raw dumps stay visible."""
        return self.coordinator.last_update_success

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the full payload plus discovery helpers."""
        attrs: dict[str, Any] = {
            "payload": self._payload,
            "unmapped_keys": self._unmapped_keys,
            "key_count": len(self._payload),
        }
        info = (self._grill_data or {}).get("info") or {}
        if info:
            attrs["grill_info_keys"] = sorted(info.keys())
        if self._app_commands is not None:
            attrs["app_commands"] = self._app_commands
        tcp = None
        if self.coordinator.data:
            tcp = self.coordinator.data.get("tcp_probe")
        if tcp:
            attrs["tcp_probe"] = tcp
        return attrs

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        data = self._grill_data
        if data and data.get("state"):
            raw = dict(data["state"])
            # appCommands only as a decoded, short, printable list (else dropped)
            self._app_commands = decode_app_commands(raw.pop("appCommands", None))
            state = redact_secrets(raw)
            self._payload = state
            self._unmapped_keys = sorted(
                key for key in state if key not in KNOWN_STATE_KEYS
            )
            if data.get("pending"):
                self._attr_native_value = STATUS_WAITING_FOR_GRILL
            else:
                self._attr_native_value = f"{len(state)}_keys"
        else:
            self._payload = {}
            self._unmapped_keys = []
            self._app_commands = None
            self._attr_native_value = "offline"
        self.async_write_ha_state()


class GMGDynamicFieldSensor(GMGBaseEntity, SensorEntity):
    """Disabled-by-default diagnostic sensor for an unmapped cloud state field."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_icon = "mdi:variable"

    def __init__(
        self,
        coordinator: GMGCloudCoordinator,
        grill: dict,
        field_name: str,
    ) -> None:
        """Initialize a dynamic field sensor."""
        super().__init__(coordinator, grill)
        self._field_name = field_name
        self._attr_unique_id = f"gmg_cloud_{self._grill_id}_field_{field_name}"
        self._attr_name = f"Cloud field {field_name}"
        self._attr_native_value = None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Identify the raw JSON key."""
        return {"cloud_field": self._field_name}

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        state = self.grill_state
        if state and self._field_name in state:
            value = state[self._field_name]
            if isinstance(value, (dict, list)):
                self._attr_native_value = str(value)
            else:
                self._attr_native_value = value
        else:
            self._attr_native_value = None
        self.async_write_ha_state()


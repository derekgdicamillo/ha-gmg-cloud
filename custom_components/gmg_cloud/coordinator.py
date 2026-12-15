"""Data update coordinator for GMG Cloud."""
from __future__ import annotations

import logging
import time
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import GMGApiError, GMGAuthError, GMGCloudApi
from .const import (
    CONF_CAPTURE_MODE,
    DOMAIN,
    GRILL_LIST_REFRESH_SECONDS,
    SCAN_BURST_DURATION,
    SCAN_INTERVAL,
    SCAN_INTERVAL_ACTIVE,
    SCAN_INTERVAL_BURST,
    SCAN_INTERVAL_IDLE,
)
from .util import account_auth_type, command_block_reason, is_pending_state

if TYPE_CHECKING:
    from .capture import CaptureRecorder
    from .discovery import FieldDiscovery

_LOGGER = logging.getLogger(__name__)


class GMGCloudCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator that polls GMG cloud state with adaptive intervals."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        api: GMGCloudApi,
        *,
        capture: CaptureRecorder | None = None,
        discovery: FieldDiscovery | None = None,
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
        self.entry = entry
        self.capture = capture
        self.discovery = discovery
        self._burst_until = 0.0
        self._last_grill_list_refresh = 0.0
        self._tcp_probed = False
        self.last_tcp_probe: dict[str, Any] | None = None
        self.seen_state_keys: set[str] = set()
        self.seen_grill_keys: set[str] = set()
        self._sibling_records: dict[str, list[dict[str, Any]]] = {}
        self.account_auth_type: str | None = None
        self._warned_backlog: set[str] = set()

    @property
    def capture_enabled(self) -> bool:
        """Return whether opt-in capture mode is enabled."""
        return bool(self.entry.options.get(CONF_CAPTURE_MODE, False))

    def trigger_burst(self, duration: float | None = None) -> None:
        """Briefly poll faster after a command so the UI catches up."""
        seconds = SCAN_BURST_DURATION if duration is None else max(duration, SCAN_BURST_DURATION)
        self._burst_until = max(self._burst_until, time.monotonic() + seconds)
        self.update_interval = timedelta(seconds=SCAN_INTERVAL_BURST)
        _LOGGER.debug(
            "Burst polling activated for %ds at %ds interval",
            seconds,
            SCAN_INTERVAL_BURST,
        )

    async def _async_refresh_grill_list(self) -> list[dict]:
        """Refresh GET /grill periodically so list fields stay current."""
        grills = await self.api.async_get_grills()
        self._last_grill_list_refresh = time.monotonic()
        if self.account_auth_type is None:
            try:
                self.account_auth_type = account_auth_type(
                    await self.api.async_get_account_id()
                )
            except GMGApiError:
                pass
        for grill in grills:
            self.seen_grill_keys.update(grill.keys())
            if self.discovery:
                self.discovery.observe_grill_info(grill)
        runtime = getattr(self.entry, "runtime_data", None)
        if runtime is not None and hasattr(runtime, "grills"):
            runtime.grills = grills
        return grills

    async def _async_maybe_tcp_probe(self) -> None:
        """Run a one-shot passive TCP probe when capture mode is on."""
        if not self.capture_enabled or self._tcp_probed:
            return
        self._tcp_probed = True
        from .tcp_probe import async_passive_tcp_probe

        result = await async_passive_tcp_probe()
        self.last_tcp_probe = result
        if self.capture and self.capture.enabled:
            self.capture.record("tcp_probe", result)

    async def _async_inspect_siblings(self, grill: dict) -> None:
        """Read-only look at the other local/remote record while a grill is not ready."""
        grill_id = grill.get("grillId")
        try:
            records = await self.api.async_get_sibling_records(grill)
        except GMGApiError as err:
            _LOGGER.debug("Sibling record check failed for %s: %s", grill_id, err)
            return
        self._sibling_records[grill_id] = records
        for rec in records:
            queued = rec.get("queued_commands") or []
            if queued and grill_id not in self._warned_backlog:
                self._warned_backlog.add(grill_id)
                _LOGGER.warning(
                    "GMG cloud holds %d queued command(s) %s on the %r record of "
                    "grill %s. They were queued while the grill was not checking "
                    "in and may run when it does. This integration cannot clear them.",
                    len(queued),
                    queued,
                    rec.get("connectionType"),
                    grill_id,
                )

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch state for all known grills."""
        try:
            if self.capture:
                self.capture.set_enabled(self.capture_enabled)

            now = time.monotonic()
            grills = self.api.get_cached_grills()
            list_refreshed = False
            if (
                not grills
                or now - self._last_grill_list_refresh >= GRILL_LIST_REFRESH_SECONDS
            ):
                grills = await self._async_refresh_grill_list()
                list_refreshed = True

            await self._async_maybe_tcp_probe()

            data: dict[str, Any] = {"grills": {}, "tcp_probe": self.last_tcp_probe}
            any_active = False
            for grill in grills:
                grill_id = grill.get("grillId")
                if not grill_id:
                    continue
                state = await self.api.async_get_grill_state(grill)
                if state:
                    self.seen_state_keys.update(state.keys())
                    if self.discovery:
                        self.discovery.observe_state(state)
                    if self.capture and self.capture.enabled:
                        self.capture.observe_state(grill_id, state)
                elif self.capture and self.capture.enabled:
                    self.capture.observe_state(grill_id, None)

                pending = is_pending_state(state)
                data["grills"][grill_id] = {
                    "info": grill,
                    "state": state,
                    # Not "online" until the grill has actually reported to GMG
                    "online": state is not None and not pending,
                    "pending": pending,
                    "pending_message": (state or {}).get("message") if pending else None,
                }
                entry = data["grills"][grill_id]
                block = command_block_reason(entry)
                self.api.set_grill_ready(grill_id, block)
                entry["command_block_reason"] = block
                if block and (list_refreshed or grill_id not in self._sibling_records):
                    await self._async_inspect_siblings(grill)
                entry["other_records"] = self._sibling_records.get(grill_id, [])
                entry["account_auth_type"] = self.account_auth_type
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

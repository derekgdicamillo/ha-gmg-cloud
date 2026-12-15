"""Diagnostics support for GMG Cloud."""
from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant

from . import GMGConfigEntry
from .const import (
    CAPTURE_DIAG_TAIL_LINES,
    CONF_CAPTURE_MODE,
    CONF_REFRESH_TOKEN,
    SECRET_CLOUD_KEYS,
)

TO_REDACT = {
    CONF_EMAIL,
    CONF_PASSWORD,
    CONF_REFRESH_TOKEN,
    "Authorization",
    *SECRET_CLOUD_KEYS,
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: GMGConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    data = entry.runtime_data
    coordinator = data.coordinator

    grill_summaries = []
    for grill in data.grills:
        grill_id = grill.get("grillId")
        live = None
        if coordinator.data:
            live = coordinator.data.get("grills", {}).get(grill_id)
        grill_summaries.append(
            {
                "info": {
                    "grillId": grill.get("grillId"),
                    "grillName": grill.get("grillName"),
                    "connectionType": grill.get("connectionType"),
                    "bleName": grill.get("bleName"),
                    "info_keys": sorted(grill.keys()),
                },
                "preferred_mode": data.preferred_modes.get(grill_id),
                "online": bool(live and live.get("online")),
                "pending": bool(live and live.get("pending")),
                "command_block_reason": live.get("command_block_reason") if live else None,
                "other_records": (live or {}).get("other_records", []),
                "state": async_redact_data(live.get("state"), TO_REDACT)
                if live and live.get("state")
                else None,
                "state_keys": sorted((live.get("state") or {}).keys())
                if live and live.get("state")
                else [],
            }
        )

    capture_tail: list[dict[str, Any]] = []
    capture_path = None
    if data.capture is not None:
        capture_path = str(data.capture.path)
        capture_tail = await hass.async_add_executor_job(
            data.capture.read_tail, CAPTURE_DIAG_TAIL_LINES
        )

    discovery = data.discovery.summary() if data.discovery else {}

    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "options": {
            "capture_mode": bool(entry.options.get(CONF_CAPTURE_MODE, False)),
        },
        "coordinator": {
            "last_update_success": coordinator.last_update_success,
            "update_interval": (
                coordinator.update_interval.total_seconds()
                if coordinator.update_interval
                else None
            ),
            "seen_state_keys": sorted(coordinator.seen_state_keys),
            "seen_grill_keys": sorted(coordinator.seen_grill_keys),
            "tcp_probe": coordinator.last_tcp_probe,
            "account_auth_type": getattr(coordinator, "account_auth_type", None),
        },
        "discovery": discovery,
        "capture": {
            "enabled": bool(entry.options.get(CONF_CAPTURE_MODE, False)),
            "path": capture_path,
            "recent": async_redact_data(capture_tail, TO_REDACT),
        },
        "grills": grill_summaries,
    }

"""Diagnostics support for GMG Cloud."""
from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant

from . import GMGConfigEntry
from .const import CONF_REFRESH_TOKEN

TO_REDACT = {CONF_EMAIL, CONF_PASSWORD, CONF_REFRESH_TOKEN, "Authorization"}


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
                },
                "preferred_mode": data.preferred_modes.get(grill_id),
                "online": bool(live and live.get("online")),
                "state": live.get("state") if live else None,
            }
        )

    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "coordinator": {
            "last_update_success": coordinator.last_update_success,
            "update_interval": (
                coordinator.update_interval.total_seconds()
                if coordinator.update_interval
                else None
            ),
        },
        "grills": grill_summaries,
    }

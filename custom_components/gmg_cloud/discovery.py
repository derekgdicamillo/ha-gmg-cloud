"""Detect new/changed GMG cloud field names and enum values."""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir

from .const import (
    DOMAIN,
    KNOWN_ENUM_VALUES,
    KNOWN_GRILL_INFO_KEYS,
    KNOWN_STATE_KEYS,
)

_LOGGER = logging.getLogger(__name__)


class FieldDiscovery:
    """Track unseen keys/enums and raise repair issues when found."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Initialize discovery tracker."""
        self.hass = hass
        self.entry_id = entry_id
        self._seen_unknown_keys: set[str] = set()
        self._seen_unknown_enums: set[tuple[str, str]] = set()
        self.unknown_state_keys: set[str] = set()
        self.unknown_grill_keys: set[str] = set()
        self.unknown_enums: dict[str, set[Any]] = {}

    def observe_state(self, state: dict[str, Any] | None) -> None:
        """Inspect a grill state payload for unknown keys/values."""
        if not state:
            return
        for key, value in state.items():
            if key not in KNOWN_STATE_KEYS:
                self.unknown_state_keys.add(key)
                self._maybe_issue_key("state", key)
            if key in KNOWN_ENUM_VALUES:
                self._check_enum(key, value)

    def observe_grill_info(self, info: dict[str, Any] | None) -> None:
        """Inspect a grill list item for unknown keys."""
        if not info:
            return
        for key in info:
            if key not in KNOWN_GRILL_INFO_KEYS:
                self.unknown_grill_keys.add(key)
                self._maybe_issue_key("grill", key)

    def _check_enum(self, field: str, value: Any) -> None:
        known = KNOWN_ENUM_VALUES.get(field, frozenset())
        try:
            normalized: Any = int(value) if value is not None else None
        except (TypeError, ValueError):
            normalized = value
        if normalized is None or normalized in known:
            return
        self.unknown_enums.setdefault(field, set()).add(normalized)
        marker = (field, str(normalized))
        if marker in self._seen_unknown_enums:
            return
        self._seen_unknown_enums.add(marker)
        _LOGGER.warning(
            "GMG cloud returned unknown enum %s=%s (known: %s)",
            field,
            normalized,
            sorted(known),
        )
        ir.create_issue(
            self.hass,
            DOMAIN,
            f"unknown_enum_{field}_{normalized}",
            is_fixable=True,
            severity=ir.IssueSeverity.WARNING,
            translation_key="unknown_enum",
            translation_placeholders={
                "field": field,
                "value": str(normalized),
            },
        )

    def _maybe_issue_key(self, scope: str, key: str) -> None:
        marker = f"{scope}:{key}"
        if marker in self._seen_unknown_keys:
            return
        self._seen_unknown_keys.add(marker)
        _LOGGER.warning("GMG cloud returned unknown %s field: %s", scope, key)
        ir.create_issue(
            self.hass,
            DOMAIN,
            f"unknown_field_{scope}_{key}",
            is_fixable=True,
            severity=ir.IssueSeverity.WARNING,
            translation_key="unknown_field",
            translation_placeholders={
                "scope": scope,
                "field": key,
            },
        )

    @callback
    def summary(self) -> dict[str, Any]:
        """Return a diagnostics-friendly discovery summary."""
        return {
            "unknown_state_keys": sorted(self.unknown_state_keys),
            "unknown_grill_keys": sorted(self.unknown_grill_keys),
            "unknown_enums": {
                key: sorted(values, key=lambda item: str(item))
                for key, values in self.unknown_enums.items()
            },
        }

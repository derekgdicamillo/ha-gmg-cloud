"""Detect new/changed GMG cloud field names and enum values."""
from __future__ import annotations

import logging
import threading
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

    @callback
    def async_cleanup_resolved_issues(self) -> None:
        """Delete repair issues for keys/enums that are now known (from older versions)."""
        for scope, keys in (
            ("state", KNOWN_STATE_KEYS),
            ("grill", KNOWN_GRILL_INFO_KEYS),
        ):
            for key in keys:
                # No-op when the issue does not exist
                ir.async_delete_issue(self.hass, DOMAIN, f"unknown_field_{scope}_{key}")
        for field, known in KNOWN_ENUM_VALUES.items():
            for value in known:
                ir.async_delete_issue(
                    self.hass, DOMAIN, f"unknown_enum_{field}_{value}"
                )
        # Clear every leftover unknown-field issue; fields that are still
        # unknown are re-raised by observe_state/observe_grill_info on first poll.
        try:
            registry = ir.async_get(self.hass)
            stale = [
                issue_id
                for (domain, issue_id) in list(registry.issues)
                if domain == DOMAIN and str(issue_id).startswith("unknown_field_")
            ]
        except Exception:  # noqa: BLE001
            stale = []
        for issue_id in stale:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)

    @callback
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

    @callback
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
        self._create_issue(
            f"unknown_enum_{field}_{normalized}",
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
        self._create_issue(
            f"unknown_field_{scope}_{key}",
            translation_key="unknown_field",
            translation_placeholders={
                "scope": scope,
                "field": key,
            },
        )

    def _create_issue(
        self,
        issue_id: str,
        *,
        translation_key: str,
        translation_placeholders: dict[str, str],
    ) -> None:
        """Create a repair issue safely from either the event loop or a thread.

        All current callers (setup and coordinator refresh) run inside the
        event loop, where the sync ``ir.create_issue`` raises RuntimeError.
        Use the loop-safe ``ir.async_create_issue`` there, and fall back to
        the threadsafe helper if this is ever reached from an executor thread.
        """
        kwargs: dict[str, Any] = {
            "is_fixable": False,
            "severity": ir.IssueSeverity.WARNING,
            "translation_key": translation_key,
            "translation_placeholders": translation_placeholders,
        }
        if getattr(self.hass, "loop_thread_id", None) == threading.get_ident():
            ir.async_create_issue(self.hass, DOMAIN, issue_id, **kwargs)
        else:
            ir.create_issue(self.hass, DOMAIN, issue_id, **kwargs)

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

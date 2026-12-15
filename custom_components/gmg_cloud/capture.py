"""Opt-in redacted capture of GMG cloud traffic for discovery."""
from __future__ import annotations

import base64
import json
import logging
import re
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant

from .const import (
    CAPTURE_DIAG_TAIL_LINES,
    CAPTURE_DIRNAME,
    CAPTURE_MAX_BYTES,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

_REDACT_KEYS = {
    "email",
    "password",
    "refresh_token",
    "id_token",
    "access_token",
    "Authorization",
    "authorization",
    "username",
    "UserName",
    "Password",
    "RefreshToken",
    "IdToken",
    "AccessToken",
    # Grill list / state secrets
    "encKey",
    "pk",
    "sk",
}

_SENSITIVE_SUBSTRINGS = ("token", "password", "secret", "authorization", "email")


def jwt_claims(token: str | None) -> dict[str, Any] | None:
    """Decode JWT payload claims without verification (for exp/iat only)."""
    if not token or token.count(".") < 2:
        return None
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload.encode("ascii")))
        if not isinstance(data, dict):
            return None
        return {
            key: data[key]
            for key in ("exp", "iat", "auth_time", "token_use", "iss", "aud")
            if key in data
        }
    except Exception:  # noqa: BLE001
        return None


def _mask_identifier(value: str) -> str:
    """Mask serial-like identifiers, keeping a short suffix."""
    if len(value) <= 4:
        return "***"
    return f"***{value[-4:]}"


def redact_payload(value: Any) -> Any:
    """Recursively redact secrets and serials from capture payloads."""
    if isinstance(value, Mapping):
        out: dict[str, Any] = {}
        for key, item in value.items():
            key_l = str(key).lower()
            if key in _REDACT_KEYS or any(s in key_l for s in _SENSITIVE_SUBSTRINGS):
                out[str(key)] = "**REDACTED**"
            elif key_l in {"grillid", "serial", "serialnumber", "bleid"}:
                out[str(key)] = (
                    _mask_identifier(str(item)) if item is not None else None
                )
            elif key_l in {"email", "username"}:
                out[str(key)] = "**REDACTED**"
            else:
                out[str(key)] = redact_payload(item)
        return out
    if isinstance(value, list):
        return [redact_payload(item) for item in value]
    if isinstance(value, str):
        # Redact emails and long JWTs accidentally embedded in strings
        if "@" in value and "." in value.split("@")[-1]:
            return "**REDACTED_EMAIL**"
        if value.count(".") == 2 and len(value) > 40:
            return "**REDACTED_JWT**"
        if re.fullmatch(r"[A-Za-z0-9_\-]{20,}", value):
            return _mask_identifier(value)
    return value


class CaptureRecorder:
    """Append-only rotating JSONL capture under the HA config directory."""

    def __init__(self, hass: HomeAssistant, entry_id: str, enabled: bool) -> None:
        """Initialize the recorder."""
        self.hass = hass
        self.entry_id = entry_id
        self.enabled = enabled
        self._dir = Path(hass.config.path(CAPTURE_DIRNAME))
        self._path = self._dir / f"capture_{entry_id}.jsonl"
        self._prev_state_keys: dict[str, set[str]] = {}
        self._prev_values: dict[str, dict[str, Any]] = {}

    def set_enabled(self, enabled: bool) -> None:
        """Enable or disable capture without recreating the recorder."""
        self.enabled = enabled

    @property
    def path(self) -> Path:
        """Return the capture file path."""
        return self._path

    def _rotate_if_needed(self) -> None:
        """Rotate the capture file when it exceeds the size budget."""
        if not self._path.exists():
            return
        if self._path.stat().st_size < CAPTURE_MAX_BYTES:
            return
        rotated = self._path.with_suffix(
            f".{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}.jsonl"
        )
        self._path.rename(rotated)
        _LOGGER.info("Rotated GMG capture file to %s", rotated.name)

    def record(self, event_type: str, payload: dict[str, Any]) -> None:
        """Write one redacted capture event (no-op when disabled)."""
        if not self.enabled:
            return

        def _write() -> None:
            self._dir.mkdir(parents=True, exist_ok=True)
            self._rotate_if_needed()
            record = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "domain": DOMAIN,
                "entry_id": self.entry_id,
                "event": event_type,
                "payload": redact_payload(payload),
            }
            with self._path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, default=str) + "\n")

        try:
            _write()
        except OSError as err:
            _LOGGER.warning("Failed to write GMG capture: %s", err)

    def record_http(
        self,
        *,
        method: str,
        url: str,
        status: int | None,
        request_meta: dict[str, Any] | None = None,
        response_body: Any = None,
        auth_claims: dict[str, Any] | None = None,
    ) -> None:
        """Record an HTTP exchange without Authorization material."""
        self.record(
            "http",
            {
                "method": method,
                "url": url,
                "status": status,
                "request": request_meta or {},
                "response": response_body,
                "auth_claims": auth_claims,
            },
        )

    def observe_state(self, grill_id: str, state: dict[str, Any] | None) -> None:
        """Record field additions/changes for a grill state payload."""
        if not self.enabled:
            return
        safe_id = _mask_identifier(str(grill_id))
        keys = set(state.keys()) if state else set()
        prev_keys = self._prev_state_keys.get(grill_id, set())
        added = sorted(keys - prev_keys)
        removed = sorted(prev_keys - keys)
        changes: dict[str, Any] = {}
        prev_vals = self._prev_values.get(grill_id, {})
        if state:
            for key, value in state.items():
                if key in prev_vals and prev_vals[key] != value:
                    changes[key] = {"from": prev_vals[key], "to": value}
            self._prev_values[grill_id] = dict(state)
        else:
            self._prev_values[grill_id] = {}
        self._prev_state_keys[grill_id] = keys
        if added or removed or changes:
            self.record(
                "state_diff",
                {
                    "grill_id": safe_id,
                    "added_keys": added,
                    "removed_keys": removed,
                    "changed": changes,
                    "key_count": len(keys),
                },
            )

    def read_tail(self, max_lines: int = CAPTURE_DIAG_TAIL_LINES) -> list[dict[str, Any]]:
        """Return the last N JSONL records for diagnostics/export."""
        if not self._path.exists():
            return []
        try:
            lines = self._path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        out: list[dict[str, Any]] = []
        for line in lines[-max_lines:]:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out

    def export_snapshot(self) -> Path:
        """Copy current capture to a timestamped snapshot file and return its path."""
        self._dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        target = self._dir / f"snapshot_{self.entry_id}_{stamp}.jsonl"
        if self._path.exists():
            target.write_text(self._path.read_text(encoding="utf-8"), encoding="utf-8")
        else:
            target.write_text("", encoding="utf-8")
        return target

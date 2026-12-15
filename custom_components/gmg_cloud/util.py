"""Pure helpers shared by the integration and unit tests."""
from __future__ import annotations

from collections import deque
from typing import Any

from .const import (
    BLOCK_REASON_OFFLINE,
    BLOCK_REASON_PENDING,
    ETA_MIN_SAMPLES,
    ETA_SMOOTH_ALPHA,
    PENDING_STATUS,
    PROBE_UNPLUGGED_MIN_F,
    PROFILE_REMAINING_NONE,
    SECRET_CLOUD_KEYS,
)


def dedupe_grills(grills: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse the grill list to one entry per grillId.

    GMG returns the same grill once as "local" and once as "remote". The
    "remote" entry is the one usable for cloud polling, so it wins; keys it
    lacks are filled in from the other entries. First-seen order is kept.
    """
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for grill in grills or []:
        if not isinstance(grill, dict):
            continue
        grill_id = grill.get("grillId")
        if not grill_id:
            order.append(f"__nokey{len(order)}")
            merged[order[-1]] = dict(grill)
            continue
        if grill_id not in merged:
            order.append(grill_id)
            merged[grill_id] = dict(grill)
            continue
        current = merged[grill_id]
        if grill.get("connectionType") == "remote" and current.get("connectionType") != "remote":
            new = dict(grill)
            for key, value in current.items():
                new.setdefault(key, value)
            merged[grill_id] = new
        else:
            for key, value in grill.items():
                current.setdefault(key, value)
    return [merged[key] for key in order]


def redact_secrets(data: dict[str, Any] | None) -> dict[str, Any]:
    """Return a shallow copy with grill secrets (encKey, pk, sk) masked."""
    return {
        key: ("**REDACTED**" if key in SECRET_CLOUD_KEYS else value)
        for key, value in (data or {}).items()
    }


def is_pending_state(state: dict[str, Any] | None) -> bool:
    """Return True when the cloud says the grill has not connected yet."""
    return bool(
        state
        and state.get("status") == PENDING_STATUS
        and "grillState" not in state
        and "grillTemp" not in state
    )


def command_block_reason(live: dict[str, Any] | None) -> str | None:
    """Return why a command must not be sent now, or None when it is safe.

    GMG queues every PUT /command in the cloud (appCommands) whether or not the
    grill is listening, and a queued command can run whenever the grill next
    checks in. A grill that is pending (has never reported) or offline (404)
    must therefore not be sent commands, least of all power-on.
    """
    if not live:
        return None  # nothing polled yet: do not guess
    if live.get("pending"):
        return BLOCK_REASON_PENDING
    if live.get("state") is None:
        return BLOCK_REASON_OFFLINE
    return None


def account_auth_type(account_id: str | None) -> str | None:
    """Return the sign-in type prefix of a GMG account id ("cognito", "google", ...)."""
    if not account_id or "." not in account_id:
        return None
    return account_id.split(".", 1)[0] or None


def decode_app_commands(value: Any, *, limit: int = 20) -> list[str] | None:
    """Decode appCommands (list of Node Buffer dicts or strings) to short text.

    Returns None unless every entry is short printable ASCII, so nothing
    unexpected is ever surfaced.
    """
    if not isinstance(value, list) or len(value) > limit:
        return None
    out: list[str] = []
    for item in value:
        if isinstance(item, dict) and item.get("type") == "Buffer":
            raw = item.get("data")
            if not isinstance(raw, list) or not all(isinstance(b, int) and 0 <= b < 256 for b in raw):
                return None
            text = bytes(raw).decode("latin-1")
        elif isinstance(item, str):
            text = item
        else:
            return None
        if len(text) > 32 or not all(32 <= ord(ch) < 127 for ch in text):
            return None
        out.append(text)
    return out


def linear_regression_rate(samples: deque[tuple[float, float]]) -> float | None:
    """Compute rate of change (units per minute) via linear regression."""
    n = len(samples)
    if n < ETA_MIN_SAMPLES:
        return None

    t0 = samples[0][0]
    sum_x = sum_y = sum_xx = sum_xy = 0.0
    for ts, val in samples:
        x = (ts - t0) / 60.0
        sum_x += x
        sum_y += val
        sum_xx += x * x
        sum_xy += x * val

    denom = n * sum_xx - sum_x * sum_x
    if abs(denom) < 1e-9:
        return None

    return (n * sum_xy - sum_x * sum_y) / denom


def smooth_value(
    previous: float | None,
    new: float,
    *,
    alpha: float = ETA_SMOOTH_ALPHA,
) -> float:
    """Exponentially smooth a numeric estimate."""
    if previous is None:
        return new
    return previous * (1.0 - alpha) + new * alpha


def probe_value(raw: Any) -> float | int | None:
    """Return a food probe reading, or None when the probe is unplugged.

    GMG reports an absent probe as 0/negative or as a high sentinel (613 seen
    on a Peak/Prime; older firmware uses ~601). Anything >= 600 is not a real
    food temperature for these probes.
    """
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    if raw <= 0 or raw >= PROBE_UNPLUGGED_MIN_F:
        return None
    return raw


def probe_target_reached(
    current: float | int | None,
    target: float | int | None,
) -> bool:
    """Return True when a probe has a target and has reached/exceeded it."""
    current = probe_value(current)
    if current is None or target is None:
        return False
    try:
        current_f = float(current)
        target_f = float(target)
    except (TypeError, ValueError):
        return False
    return target_f > 0 and current_f >= target_f


def normalize_profile_remaining(raw: int | float | None) -> int | None:
    """Convert GMG profileRemainingTime to seconds, or None if unset."""
    if raw is None:
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    if value <= 0 or value == PROFILE_REMAINING_NONE:
        return None
    return value

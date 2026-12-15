"""Pure helpers shared by the integration and unit tests."""
from __future__ import annotations

import time
from collections import deque
from typing import Any

from .const import (
    BLOCK_REASON_OFFLINE,
    BLOCK_REASON_PENDING,
    ETA_MIN_SAMPLES,
    ETA_SMOOTH_ALPHA,
    PENDING_STATUS,
    PHASE_COOLING_DOWN,
    PHASE_FAULT,
    PHASE_HEATING,
    PHASE_OFF,
    PHASE_SHUTTING_DOWN,
    PHASE_SMOKING,
    PHASE_STARTING,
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


class OptimisticHold:
    """Keep showing a value HA just wrote until the cloud catches up.

    The GMG cloud lags the grill by tens of seconds. After a command HA writes
    the expected value, refreshes, and the cloud still reports the OLD value,
    which used to flip the entity back (power-on showed Heat then Off while the
    grill was really starting). A hold keeps the written value until the cloud
    reports it (or the grace window runs out, after which the cloud wins).
    """

    def __init__(self) -> None:
        """Start with no hold."""
        self.value: Any = None
        self._expires = 0.0

    def set(self, value: Any, seconds: float, now: float | None = None) -> None:
        """Hold `value` for `seconds`."""
        self.value = value
        self._expires = (time.monotonic() if now is None else now) + seconds

    def clear(self) -> None:
        """Drop the hold."""
        self.value = None
        self._expires = 0.0

    def active(self, now: float | None = None) -> bool:
        """Return True while a hold is set and its window has not ended."""
        if self.value is None:
            return False
        return (time.monotonic() if now is None else now) < self._expires

    def resolve(
        self,
        observed: Any,
        *,
        now: float | None = None,
        done: bool | None = None,
    ) -> Any:
        """Return what to show given the value the cloud reports.

        `done` overrides "the cloud now matches the held value" for cases where
        another observed state also means the command took effect.
        """
        if self.value is None:
            return observed
        matched = (observed == self.value) if done is None else done
        if matched or not self.active(now):
            self.clear()
            return observed
        return self.value


def grill_is_on(grill_state: int) -> bool:
    """Return True when the cloud says the grill is actively heating/smoking."""
    return grill_state in (1, 3)


def power_shows_on(
    grill_state: int,
    hold: OptimisticHold,
    *,
    now: float | None = None,
) -> bool:
    """Return whether HA should show the grill as on (Heat), honouring the hold.

    A "power on" hold keeps Heat while the cloud still says grillState 0 (the
    grill is starting). It ends as soon as the cloud reports on, or reports
    cool-down (grillState 2), which means the grill went the other way.
    A "power off" hold keeps Off while the cloud still says on (shutdown sent
    but not yet reflected); it ends when the cloud reports off or cool-down.
    """
    observed = "on" if grill_is_on(grill_state) else "off"
    if hold.value == "on":
        done = observed == "on" or grill_state == 2
    elif hold.value == "off":
        done = grill_state in (0, 2)
    else:
        done = None
    return hold.resolve(observed, now=now, done=done) == "on"


def grill_phase(
    state: dict[str, Any] | None,
    *,
    powering_on: bool = False,
    powering_off: bool = False,
) -> str:
    """Summarise the grill as off / starting / heating / smoking / shutting_down / cooling_down / fault."""
    if not state:
        return PHASE_OFF
    grill_state = int(state.get("grillState", 0) or 0)
    fire_state = state.get("fireState", 0)
    if grill_state == 2 or (grill_state != 0 and fire_state in (4, 255)):
        return PHASE_COOLING_DOWN
    if grill_state == 0:
        return PHASE_STARTING if powering_on else PHASE_OFF
    if powering_off:
        return PHASE_SHUTTING_DOWN
    if fire_state == 5:
        return PHASE_FAULT
    if fire_state == 2:
        return PHASE_STARTING
    if grill_state == 3:
        return PHASE_SMOKING
    return PHASE_HEATING


def fire_progress(state: dict[str, Any] | None) -> int | None:
    """Return fireStateProgress (0-100 %) for startup/cool-down, or None.

    None (unknown) when there is no state, the grill is off (grillState 0), or
    the value is missing or not a number. Values are clamped to 0-100.
    """
    if not state:
        return None
    if int(state.get("grillState", 0) or 0) == 0:
        return None
    raw = state.get("fireStateProgress")
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return None
    return int(max(0, min(100, raw)))


def profile_paused(state: dict[str, Any] | None) -> bool | None:
    """Return True when the cook profile is paused, None without state."""
    if not state:
        return None
    raw = state.get("curProfilePaused", 0)
    if isinstance(raw, bool):
        return raw
    try:
        return int(raw or 0) != 0
    except (TypeError, ValueError):
        return None

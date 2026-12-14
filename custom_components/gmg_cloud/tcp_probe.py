"""Passive TCP connectivity probe for the undocumented realtime host.

Protocol on remote.gmgserver.net:8061 is unknown. When capture mode is on we
only open a TCP connection, record connect success/latency/error, and close —
no bytes are written. Framing/auth are not attempted.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from .const import TCP_PORT, TCP_PROBE_TIMEOUT, TCP_SERVER

_LOGGER = logging.getLogger(__name__)


async def async_passive_tcp_probe(
    *,
    host: str = TCP_SERVER,
    port: int = TCP_PORT,
    timeout: float = TCP_PROBE_TIMEOUT,
) -> dict[str, Any]:
    """Attempt a connect-only probe; never send application data."""
    started = time.monotonic()
    result: dict[str, Any] = {
        "host": host,
        "port": port,
        "connected": False,
        "latency_ms": None,
        "error": None,
        "bytes_sent": 0,
        "note": "passive_connect_only",
    }
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port),
            timeout=timeout,
        )
        result["connected"] = True
        result["latency_ms"] = round((time.monotonic() - started) * 1000, 1)
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:  # noqa: BLE001
            pass
        # Drain unread without interpreting
        try:
            reader.feed_eof()
        except Exception:  # noqa: BLE001
            pass
        _LOGGER.info(
            "GMG realtime TCP probe connected to %s:%s in %sms (no data sent)",
            host,
            port,
            result["latency_ms"],
        )
    except Exception as err:  # noqa: BLE001
        result["latency_ms"] = round((time.monotonic() - started) * 1000, 1)
        result["error"] = f"{type(err).__name__}: {err}"
        _LOGGER.info(
            "GMG realtime TCP probe failed for %s:%s: %s",
            host,
            port,
            result["error"],
        )
    return result

"""API client records redacted traffic when capture is attached."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest

from custom_components.gmg_cloud.api import GMGCloudApi
from custom_components.gmg_cloud.capture import CaptureRecorder


def _mock_response(status: int, payload: Any = None, text: str = "") -> MagicMock:
    """Build an async context-manager response mock."""
    response = MagicMock()
    response.status = status
    if payload is not None:
        body = json.dumps(payload).encode()
    else:
        body = text.encode()
    response.read = AsyncMock(return_value=body)
    response.__aenter__ = AsyncMock(return_value=response)
    response.__aexit__ = AsyncMock(return_value=None)
    return response


@pytest.mark.asyncio
async def test_api_records_state_and_command(tmp_path: Path, grill: dict, grill_state: dict) -> None:
    """GET state and PUT command are captured without Authorization material."""
    hass = MagicMock()
    hass.config.path = lambda *parts: str(tmp_path.joinpath(*parts))
    hass.async_add_executor_job = AsyncMock(side_effect=lambda fn, *a: fn(*a))

    session = MagicMock(spec=aiohttp.ClientSession)
    session.closed = False
    api = GMGCloudApi(hass, "user@example.com", password="secret", session=session)
    api._id_token = "id-token"
    recorder = CaptureRecorder(hass, "e1", enabled=True)
    api.set_capture(recorder)

    session.request = MagicMock(return_value=_mock_response(200, grill_state))
    await api.async_get_grill_state(grill)

    session.request = MagicMock(return_value=_mock_response(200, text="ok"))
    await api.async_set_grill_temp(grill, 250)

    lines = [json.loads(line) for line in recorder.path.read_text().splitlines()]
    assert any(item["event"] == "http" and item["payload"]["method"] == "GET" for item in lines)
    command_events = [
        item
        for item in lines
        if item["event"] == "http" and item["payload"]["method"] == "PUT"
    ]
    assert command_events
    assert command_events[0]["payload"]["request"]["command"] == "UT250!"
    blob = recorder.path.read_text()
    assert "id-token" not in blob
    assert "secret" not in blob

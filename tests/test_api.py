"""Tests for the GMG Cloud API client with mocked HTTP responses."""
from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest

from custom_components.gmg_cloud.api import GMGApiError, GMGAuthError, GMGCloudApi
from custom_components.gmg_cloud.const import API_BASE_URL, MAX_TEMP_F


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


@pytest.fixture
def api(hass) -> GMGCloudApi:
    """Authenticated API client with a mocked session."""
    session = MagicMock(spec=aiohttp.ClientSession)
    session.closed = False
    client = GMGCloudApi(
        hass,
        "user@example.com",
        password="secret",
        session=session,
    )
    client._id_token = "id-token"
    client._refresh_token = "refresh-token"
    return client


async def test_get_grills_success(api: GMGCloudApi, grill: dict) -> None:
    """List grills on HTTP 200."""
    api._session.request = MagicMock(
        return_value=_mock_response(200, [grill])
    )
    result = await api.async_get_grills()
    assert result == [grill]
    assert api.get_cached_grills() == [grill]


async def test_get_grills_raises_on_server_error(api: GMGCloudApi) -> None:
    """Non-auth failures raise GMGApiError instead of returning []."""
    api._session.request = MagicMock(
        return_value=_mock_response(500, text="boom")
    )
    with pytest.raises(GMGApiError, match="500"):
        await api.async_get_grills()


async def test_get_grill_state_offline_returns_none(
    api: GMGCloudApi, grill: dict
) -> None:
    """HTTP 404 means the grill is offline."""
    api._session.request = MagicMock(return_value=_mock_response(404, text="missing"))
    assert await api.async_get_grill_state(grill) is None


async def test_get_grill_state_success(
    api: GMGCloudApi, grill: dict, grill_state: dict
) -> None:
    """HTTP 200 returns parsed JSON state."""
    api._session.request = MagicMock(
        return_value=_mock_response(200, grill_state)
    )
    assert await api.async_get_grill_state(grill) == grill_state


async def test_auth_retry_only_once(api: GMGCloudApi, grill: dict) -> None:
    """401 triggers a single refresh retry, then raises."""
    unauthorized = _mock_response(401, text="expired")
    still_unauthorized = _mock_response(401, text="still expired")
    api._session.request = MagicMock(
        side_effect=[unauthorized, still_unauthorized]
    )

    with patch.object(api, "_async_refresh_token", AsyncMock(return_value=True)):
        with pytest.raises(GMGAuthError, match="after token refresh"):
            await api.async_get_grill_state(grill)

    assert api._session.request.call_count == 2


async def test_auth_retry_succeeds_on_second_try(
    api: GMGCloudApi, grill: dict, grill_state: dict
) -> None:
    """401 then 200 after refresh returns state."""
    unauthorized = _mock_response(401, text="expired")
    ok = _mock_response(200, grill_state)
    api._session.request = MagicMock(side_effect=[unauthorized, ok])

    with patch.object(api, "_async_refresh_token", AsyncMock(return_value=True)):
        result = await api.async_get_grill_state(grill)

    assert result == grill_state
    assert api._session.request.call_count == 2


async def test_request_timeout_raises(api: GMGCloudApi, grill: dict) -> None:
    """Timeouts become GMGApiError."""

    class TimeoutCM:
        async def __aenter__(self):
            raise TimeoutError

        async def __aexit__(self, *args):
            return None

    api._session.request = MagicMock(return_value=TimeoutCM())
    with pytest.raises(GMGApiError, match="timed out"):
        await api.async_get_grill_state(grill)


async def test_commands_use_expected_payloads(api: GMGCloudApi, grill: dict) -> None:
    """Power and temperature commands keep the known ASCII payload format."""
    sent: list[bytes] = []

    async def capture(_grill: dict, payload: bytes) -> bool:
        sent.append(payload)
        return True

    with patch.object(api, "async_send_command", side_effect=capture):
        await api.async_set_grill_temp(grill, 600)  # clamped to max
        await api.async_power_on_mode(grill, "smoke")
        await api.async_power_on_mode(grill, "pizza")
        await api.async_power_off(grill)

    assert sent[0] == f"UT{MAX_TEMP_F:03d}!".encode()
    assert sent[1] == b"UK002!"
    assert sent[2] == b"UK003!"
    assert sent[3] == b"UK004!"


async def test_grill_path_encoding(grill: dict) -> None:
    """Path segment encodes connectionType|grillId."""
    path = GMGCloudApi._grill_path(grill)
    assert path == "remote%7C41029462"


async def test_send_command_uses_put_and_octet_stream(
    api: GMGCloudApi, grill: dict
) -> None:
    """Commands go to the command endpoint as octet-stream."""
    api._session.request = MagicMock(return_value=_mock_response(200, text="ok"))
    assert await api.async_send_command(grill, b"UK001!") is True
    method, url = api._session.request.call_args.args[:2]
    kwargs = api._session.request.call_args.kwargs
    assert method == "PUT"
    assert url.startswith(f"{API_BASE_URL}/grill/")
    assert url.endswith("/command")
    assert kwargs["headers"]["Content-Type"] == "application/octet-stream"
    assert kwargs["data"] == b"UK001!"

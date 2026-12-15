"""Tests for 2.2.3: command gate for pending/offline grills and sibling-record backlog."""
from __future__ import annotations

import time
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.gmg_cloud.api import GMGCloudApi, GMGGrillNotReadyError
from custom_components.gmg_cloud.coordinator import GMGCloudCoordinator
from custom_components.gmg_cloud.util import command_block_reason

LOCAL = {"grillId": "12245117", "connectionType": "local", "grillName": "G"}
REMOTE = {"grillId": "12245117", "connectionType": "remote", "grillName": "G", "encKey": "SECRET"}
PENDING = {"status": "pending", "message": "Grill has not connected to the server yet"}
QUEUED = {
    "appCommands": [
        {"type": "Buffer", "data": [85, 75, 48, 48, 49, 33]},
        {"type": "Buffer", "data": [85, 75, 48, 48, 49, 33]},
    ],
    "pk": "p",
    "sk": "s",
}


def test_block_reason_cases() -> None:
    assert command_block_reason(None) is None  # nothing polled yet: no guessing
    assert command_block_reason({"pending": True, "state": PENDING}) == "pending"
    assert command_block_reason({"pending": False, "state": None}) == "offline"
    assert command_block_reason({"pending": False, "state": {"grillTemp": 70}}) is None


@pytest.fixture
def api(hass) -> GMGCloudApi:
    client = GMGCloudApi(hass, "u@example.com", password="x", session=MagicMock())
    client._id_token = "t"
    client._request_raw = AsyncMock(return_value=(200, b"{}"))
    return client


async def test_command_refused_when_not_ready_and_nothing_sent(api: GMGCloudApi) -> None:
    api.set_grill_ready("12245117", "pending")
    with pytest.raises(GMGGrillNotReadyError):
        await api.async_power_on_grill(REMOTE)
    with pytest.raises(GMGGrillNotReadyError):
        await api.async_set_grill_temp(REMOTE, 225)
    api._request_raw.assert_not_called()


async def test_command_sent_when_ready_or_gate_cleared(api: GMGCloudApi) -> None:
    assert await api.async_set_grill_temp(REMOTE, 225)  # gate never set
    api.set_grill_ready("12245117", "offline")
    api.set_grill_ready("12245117", None)
    assert await api.async_power_off(REMOTE)
    assert api._request_raw.await_count == 2
    # Other grills are unaffected by this grill's gate
    api.set_grill_ready("12245117", "pending")
    assert await api.async_power_off({"grillId": "999", "connectionType": "remote"})


async def test_sibling_records_report_queued_commands(api: GMGCloudApi) -> None:
    api._raw_grills = [LOCAL, REMOTE]
    states = {"local": QUEUED, "remote": PENDING}

    async def fake_state(grill: dict):
        return states[grill["connectionType"]]

    api.async_get_grill_state = fake_state  # type: ignore[method-assign]
    recs = await api.async_get_sibling_records(REMOTE)
    assert recs == [
        {
            "connectionType": "local",
            "has_state": True,
            "has_telemetry": False,
            "queued_commands": ["UK001!", "UK001!"],
        }
    ]
    assert "SECRET" not in str(recs)


async def test_sibling_records_none_when_single_record(api: GMGCloudApi) -> None:
    api._raw_grills = [REMOTE]
    assert await api.async_get_sibling_records(REMOTE) == []


async def test_coordinator_gates_pending_and_reports_backlog(api: GMGCloudApi) -> None:
    api._grills = [REMOTE]
    api._raw_grills = [LOCAL, REMOTE]

    async def fake_state(grill: dict):
        return PENDING if grill["connectionType"] == "remote" else QUEUED

    api.async_get_grill_state = fake_state  # type: ignore[method-assign]
    api.async_get_grills = AsyncMock(return_value=[REMOTE])

    coord = object.__new__(GMGCloudCoordinator)
    coord.api = api
    coord.entry = MagicMock()
    coord.entry.options = {}
    coord.entry.runtime_data = None
    coord.capture = None
    coord.discovery = None
    coord._burst_until = 0.0
    coord._last_grill_list_refresh = time.monotonic()
    coord._tcp_probed = True
    coord.last_tcp_probe = None
    coord.seen_state_keys = set()
    coord.seen_grill_keys = set()
    coord._sibling_records = {}
    coord._warned_backlog = set()
    coord.account_auth_type = None
    coord.update_interval = None

    data = await coord._async_update_data()
    live = data["grills"]["12245117"]
    assert live["pending"] and not live["online"]
    assert live["command_block_reason"] == "pending"
    assert live["other_records"][0]["queued_commands"] == ["UK001!", "UK001!"]
    with pytest.raises(GMGGrillNotReadyError):
        await api.async_power_on_grill(REMOTE)

    # Grill checks in: gate opens
    async def live_state(grill: dict):
        return {"grillState": 0, "grillTemp": 41}

    api.async_get_grill_state = live_state  # type: ignore[method-assign]
    data = await coord._async_update_data()
    assert data["grills"]["12245117"]["command_block_reason"] is None
    assert await api.async_set_grill_temp(REMOTE, 225)



def test_account_auth_type() -> None:
    from custom_components.gmg_cloud.util import account_auth_type
    assert account_auth_type("cognito.1234-abcd") == "cognito"
    assert account_auth_type("google.998877") == "google"
    assert account_auth_type(None) is None
    assert account_auth_type("noprefix") is None


async def test_get_account_id_and_header(hass) -> None:
    client = GMGCloudApi(hass, "u@example.com", password="x", session=MagicMock())
    client._id_token = "t"
    assert client._headers()["x-auth-type"] == "cognito"
    client._request_raw = AsyncMock(return_value=(200, b'{"id": "cognito.abc", "pk": "p"}'))
    assert await client.async_get_account_id() == "cognito.abc"
    client._request_raw = AsyncMock(return_value=(500, b"x"))
    assert await client.async_get_account_id() is None

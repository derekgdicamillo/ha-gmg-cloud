"""Tests for capture redaction, discovery, and TCP probe helpers."""
from __future__ import annotations

import base64
import json
import threading
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.gmg_cloud.capture import (
    CaptureRecorder,
    jwt_claims,
    redact_payload,
)
from custom_components.gmg_cloud.discovery import FieldDiscovery
from custom_components.gmg_cloud.tcp_probe import async_passive_tcp_probe


def _fake_jwt(*, exp: int = 1_700_000_000, iat: int = 1_699_999_000) -> str:
    """Build an unsigned JWT with claim metadata."""
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    payload = (
        base64.urlsafe_b64encode(
            json.dumps({"exp": exp, "iat": iat, "token_use": "id"}).encode()
        )
        .decode()
        .rstrip("=")
    )
    return f"{header}.{payload}.sig"


def test_jwt_claims_extracts_exp_without_token() -> None:
    """JWT helper returns expiry metadata only."""
    claims = jwt_claims(_fake_jwt(exp=12345, iat=12000))
    assert claims == {"exp": 12345, "iat": 12000, "token_use": "id"}


def test_redact_payload_strips_secrets_and_serials() -> None:
    """Tokens, emails, and grill ids are redacted/masked."""
    redacted = redact_payload(
        {
            "Authorization": "secret-jwt",
            "email": "cook@example.com",
            "grillId": "41029462",
            "grillTemp": 225,
            "nested": {"refresh_token": "abc", "warningCode": 2},
        }
    )
    assert redacted["Authorization"] == "**REDACTED**"
    assert redacted["email"] == "**REDACTED**"
    assert redacted["grillId"].startswith("***")
    assert redacted["grillTemp"] == 225
    assert redacted["nested"]["refresh_token"] == "**REDACTED**"
    assert redacted["nested"]["warningCode"] == 2


def test_capture_recorder_writes_jsonl(tmp_path: Path) -> None:
    """Enabled recorder appends redacted events and supports export/tail."""
    hass = MagicMock()
    hass.config.path = lambda *parts: str(tmp_path.joinpath(*parts))
    recorder = CaptureRecorder(hass, "entry1", enabled=True)
    recorder.record_http(
        method="GET",
        url="https://prime-api.gmgserver.net/v1/grill/x/state",
        status=200,
        response_body={"grillTemp": 200, "Authorization": "nope"},
        auth_claims={"exp": 99},
    )
    recorder.observe_state("41029462", {"grillTemp": 200, "mysteryField": 1})
    recorder.observe_state("41029462", {"grillTemp": 210, "mysteryField": 1})

    assert recorder.path.exists()
    lines = recorder.path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) >= 2
    first = json.loads(lines[0])
    assert first["event"] == "http"
    assert first["payload"]["response"]["Authorization"] == "**REDACTED**"
    assert first["payload"]["auth_claims"]["exp"] == 99

    snap = recorder.export_snapshot()
    assert snap.exists()
    assert snap.read_text(encoding="utf-8")
    assert len(recorder.read_tail(10)) >= 2


def test_capture_disabled_is_noop(tmp_path: Path) -> None:
    """Disabled capture writes nothing."""
    hass = MagicMock()
    hass.config.path = lambda *parts: str(tmp_path.joinpath(*parts))
    recorder = CaptureRecorder(hass, "entry1", enabled=False)
    recorder.record("http", {"x": 1})
    assert not recorder.path.exists()


def test_discovery_flags_unknown_field_and_enum() -> None:
    """Unknown keys/enums raise repair issues once, via the loop-safe helper."""
    hass = MagicMock()
    # Simulate running inside the event loop thread (setup / coordinator refresh).
    hass.loop_thread_id = threading.get_ident()
    discovery = FieldDiscovery(hass, "entry1")
    with patch("custom_components.gmg_cloud.discovery.ir") as ir_mock:
        ir_mock.IssueSeverity = MagicMock(WARNING="warning")
        ir_mock.create_issue = MagicMock(
            side_effect=RuntimeError("Cannot be called from within the event loop")
        )
        ir_mock.async_create_issue = MagicMock()
        discovery.observe_state(
            {
                "grillTemp": 200,
                "warningCode": 99,
                "brandNewKey": True,
            }
        )
        discovery.observe_state(
            {
                "grillTemp": 200,
                "warningCode": 99,
                "brandNewKey": True,
            }
        )
        discovery.observe_grill_info({"grillId": "1", "extraMeta": "x"})

        assert "brandNewKey" in discovery.unknown_state_keys
        assert "extraMeta" in discovery.unknown_grill_keys
        assert 99 in discovery.unknown_enums["warningCode"]
        # First observation creates issues; second should not duplicate markers
        assert ir_mock.async_create_issue.call_count == 3
        ir_mock.create_issue.assert_not_called()
        for call in ir_mock.async_create_issue.call_args_list:
            assert call.kwargs["is_fixable"] is False
        summary = discovery.summary()
        assert "brandNewKey" in summary["unknown_state_keys"]



def test_discovery_uses_threadsafe_helper_off_loop() -> None:
    """Outside the loop thread, the threadsafe ir.create_issue is used."""
    hass = MagicMock()
    hass.loop_thread_id = -1  # not this thread
    discovery = FieldDiscovery(hass, "entry1")
    with patch("custom_components.gmg_cloud.discovery.ir") as ir_mock:
        ir_mock.IssueSeverity = MagicMock(WARNING="warning")
        ir_mock.create_issue = MagicMock()
        ir_mock.async_create_issue = MagicMock()
        discovery.observe_grill_info({"grillId": "1", "extraMeta": "x"})
        ir_mock.create_issue.assert_called_once()
        ir_mock.async_create_issue.assert_not_called()


@pytest.mark.asyncio
async def test_passive_tcp_probe_connect_success() -> None:
    """Probe records latency and sends no application bytes."""
    writer = MagicMock()
    writer.close = MagicMock()
    writer.wait_closed = AsyncMock()
    reader = MagicMock()
    reader.feed_eof = MagicMock()

    with patch(
        "custom_components.gmg_cloud.tcp_probe.asyncio.open_connection",
        new=AsyncMock(return_value=(reader, writer)),
    ):
        result = await async_passive_tcp_probe(host="127.0.0.1", port=9, timeout=1)

    assert result["connected"] is True
    assert result["bytes_sent"] == 0
    assert result["latency_ms"] is not None
    writer.close.assert_called_once()


@pytest.mark.asyncio
async def test_passive_tcp_probe_connect_failure() -> None:
    """Probe records errors without raising."""
    with patch(
        "custom_components.gmg_cloud.tcp_probe.asyncio.open_connection",
        new=AsyncMock(side_effect=OSError("refused")),
    ):
        result = await async_passive_tcp_probe(host="127.0.0.1", port=9, timeout=0.1)

    assert result["connected"] is False
    assert "OSError" in (result["error"] or "")

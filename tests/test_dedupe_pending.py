"""Tests for 2.2.2: grill dedupe, pending state, known keys, secret redaction."""
from __future__ import annotations

import json
import threading
from unittest.mock import MagicMock, patch

from custom_components.gmg_cloud.capture import redact_payload
from custom_components.gmg_cloud.const import (
    KNOWN_GRILL_INFO_KEYS,
    KNOWN_STATE_KEYS,
    SECRET_CLOUD_KEYS,
)
from custom_components.gmg_cloud.discovery import FieldDiscovery
from custom_components.gmg_cloud.util import (
    decode_app_commands,
    dedupe_grills,
    is_pending_state,
    redact_secrets,
)

LOCAL = {
    "grillId": "12245117",
    "grillName": "GMG_PKJB_117",
    "connectionType": "local",
    "bleName": "GMG_PKJB_117",
    "localId": 0,
    "objectId": {"type": "Buffer", "data": [1]},
    "lastUpdated": "2025-04-27T22:06:35Z",
    "pk": "p",
    "sk": "s-local",
}
REMOTE = {**LOCAL, "connectionType": "remote", "localId": 1, "encKey": "SECRET", "sk": "s-remote"}


def test_dedupe_prefers_remote_either_order() -> None:
    for grills in ([LOCAL, REMOTE], [REMOTE, LOCAL]):
        out = dedupe_grills(grills)
        assert len(out) == 1
        assert out[0]["connectionType"] == "remote"
        assert out[0]["encKey"] == "SECRET"
        assert out[0]["sk"] == "s-remote"
        assert out[0]["grillId"] == "12245117"


def test_dedupe_merges_missing_keys_and_keeps_other_grills() -> None:
    remote = {"grillId": "1", "connectionType": "remote"}
    local = {"grillId": "1", "connectionType": "local", "bleName": "BLE1"}
    other = {"grillId": "2", "connectionType": "remote"}
    out = dedupe_grills([local, other, remote])
    assert [g["grillId"] for g in out] == ["1", "2"]
    assert out[0]["connectionType"] == "remote"
    assert out[0]["bleName"] == "BLE1"
    # inputs untouched
    assert "bleName" not in remote


def test_dedupe_single_and_empty() -> None:
    assert dedupe_grills([]) == []
    assert dedupe_grills([REMOTE]) == [REMOTE]


def test_pending_state_detection() -> None:
    assert is_pending_state({"status": "pending", "message": "Grill has not connected"})
    assert not is_pending_state({"status": "pending", "grillTemp": 200})
    assert not is_pending_state({"grillState": 1})
    assert not is_pending_state(None)


def test_decode_app_commands() -> None:
    cmds = [{"type": "Buffer", "data": [85, 75, 48, 48, 49, 33]}]
    assert decode_app_commands(cmds) == ["UK001!"]
    assert decode_app_commands(["UN!"]) == ["UN!"]
    assert decode_app_commands([{"type": "Buffer", "data": [0, 1]}]) is None
    assert decode_app_commands([{"x": 1}]) is None
    assert decode_app_commands("nope") is None
    assert decode_app_commands(["A" * 100]) is None


def test_redact_secrets_masks_enckey_pk_sk() -> None:
    out = redact_secrets({"encKey": "SECRET", "pk": "p", "sk": "s", "status": "pending"})
    assert out == {
        "encKey": "**REDACTED**",
        "pk": "**REDACTED**",
        "sk": "**REDACTED**",
        "status": "pending",
    }
    assert "SECRET" not in json.dumps(out)


def test_capture_redacts_grill_secrets() -> None:
    out = redact_payload({"response": [REMOTE]})
    assert "SECRET" not in json.dumps(out)
    assert out["response"][0]["encKey"] == "**REDACTED**"


def test_new_keys_are_known() -> None:
    for key in ("pk", "sk", "status", "message", "appCommands"):
        assert key in KNOWN_STATE_KEYS
    for key in ("pk", "sk", "objectId", "localId", "lastUpdated", "encKey"):
        assert key in KNOWN_GRILL_INFO_KEYS
    assert {"encKey", "pk", "sk"} <= SECRET_CLOUD_KEYS


def test_known_keys_raise_no_repair_issues() -> None:
    hass = MagicMock()
    hass.loop_thread_id = threading.get_ident()
    discovery = FieldDiscovery(hass, "e1")
    with patch("custom_components.gmg_cloud.discovery.ir") as ir_mock:
        ir_mock.IssueSeverity = MagicMock(WARNING="warning")
        discovery.observe_grill_info(REMOTE)
        discovery.observe_state({"status": "pending", "message": "m", "appCommands": [], "pk": "p", "sk": "s"})
        ir_mock.async_create_issue.assert_not_called()
        ir_mock.create_issue.assert_not_called()


def test_cleanup_deletes_resolved_issues_only() -> None:
    hass = MagicMock()
    discovery = FieldDiscovery(hass, "e1")
    with patch("custom_components.gmg_cloud.discovery.ir") as ir_mock:
        discovery.async_cleanup_resolved_issues()
        deleted = {c.args[2] for c in ir_mock.async_delete_issue.call_args_list}
    for issue in (
        "unknown_field_grill_encKey",
        "unknown_field_grill_lastUpdated",
        "unknown_field_state_status",
        "unknown_field_state_appCommands",
        "unknown_field_state_sk",
    ):
        assert issue in deleted
    assert "unknown_field_state_somethingNew" not in deleted

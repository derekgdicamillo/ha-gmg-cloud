"""Tests for 2.3.0: live Server Mode payload keys, secret redaction, probe sentinel, issue cleanup."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

from custom_components.gmg_cloud.const import KNOWN_STATE_KEYS, SECRET_CLOUD_KEYS
from custom_components.gmg_cloud.discovery import FieldDiscovery
from custom_components.gmg_cloud.util import probe_target_reached, probe_value, redact_secrets

LIVE_KEYS = [
    "alertFlags", "apiVersion", "curProfileId", "curProfilePaused", "curProfileStepId",
    "encKey", "encPayload", "fireState", "fireStateProgress", "firmwareOptionFlags",
    "firmwareVersion", "foodTemp", "foodTemp2", "grillId", "grillIp", "grillMode",
    "grillState", "grillTemp", "grillType", "highFoodProbe1Adjust", "highFoodProbe2Adjust",
    "highGrillAdjust", "lastUpdated", "lowFoodProbe1Adjust", "lowFoodProbe2Adjust",
    "lowGrillAdjust", "numProfileSteps", "objectId", "pk", "profileEnd", "profileEndMode",
    "profileId", "profileRemainingTime", "profileSteps", "setFoodTemp", "setFoodTemp2",
    "setGrillTemp", "sk", "softwarePath", "warningCode",
]


def test_every_live_key_is_known() -> None:
    assert [k for k in LIVE_KEYS if k not in KNOWN_STATE_KEYS] == []


def test_live_payload_raises_no_issues() -> None:
    discovery = FieldDiscovery(MagicMock(), "e1")
    with patch("custom_components.gmg_cloud.discovery.ir") as ir_mock:
        discovery.observe_state({k: 1 for k in LIVE_KEYS if k not in ("grillState", "fireState", "warningCode", "grillMode")})
        ir_mock.async_create_issue.assert_not_called()
        ir_mock.create_issue.assert_not_called()


def test_secrets_redacted() -> None:
    for key in ("encKey", "encPayload", "pk", "sk", "objectId", "grillIp"):
        assert key in SECRET_CLOUD_KEYS
    out = redact_secrets({"encPayload": "X", "grillIp": "192.168.1.5", "objectId": {"data": [1]}, "grillTemp": 40})
    assert out == {"encPayload": "**REDACTED**", "grillIp": "**REDACTED**", "objectId": "**REDACTED**", "grillTemp": 40}


def test_probe_sentinels() -> None:
    for raw in (613, 601, 600, 0, -40, None, "613", True):
        assert probe_value(raw) is None, raw
    assert probe_value(165) == 165
    assert probe_value(599.5) == 599.5
    # An unplugged probe never "reaches" its target
    assert probe_target_reached(613, 165) is False
    assert probe_target_reached(170, 165) is True


def test_cleanup_clears_all_stale_unknown_field_issues() -> None:
    hass = MagicMock()
    discovery = FieldDiscovery(hass, "e1")
    with patch("custom_components.gmg_cloud.discovery.ir") as ir_mock:
        registry = MagicMock()
        registry.issues = {
            ("gmg_cloud", "unknown_field_state_somethingNew"): object(),
            ("gmg_cloud", "unknown_field_grill_other"): object(),
            ("gmg_cloud", "unrelated_issue"): object(),
            ("other_domain", "unknown_field_state_x"): object(),
        }
        ir_mock.async_get.return_value = registry
        discovery.async_cleanup_resolved_issues()
        deleted = {(c.args[1], c.args[2]) for c in ir_mock.async_delete_issue.call_args_list}
    assert ("gmg_cloud", "unknown_field_state_somethingNew") in deleted
    assert ("gmg_cloud", "unknown_field_grill_other") in deleted
    assert ("gmg_cloud", "unknown_field_state_alertFlags") in deleted
    assert ("gmg_cloud", "unrelated_issue") not in deleted
    assert all(d == "gmg_cloud" for d, _ in deleted)


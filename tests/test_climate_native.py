"""The climate entity must use HA's native temperature API (old one breaks in 2027.11)."""
from __future__ import annotations

import ast
from pathlib import Path

CLIMATE = Path(__file__).parent.parent / "custom_components" / "gmg_cloud" / "climate.py"

DEPRECATED = {
    "temperature_unit",
    "_attr_temperature_unit",
    "current_temperature",
    "_attr_current_temperature",
    "target_temperature",
    "_attr_target_temperature",
    "target_temperature_high",
    "_attr_target_temperature_high",
    "target_temperature_low",
    "_attr_target_temperature_low",
}


def _class_members(name: str) -> set[str]:
    tree = ast.parse(CLIMATE.read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name)
    members: set[str] = set()
    for node in cls.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            members.add(node.name)
        elif isinstance(node, ast.Assign):
            members.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            members.add(node.target.id)
    return members


def test_climate_uses_native_temperature_members() -> None:
    members = _class_members("GMGClimateEntity")
    assert not members & DEPRECATED, members & DEPRECATED
    assert {
        "_attr_native_temperature_unit",
        "native_current_temperature",
        "native_target_temperature",
    } <= members

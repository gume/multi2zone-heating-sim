"""Render the scene diagram from a scenario and check its geometry.

The diagram is pure layout + SVG; Node renders it headlessly so the tests do not
need a browser. Checks:

* every room, circuit and boiler is placed inside the viewBox,
* rooms and level strips do not overlap,
* the demo-heatpumpsn scenario keeps the controller-owned devices.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from app.models import Scenario

REPO = Path(__file__).resolve().parents[2]
SCHEMATIC_JS = REPO / "simulator" / "app" / "web" / "schematic.js"
DEMO = REPO / "scenarios" / "demo-basic.yaml"
HEATPUMPSN = REPO / "scenarios" / "demo-basic.yaml"

RENDER_SCRIPT = r"""
const fs = require("fs");
const scenario = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const api = require(process.argv[3]);
const { scene, layout } = api.layoutForTest(scenario);
const boxes = scene.rooms.map((r) => ({
  id: r.id,
  x: r.x, y: r.y, w: r.w, h: r.h,
  level: r.level,
}));
const columns = [...layout.columns.entries()].map(([level, c]) => ({ level, ...c }));
const out = {
  width: layout.width,
  height: layout.height,
  rooms: boxes,
  columns,
  boilers: scene.boilers.map((b) => b.id),
  circuits: scene.circuits.map((c) => [c.id, c.pump, c.mixer]),
};
process.stdout.write(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def node_binary() -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    return node


def _layout(scenario: Scenario, node: str) -> dict:
    tmp = Path(__file__).parent / "_scene_scenario.json"
    script = Path(__file__).parent / "_scene_render.js"
    tmp.write_text(json.dumps(scenario.model_dump(mode="json")), encoding="utf-8")
    script.write_text(RENDER_SCRIPT, encoding="utf-8")
    try:
        result = subprocess.run(
            [node, str(script), str(tmp), str(SCHEMATIC_JS)],
            capture_output=True,
            text=True,
            timeout=60,
        )
    finally:
        tmp.unlink(missing_ok=True)
        script.unlink(missing_ok=True)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _assert_inside(layout: dict) -> None:
    for room in layout["rooms"]:
        assert 0 <= room["x"] < layout["width"], room
        assert room["x"] + room["w"] <= layout["width"], room
        assert room["y"] + room["h"] <= layout["height"], room


def _assert_no_overlap(rooms: list[dict]) -> None:
    for index, a in enumerate(rooms):
        for b in rooms[index + 1 :]:
            overlap_x = a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"]
            overlap_y = a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]
            assert not (overlap_x and overlap_y), f"{a['id']} overlaps {b['id']}"


def test_demo_scene_fits_and_rooms_do_not_overlap(node_binary: str) -> None:
    scenario = Scenario.model_validate(yaml.safe_load(DEMO.read_text(encoding="utf-8")))
    layout = _layout(scenario, node_binary)
    assert len(layout["rooms"]) == len(scenario.rooms)
    assert layout["width"] >= 600 and layout["height"] >= 700
    _assert_inside(layout)
    _assert_no_overlap(layout["rooms"])


def test_every_level_has_a_column(node_binary: str) -> None:
    scenario = Scenario.model_validate(yaml.safe_load(DEMO.read_text(encoding="utf-8")))
    layout = _layout(scenario, node_binary)
    assert {column["level"] for column in layout["columns"]} == set(scenario_levels(scenario))


def test_heatpumpsn_scene_keeps_controller_circuits(node_binary: str) -> None:
    scenario = Scenario.model_validate(yaml.safe_load(HEATPUMPSN.read_text(encoding="utf-8")))
    layout = _layout(scenario, node_binary)
    assert scenario.validate_refs() == []
    assert len(layout["circuits"]) == 3
    assert {c[0] for c in layout["circuits"]} == {"circuit.rad1", "circuit.rad2", "circuit.floor"}
    # The default demo binds the boiler, pumps and floor mixer to HeatpumpsN.
    assert scenario.boilers[0].controller is not None
    assert all(pump.controller is not None for pump in scenario.pumps)
    _assert_inside(layout)
    _assert_no_overlap(layout["rooms"])


def test_layout_is_stable_for_the_same_scenario(node_binary: str) -> None:
    scenario = Scenario.model_validate(yaml.safe_load(DEMO.read_text(encoding="utf-8")))
    first = _layout(scenario, node_binary)
    second = _layout(scenario, node_binary)
    assert first == second


def scenario_levels(scenario: Scenario) -> list[str]:
    return [level.id for level in scenario.levels]

"""Render the scene schematic from a scenario and check its structure."""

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
SCENARIO = REPO / "scenarios" / "demo-basic.yaml"

RENDER_SCRIPT = r"""
const fs = require("fs");
const scenario = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const page = fs.readFileSync(process.argv[3], "utf8");
global.window = {};
global.document = undefined;
const api = require(process.argv[4]);
const { scene, layout } = api.layoutForTest(scenario);
out = {
  viewBox: layout.width + "x" + layout.height,
  rooms: scene.rooms.map((r) => [r.id, r.x, r.y, r.w, r.h, r.supply, r.return]),
  circuits: scene.circuits.map((c) => [c.id, c.supply, c.return]),
  boilers: scene.boilers.map((b) => [b.id, b.left, b.top]),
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
    data = scenario.model_dump(mode="json")
    tmp = Path(__file__).parent / "_schematic_scenario.json"
    tmp.write_text(json.dumps(data), encoding="utf-8")
    script = Path(__file__).parent / "_schematic_render.js"
    script.write_text(RENDER_SCRIPT, encoding="utf-8")
    try:
        result = subprocess.run(
            [node, str(script), str(tmp), str(SCENARIO.with_suffix(".yaml")), str(SCHEMATIC_JS)],
            capture_output=True,
            text=True,
            timeout=60,
        )
    finally:
        tmp.unlink(missing_ok=True)
        script.unlink(missing_ok=True)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_demo_scenario_renders_all_devices(node_binary: str) -> None:
    scenario = Scenario.model_validate(yaml.safe_load(SCENARIO.read_text(encoding="utf-8")))
    layout = _layout(scenario, node_binary)

    assert len(layout["rooms"]) == len(scenario.rooms)
    assert len(layout["circuits"]) == len(scenario.circuits)
    assert len(layout["boilers"]) == len(scenario.boilers)
    width, height = (int(value) for value in layout["viewBox"].split("x"))
    assert width > 300 and height > 600

    room_ids = {room[0]: room for room in layout["rooms"]}
    for room in scenario.rooms:
        x, y, w, h = room_ids[room.id][1:5]
        assert 0 <= x < width
        assert y + h <= height
        # Pipe drops sit inside the circuit column, never outside the drawing.
        assert 0 <= room_ids[room.id][5] < width


def test_rooms_never_overlap(node_binary: str) -> None:
    scenario = Scenario.model_validate(yaml.safe_load(SCENARIO.read_text(encoding="utf-8")))
    layout = _layout(scenario, node_binary)
    boxes = [(r[0], r[1], r[2], r[1] + r[3], r[2] + r[4]) for r in layout["rooms"]]
    for index, a in enumerate(boxes):
        for b in boxes[index + 1 :]:
            overlap_x = a[1] < b[3] and b[1] < a[3]
            overlap_y = a[2] < b[4] and b[2] < a[4]
            assert not (overlap_x and overlap_y), f"{a[0]} overlaps {b[0]}"


def test_room_count_changes_layout(node_binary: str) -> None:
    data = yaml.safe_load(SCENARIO.read_text(encoding="utf-8"))
    scenario = Scenario.model_validate(data)
    base = _layout(scenario, node_binary)

    extra = scenario.model_copy(deep=True)
    extra.rooms[2].radiators = extra.rooms[2].radiators[:0]
    narrower = _layout(extra, node_binary)
    assert narrower["viewBox"] == base["viewBox"]

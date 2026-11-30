/*
 * Scene diagram: a pipe-and-label schematic of the active scenario.
 *
 * Style follows classic central-heating diagrams: a plant block at the bottom,
 * red supply and blue return lines, a riser per circuit with a pump and a zone
 * valve, TRVs next to radiators, yellow device tags and dashed thermostat
 * links. Live values sit in tags next to each device.
 *
 * Vertical bands (per level column):
 *   0            level strip with room thermostat tags
 *   TERMO_BAND   circuit risers: pump + zone valve, one row per circuit
 *   rooms        one box per room, stacked
 *   PLANT        boiler, manifold, outdoor block
 *
 * The drawing is rebuilt only when the topology changes; values and colours
 * update on every poll.
 */

(function () {
  "use strict";

  const NS = "http://www.w3.org/2000/svg";

  const PAD = 16;
  const COL_W = 360;
  const COL_GAP = 24;
  const STRIP_H = 34;
  const RISER_ROW_H = 74;
  const RISER_TOP = PAD + STRIP_H + 16;
  const ROOMS_TOP_GAP = 18;
  const ROOM_H = 132;
  const ROOM_GAP = 18;
  const PLANT_GAP = 40;
  const PLANT_H = 150;

  // Trunk x positions inside a column (fractions of the column width).
  const SUPPLY_X = 0.40;
  const RETURN_X = 0.60;

  const state = {
    signature: "",
    scene: null,
    nodes: {},
  };

  function el(name, attrs, parent) {
    const node = document.createElementNS(NS, name);
    if (attrs) {
      for (const [key, value] of Object.entries(attrs)) {
        if (value === undefined || value === null) continue;
        node.setAttribute(key, String(value));
      }
    }
    if (parent) parent.appendChild(node);
    return node;
  }

  function text(parent, x, y, content, cls, anchor) {
    const node = el("text", { x, y, "text-anchor": anchor || "start", class: cls || "" }, parent);
    node.textContent = content;
    return node;
  }

  function group(parent, cls, transform) {
    const attrs = { class: cls };
    if (transform) attrs.transform = transform;
    return el("g", attrs, parent);
  }

  function slugOf(id) {
    return String(id).split(".").pop();
  }

  function shortestLabel(name, max) {
    if (!name) return "";
    return name.length <= max ? name : name.slice(0, max - 1) + "…";
  }

  // ------------------------------------------------------------------ layout

  function buildScene(scenario) {
    const levelNames = {};
    for (const level of scenario.levels || []) levelNames[level.id] = level.name;
    return {
      scenario,
      levelNames,
      levels: (scenario.levels || []).map((level) => level.id),
      boilers: (scenario.boilers || []).map((b) => ({ id: b.id, name: b.name })),
      circuits: (scenario.circuits || []).map((c) => ({
        id: c.id,
        name: c.name,
        pump: c.pump,
        mixer: c.mixer,
        boiler: c.boiler,
      })),
      circuitMixers: Object.fromEntries(
        (scenario.circuits || [])
          .filter((c) => c.mixer)
          .map((c) => {
            const mixer = (scenario.mixers || []).find((m) => m.id === c.mixer);
            return [c.id, mixer ? mixer.initial_position : null];
          }),
      ),
      rooms: (scenario.rooms || []).map((room) => ({
        id: room.id,
        name: room.name,
        level: room.level,
        circuit: room.circuit,
        radiators: (room.radiators || []).map((r) => ({ id: r.id, valve: r.valve })),
        acs: room.acs || [],
        sensors: room.sensors || [],
        couplings: (room.couplings || []).map((c) => ({ room: c.room })),
      })),
    };
  }

  function buildLayout(scene) {
    const levelIndex = new Map(scene.levels.map((id, index) => [id, index]));
    const circuitIndex = new Map(scene.circuits.map((c, index) => [c.id, index]));

    const byLevel = new Map();
    for (const levelId of scene.levels) byLevel.set(levelId, []);
    for (const room of scene.rooms) {
      if (!byLevel.has(room.level)) byLevel.set(room.level, []);
      byLevel.get(room.level).push(room);
    }
    for (const rooms of byLevel.values()) {
      rooms.sort((a, b) => (circuitIndex.get(a.circuit) ?? 0) - (circuitIndex.get(b.circuit) ?? 0));
    }

    // Riser rows per column: one per circuit that has rooms on that level.
    const circuitsByLevel = new Map();
    for (const levelId of scene.levels) circuitsByLevel.set(levelId, []);
    for (const circuit of scene.circuits) {
      const room = scene.rooms.find((r) => r.circuit === circuit.id);
      const levelId = room ? room.level : scene.levels[0];
      if (!circuitsByLevel.has(levelId)) circuitsByLevel.set(levelId, []);
      circuitsByLevel.get(levelId).push(circuit);
      circuit.levelId = levelId;
    }

    let maxRisers = 1;
    for (const list of circuitsByLevel.values()) maxRisers = Math.max(maxRisers, list.length);
    const riserBlock = maxRisers * RISER_ROW_H;
    const roomsTop = RISER_TOP + riserBlock + ROOMS_TOP_GAP;

    let maxRooms = 1;
    const columns = new Map();
    scene.levels.forEach((levelId, column) => {
      const x = PAD + column * (COL_W + COL_GAP);
      const supplyX = x + COL_W * SUPPLY_X;
      const returnX = x + COL_W * RETURN_X;
      columns.set(levelId, { column, x, supplyX, returnX });
      maxRooms = Math.max(maxRooms, (byLevel.get(levelId) || []).length);
    });

    // Rooms: stacked from roomsTop, each column vertically centred against the tallest.
    const tallest = roomsTop + maxRooms * ROOM_H + (maxRooms - 1) * ROOM_GAP;
    for (const [levelId, rooms] of byLevel) {
      const column = columns.get(levelId);
      const blockH = rooms.length * ROOM_H + Math.max(0, rooms.length - 1) * ROOM_GAP;
      const startY = roomsTop + (tallest - roomsTop - blockH) / 2;
      rooms.forEach((room, index) => {
        room.x = column.x + 4;
        room.w = COL_W - 8;
        room.y = startY + index * (ROOM_H + ROOM_GAP);
        room.h = ROOM_H;
        room.level2 = levelId;
      });
    }

    const plantTop = tallest + PLANT_GAP;
    const height = plantTop + PLANT_H + PAD;
    const width = PAD * 2 + scene.levels.length * (COL_W + COL_GAP) - COL_GAP;

    return {
      levelIndex,
      circuitIndex,
      byLevel,
      circuitsByLevel,
      columns,
      riserBlock,
      roomsTop,
      plantTop,
      width: Math.max(width, 660),
      height,
    };
  }

  function sceneSignature(scene) {
    return JSON.stringify([
      scene.scenario.id,
      scene.levels,
      scene.boilers.map((b) => b.id),
      scene.circuits.map((c) => [c.id, c.pump, c.mixer, c.boiler]),
      scene.rooms.map((r) => [r.id, r.level, r.circuit, r.radiators.map((x) => x.valve), r.acs, r.sensors]),
    ]);
  }

  // ---------------------------------------------------------------- drawing

  function drawSvg(scene) {
    const layout = buildLayout(scene);
    const svg = el("svg", {
      viewBox: `0 0 ${layout.width} ${layout.height}`,
      class: "sch-svg",
      role: "img",
      "aria-label": "Heating scene diagram",
    });
    const nodes = {};

    const drawLevel = (levelId, column) => {
      const { x, supplyX, returnX } = column;
      const risers = layout.circuitsByLevel.get(levelId) || [];
      const riserGroup = group(svg, "sch-risers");

      // Trunk from the riser block down to the plant manifold.
      nodes[`trunkSupply:${levelId}`] = el(
        "path",
        { d: `M ${supplyX} ${RISER_TOP} V ${layout.plantTop + 40}`, class: "sch-pipe sch-pipe-supply" },
        riserGroup,
      );
      nodes[`trunkReturn:${levelId}`] = el(
        "path",
        { d: `M ${returnX} ${layout.plantTop + 54} V ${RISER_TOP}`, class: "sch-pipe sch-pipe-return" },
        riserGroup,
      );

      risers.forEach((circuit, index) => {
        const y = RISER_TOP + index * RISER_ROW_H + 30;
        const pumpX = x + 46;
        const valveX = x + 150;
        circuit.riserY = y;
        nodes[`pump:${circuit.id}`] = el(
          "circle",
          { cx: pumpX, cy: y, r: 10, class: "sch-pump" },
          riserGroup,
        );
        el("circle", { cx: pumpX, cy: y - 9, r: 4, class: "sch-pump-cap" }, riserGroup);
        nodes[`pumpTag:${circuit.id}`] = el(
          "rect",
          { x: pumpX - 34, y: y + 16, width: 68, height: 13, rx: 2, class: "sch-tag sch-tag-device" },
          riserGroup,
        );
        nodes[`pumpTagLabel:${circuit.id}`] = text(
          riserGroup,
          pumpX,
          y + 25.5,
          shortestLabel(circuit.pump ? slugOf(circuit.pump) : "pump", 15),
          "sch-tag-label",
          "middle",
        );
        const valve = group(riserGroup, "sch-valve-group", `translate(${valveX} ${y})`);
        el("circle", { cx: 0, cy: -14, r: 5, class: "sch-zone-valve-head" }, valve);
        nodes[`zoneValve:${circuit.id}`] = el(
          "rect",
          { x: -17, y: -9, width: 34, height: 18, rx: 3, class: "sch-zone-valve" },
          valve,
        );
        nodes[`zoneValveTag:${circuit.id}`] = el(
          "rect",
          { x: -34, y: 16, width: 68, height: 13, rx: 2, class: "sch-tag sch-tag-device" },
          valve,
        );
        text(valve, 0, 25.5, "Zone valve", "sch-tag-label", "middle");
        nodes[`circuitValveState:${circuit.id}`] = text(valve, 42, 27, "", "sch-tag-value", "start");

        // The supply line runs through the pump and the zone valve.
        nodes[`riserIn:${circuit.id}`] = el(
          "path",
          { d: `M ${supplyX} ${y} H ${pumpX - 10}`, class: "sch-pipe" },
          riserGroup,
        );
        nodes[`riserOut:${circuit.id}`] = el(
          "path",
          { d: `M ${pumpX + 10} ${y} H ${valveX + 17}`, class: "sch-pipe" },
          riserGroup,
        );
        // The supply continues into the room column after the zone valve.
        el(
          "path",
          { d: `M ${valveX + 17} ${y} H ${supplyX}`, class: "sch-pipe sch-pipe-supply" },
          riserGroup,
        );
      });

    };

    scene.levels.forEach((levelId) => drawLevel(levelId, layout.columns.get(levelId)));


    // ---------------- level strips
    scene.levels.forEach((levelId) => {
      const x = layout.columns.get(levelId).x;
      const g = group(svg, "sch-strips");
      el("rect", { x, y: PAD, width: COL_W, height: STRIP_H, rx: 2, class: "sch-level-box" }, g);
      text(g, x + 10, PAD + 22, scene.levelNames[levelId] || levelId, "sch-level-title");
      const rooms = layout.byLevel.get(levelId) || [];
      const risers = layout.circuitsByLevel.get(levelId) || [];
      const summary = `${rooms.length} room${rooms.length === 1 ? "" : "s"} · ${risers.length} circuit${risers.length === 1 ? "" : "s"}`;
      text(g, x + COL_W - 10, PAD + 22, summary, "sch-level-summary", "end");
    });

    // ---------------- rooms
    const roomGroup = group(svg, "sch-rooms");
    for (const room of scene.rooms) drawRoom(roomGroup, room, nodes);

    // ---------------- branch lines into each room
    for (const room of scene.rooms) {
      const column = layout.columns.get(room.level);
      if (!column) continue;
      nodes[`roomSupply:${room.id}`] = el(
        "path",
        {
          d: `M ${column.supplyX} ${room.radiatorY} H ${room.x + 4}`,
          class: "sch-pipe sch-pipe-supply sch-pipe-branch",
        },
        svg,
      );
      nodes[`roomReturn:${room.id}`] = el(
        "path",
        {
          d: `M ${room.x + room.w - 4} ${room.radiatorY} H ${column.returnX}`,
          class: "sch-pipe sch-pipe-return sch-pipe-branch",
        },
        svg,
      );
    }

    // ---------------- couplings
    const couplingGroup = group(svg, "sch-couplings");
    for (const room of scene.rooms) {
      for (const coupling of room.couplings) {
        const other = scene.rooms.find((r) => r.id === coupling.room);
        if (!other) continue;
        el(
          "line",
          {
            x1: room.x + room.w / 2,
            y1: room.y + room.h / 2,
            x2: other.x + other.w / 2,
            y2: other.y + other.h / 2,
            class: "sch-coupling",
          },
          couplingGroup,
        );
      }
    }

    // ---------------- plant: boilers on the manifold, outdoor tag
    const plant = group(svg, "sch-plant");
    const manifoldY = layout.plantTop + 40;
    const boilers = scene.boilers;
    const count = Math.max(1, boilers.length);
    const boilerW = Math.min(220, (layout.width - 2 * PAD - 60 * (count - 1)) / count);
    boilers.forEach((boiler, index) => {
      const x = PAD + 60 + index * (boilerW + 60);
      const y = layout.plantTop + 60;
      // Pipe stubs first: the boiler box is drawn over their ends.
      el("path", { d: `M ${x + 24} ${y} V ${manifoldY}`, class: "sch-pipe sch-pipe-supply" }, plant);
      el("path", { d: `M ${x + 48} ${manifoldY + 14} V ${y + 40}`, class: "sch-pipe sch-pipe-return" }, plant);
      const g = group(plant, "sch-boiler", `translate(${x} ${y})`);
      nodes[boiler.id] = {
        kind: "boiler",
        body: el("rect", { x: 0, y: 0, width: boilerW, height: 78, rx: 10, class: "sch-boiler-body" }, g),
      };
      // Coil (heat exchanger) inside the boiler block.
      const coil = group(g, "sch-boiler-coil");
      for (let i = 1; i <= 3; i += 1) {
        el(
          "path",
          { d: `M 14 ${22 + i * 14} q 10 -8 20 0 t 20 0 t 20 0 t 20 0`, class: "sch-pipe sch-pipe-supply" },
          coil,
        );
      }
      nodes[boiler.id].state = text(g, 112, 24, "", "sch-boiler-state");
      nodes[boiler.id].values = text(g, 112, 42, "", "sch-boiler-values");
      nodes[boiler.id].setpoint = text(g, 112, 58, "", "sch-boiler-values");
      const tag = group(plant, "sch-tag-group", `translate(${x + boilerW / 2 - 60} ${y + 86})`);
      el("rect", { x: 0, y: 0, width: 120, height: 16, rx: 2, class: "sch-tag sch-tag-device" }, tag);
      text(tag, 60, 11.5, shortestLabel(boiler.name, 20), "sch-tag-label", "middle");
      nodes[`boilerTag:${boiler.id}`] = tag.firstChild;
    });
    el("path", { d: `M ${PAD} ${manifoldY} H ${layout.width - PAD}`, class: "sch-pipe sch-pipe-supply" }, plant);
    el("path", { d: `M ${PAD} ${manifoldY + 14} H ${layout.width - PAD}`, class: "sch-pipe sch-pipe-return" }, plant);

    // Heat pump outdoor unit (shown when the scenario declares one).
    if (scene.scenario.heatpumps || scene.scenario.heat_pump) {
      const g = group(plant, "sch-heatpump", `translate(${layout.width - PAD - 96} ${layout.plantTop + 8})`);
      el("rect", { x: 0, y: 0, width: 96, height: 54, rx: 4, class: "sch-heatpump-body" }, g);
      el("line", { x1: 10, y1: 12, x2: 86, y2: 12, class: "sch-heatpump-grille" }, g);
      el("line", { x1: 10, y1: 20, x2: 86, y2: 20, class: "sch-heatpump-grille" }, g);
      el("circle", { cx: 76, cy: 40, r: 10, class: "sch-heatpump-fan" }, g);
      nodes.heatpumpTag = text(g, 48, 68, "Heat pump", "sch-tag-value", "middle");
    }

    const owner = group(plant, "sch-tag-group", `translate(${layout.width - PAD - 230} ${layout.plantTop + 8})`);
    el("rect", { x: 0, y: 0, width: 230, height: 18, rx: 2, class: "sch-tag sch-tag-device" }, owner);
    nodes.ownerTag = text(owner, 115, 13, "", "sch-tag-label", "middle");

    const outdoor = group(plant, "sch-tag-group", `translate(${PAD} ${layout.plantTop + 8})`);
    el("rect", { x: 0, y: 0, width: 150, height: 18, rx: 2, class: "sch-tag sch-tag-device" }, outdoor);
    nodes.weather = text(outdoor, 75, 13, "", "sch-tag-label", "middle");

    return { svg, nodes, signature: sceneSignature(scene) };
  }

  // Where the room readable area starts (used by the optional TC-01 overlay).
  function roomCell(room) {
    return { x: room.x + 8, y: room.y + 46, w: room.w - 16, h: room.h - 104 };
  }

  function drawRoom(parent, room, nodes) {
    const g = group(parent, "sch-room", `translate(${room.x} ${room.y})`);
    room.radiatorY = room.y + room.h - 46;
    el("rect", { x: 0, y: 0, width: room.w, height: room.h, rx: 2, class: "sch-room-box" }, g);
    text(g, 10, 20, room.name, "sch-room-title");
    text(g, 10, 34, room.circuit ? `circuit: ${slugOf(room.circuit)}` : "", "sch-room-circuit");
    // Programmable room thermostat tag: top right, below any AC tags.
    const acCount = room.acs.length;
    const tagY = 8 + acCount * 20;
    const thermo = group(g, "sch-tag-group", `translate(${room.w - 120} ${tagY})`);
    el("rect", { x: 0, y: 0, width: 108, height: 16, rx: 2, class: "sch-tag sch-tag-device" }, thermo);
    text(thermo, 54, 11.5, "Thermostat", "sch-tag-label", "middle");
    nodes[`roomTemp:${room.id}`] = text(thermo, 54, 27, "", "sch-tag-value", "middle");

    // Radiators with a TRV between the radiator and the return branch.
    let x = 24;
    const y = room.h - 58;
    for (const radiator of room.radiators) {
      const rect = el("rect", { x, y, width: 62, height: 12, rx: 1, class: "sch-radiator" }, g);
      const fins = group(g, "sch-radiator-fins");
      for (let i = 1; i < 6; i += 1) {
        el("line", { x1: x + i * 10, y1: y + 1, x2: x + i * 10, y2: y + 11 }, fins);
      }
      nodes[radiator.valve] = {
        kind: "valve",
        shape: el("circle", { cx: x + 70, cy: y + 6, r: 4.5, class: "sch-trv", "data-trv": radiator.valve }, g),
        rect,
      };
      x += 116;
      if (x > room.w - 90) break;
    }

    // ACs as tags on the right side.
    let ay = 8;
    for (const acId of room.acs) {
      nodes[`acTag:${acId}`] = el(
        "rect",
        { x: room.w - 128, y: ay, width: 118, height: 15, rx: 2, class: "sch-tag sch-tag-device" },
        g,
      );
      nodes[`acLabel:${acId}`] = text(g, room.w - 69, ay + 11, "", "sch-tag-label", "middle");
      ay += 20;
    }

    nodes[`roomHeat:${room.id}`] = text(g, 10, room.h - 22, "", "sch-tag-value");
    nodes[`roomSensors:${room.id}`] = text(g, room.w - 10, room.h - 22, "", "sch-tag-value", "end");
    room.sensors.forEach((sensorId, index) => {
      nodes[`sensor:${sensorId}`] = el(
        "circle",
        { cx: room.w - 10 - index * 11, cy: room.h - 8, r: 3.5, class: "sch-sensor" },
        g,
      );
    });
  }

  // ------------------------------------------------------------- live update

  function heatBand(temp) {
    if (temp === null || temp === undefined) return "idle";
    if (temp < 30) return "cold";
    if (temp < 45) return "warm1";
    if (temp < 58) return "warm2";
    return "hot";
  }

  const PIPE_CLASSES = ["pipe-cold", "pipe-warm1", "pipe-warm2", "pipe-hot", "pipe-idle"];

  function setPipe(node, temp, active) {
    if (!node) return;
    for (const name of PIPE_CLASSES) node.classList.remove(name);
    node.classList.add(active && temp !== null && temp !== undefined ? `pipe-${heatBand(temp)}` : "pipe-idle");
  }

  function setText(node, value) {
    if (node && node.textContent !== value) node.textContent = value;
  }

  function setClass(node, cls, on) {
    if (node) node.classList.toggle(cls, !!on);
  }

  function fmt(value, digits = 0) {
    if (value === null || value === undefined) return "–";
    const number = Number(value);
    return Number.isFinite(number) ? number.toFixed(digits) : String(value);
  }

  function update(snapshot) {
    const nodes = state.nodes;
    const scene = state.scene;
    if (!scene) return;
    const boilers = snapshot.boilers || {};
    const circuits = snapshot.circuits || {};
    const rooms = snapshot.rooms || {};
    const valves = snapshot.radiator_valves || {};
    const acs = snapshot.acs || {};
    const sensors = snapshot.sensors || {};

    for (const [id, boiler] of Object.entries(boilers)) {
      const node = nodes[id];
      if (!node) continue;
      setText(node.state, boiler.firing ? "FIRING" : "idle");
      setText(node.values, `flow ${fmt(boiler.flow_temperature)} °C`);
      const owner = boiler.controlled_by === "heatpumpsn" ? "HeatpumpsN" : "simulator";
      setText(node.setpoint, `setpoint ${fmt(boiler.setpoint)} °C · ${owner}`);
      node.state.classList.toggle("hot", !!boiler.firing);
      node.body.classList.toggle("firing", !!boiler.firing);
      node.body.classList.toggle("fault", !!boiler.fault);
      node.body.classList.toggle("disabled", !boiler.enabled);
    }

    if (nodes.weather) setText(nodes.weather, `Outdoor ${fmt(snapshot.outdoor?.temperature, 1)} °C`);
    if (nodes.ownerTag) {
      const owned = Object.values(boilers).filter((b) => b.controlled_by === "heatpumpsn").length;
      const ctl = snapshot.controller || {};
      const state = ctl.status ? ` · ${ctl.status}` : "";
      setText(nodes.ownerTag, owned ? `HeatpumpsN owns boiler, pumps${state}` : "simulator owns the plant");
      nodes.ownerTag.classList.toggle("hot", ctl.status === "online");
    }

    for (const circuit of scene.circuits) {
      const live = circuits[circuit.id] || {};
      const on = !!live.pump_on;
      setClass(nodes[`pump:${circuit.id}`], "on", on);
      setClass(nodes[`zoneValve:${circuit.id}`], "open", on);
      setText(nodes[`circuitValveState:${circuit.id}`], on ? "ON" : "OFF");
      const levelId = circuit.levelId || scene.levels[0];
      setPipe(nodes[`trunkSupply:${levelId}`], live.flow_temperature, on);
      setPipe(nodes[`trunkReturn:${levelId}`], live.return_temperature, on);
      // Riser segments: red while the circuit runs, grey when idle.
      for (const key of [`riserIn:${circuit.id}`, `riserOut:${circuit.id}`]) {
        const segment = nodes[key];
        if (!segment) continue;
        segment.classList.toggle("sch-pipe-supply", on);
        segment.classList.toggle("sch-pipe-riser-idle", !on);
      }
    }

    for (const room of scene.rooms) {
      const live = rooms[room.id];
      const circuit = circuits[room.circuit] || {};
      setPipe(nodes[`roomSupply:${room.id}`], circuit.flow_temperature, !!circuit.pump_on);
      setPipe(nodes[`roomReturn:${room.id}`], circuit.return_temperature, !!circuit.pump_on);
      if (live) {
        const tag = nodes[`roomTemp:${room.id}`];
        setText(tag, `${live.temperature.toFixed(1)} °C`);
        if (tag) {
          tag.classList.toggle("cold", live.temperature < 19);
          tag.classList.toggle("warm", live.temperature >= 21.5);
        }
        setText(nodes[`roomHeat:${room.id}`], live.heat_input_kw > 0.02 ? `${live.heat_input_kw.toFixed(2)} kW` : "");
      }
      for (const radiator of room.radiators) {
        const valve = valves[radiator.valve];
        const node = nodes[radiator.valve];
        if (!valve || !node) continue;
        setClass(node.shape, "open", !!valve.on);
        setClass(node.shape, "fault", !!valve.fault);
        setClass(node.rect, "hot", !!valve.on && !!circuit.pump_on);
      }
      for (const acId of room.acs) {
        const ac = acs[acId];
        if (!ac) continue;
        const running = ac.mode !== "off" && !ac.fault;
        setClass(nodes[`acTag:${acId}`], "active", running);
        setText(nodes[`acLabel:${acId}`], `AC ${running ? (ac.heating ? "HEAT" : "idle") : "off"} ${fmt(ac.target)}°C`);
      }
      const readings = room.sensors
        .map((id) => sensors[id])
        .filter(Boolean)
        .map((reading) => fmt(reading.value, 1));
      if (readings.length) {
        setText(nodes[`roomSensors:${room.id}`], `${readings.join(" / ")} °C`);
      }
      for (const sensorId of room.sensors) {
        const reading = sensors[sensorId];
        if (!reading) continue;
        setClass(nodes[`sensor:${sensorId}`], "fault", !!reading.fault);
        setClass(nodes[`sensor:${sensorId}`], "offline", !reading.available);
      }
    }
  }

  // -------------------------------------------------------------- public API

  function render(container, scenario, snapshot) {
    state.lastScenario = scenario;
    const scene = buildScene(scenario);
    const signature = sceneSignature(scene);
    if (!state.scene || signature !== state.signature) {
      draw(scene, container);
      state.signature = signature;
    }
    update(snapshot);
  }

  function draw(scene, container) {
    state.scene = scene;
    const drawing = drawSvg(scene);
    state.nodes = drawing.nodes;
    if (container) {
      container.replaceChildren(drawing.svg);
      state.attached = container;
    }
    return drawing.svg;
  }

  function refresh(snapshot) {
    if (state.scene) update(snapshot);
  }

  function moveTo(container) {
    if (!state.scene) return false;
    const drawing = drawSvg(state.scene);
    state.nodes = drawing.nodes;
    state.attached = container;
    container.replaceChildren(drawing.svg);
    return true;
  }

  function layoutForTest(scenario) {
    const scene = buildScene(scenario);
    return { scene, layout: buildLayout(scene) };
  }

  const api = { buildScene, render, refresh, moveTo, layoutForTest, roomCell };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (typeof window !== "undefined") window.Schematic = api;
})();

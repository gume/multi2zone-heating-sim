/*
 * Scene schematic: an inline SVG drawing of the active scenario.
 *
 * Layout: outdoor box and boiler on the left, one column per circuit with its
 * pump (and optional mixer), rooms drawn as boxes per floor, radiators with
 * their valves on the room floor line, ACs inside the room, wireless sensors
 * as dots, couplings as dashed room-to-room links.
 *
 * All colours live in schematic.css. Colours that depend on live values (pipes,
 * room text) are applied through classes, never inline styles, so the rules in
 * the stylesheet always win.
 *
 * The drawing is rebuilt only when the topology changes; on every state update
 * only classes and value texts are touched.
 */

(function () {
  "use strict";

  const NS = "http://www.w3.org/2000/svg";

  // Layout constants (user units == px inside the SVG viewBox).
  const PAD = 16;
  const BOILER_W = 168;
  const BOILER_H = 64;
  const TRUNK_OFFSET = 48;
  const TRUNK_LEAD = 26;
  const COL_W = 236;
  const COL_GAP = 28;
  const ROOM_H = 138;
  const PAIR_W = 160;
  const PAIR_H = 126;
  const PANE_GAP = 20;
  const ROOM_TOP = 150;
  const LEVEL_GAP = 52;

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

  // ------------------------------------------------------------------ layout

  function assignPanes(scene) {
    // Every circuit column holds several rooms per floor. Pairs share one
    // pane side by side (the return drop runs in the room gap); lone rooms get
    // a full-width pane with the drop inside the room.
    const byLevel = new Map();
    for (const room of scene.rooms) {
      if (!byLevel.has(room.level)) byLevel.set(room.level, []);
      byLevel.get(room.level).push(room);
    }
    for (const rooms of byLevel.values()) {
      const byCircuit = new Map();
      for (const room of rooms) {
        if (!byCircuit.has(room.circuit)) byCircuit.set(room.circuit, []);
        byCircuit.get(room.circuit).push(room);
      }
      for (const group of byCircuit.values()) {
        for (let i = 0; i < group.length; i += 2) {
          if (i + 1 < group.length) {
            group[i].pane = { kind: "pair", end: "left" };
            group[i + 1].pane = { kind: "pair", end: "right" };
          } else {
            group[i].pane = { kind: "single" };
          }
        }
      }
    }
  }

  function buildLayout(scene) {
    if (!scene.rooms.every((room) => room.pane)) assignPanes(scene);

    // Boiler(s), stacked, each with its own trunk columns.
    const trunkIndex = new Map();
    const trunkCount = new Map(scene.boilers.map((b) => [b.id, 0]));
    for (const circuit of scene.circuits) {
      trunkIndex.set(circuit.id, trunkCount.get(circuit.boiler) || 0);
      trunkCount.set(circuit.boiler, (trunkCount.get(circuit.boiler) || 0) + 1);
    }

    // Boilers sit on one header row at the top of the drawing.
    let widestTop = PAD;
    scene.boilers.forEach((boiler, index) => {
      const columns = trunkCount.get(boiler.id) || 0;
      boiler.left = PAD + index * (BOILER_W + 26);
      boiler.top = PAD;
      boiler.w = BOILER_W;
      boiler.h = BOILER_H;
      const right = boiler.left + BOILER_W + TRUNK_LEAD + Math.max(1, columns) * TRUNK_OFFSET;
      widestTop = Math.max(widestTop, right);
    });

    // One trunk pair per circuit, to the right of its boiler (or under it once
    // the boiler row is full).
    for (const circuit of scene.circuits) {
      const boiler = scene.boilers.find((b) => b.id === circuit.boiler);
      const index = trunkIndex.get(circuit.id) || 0;
      const base = (boiler ? boiler.left : PAD) + BOILER_W + TRUNK_LEAD;
      circuit.trunkX = base + (index % 2) * TRUNK_OFFSET;
      circuit.trunkReturnX = circuit.trunkX + 16;
      circuit.trunkOffset = base;
    }

    const trunkBottom = ROOM_TOP + 58;
    const columnsStart = Math.max(widestTop, PAD + BOILER_W + TRUNK_LEAD + TRUNK_OFFSET) + 10;
    const circuitX = new Map(
      scene.circuits.map((c, index) => [c.id, columnsStart + index * (COL_W + COL_GAP)]),
    );

    // Rooms per floor, laid out as panes inside each circuit column.
    const levels = new Map();
    for (const room of scene.rooms) {
      if (!levels.has(room.level)) {
        levels.set(room.level, { id: room.level, name: scene.levelNames[room.level] || room.level, rooms: [] });
      }
      levels.get(room.level).rooms.push(room);
    }
    const orderedLevels = [...levels.values()];

    let y = ROOM_TOP;
    for (const level of orderedLevels) {
      const rooms = level.rooms;
      const nextY = new Map();
      for (const room of rooms) {
        const columnLeft = circuitX.get(room.circuit) ?? PAD;
        const base = nextY.get(room.circuit) ?? y;
        const height = room.pane.kind === "pair" ? PAIR_H : ROOM_H;
        room.x = room.pane.end === "right" ? columnLeft + COL_W - PAIR_W : columnLeft;
        room.y = base;
        room.w = room.pane.kind === "pair" ? PAIR_W : COL_W;
        room.h = height;
        const circuit = scene.circuits.find((c) => c.id === room.circuit);
        room.supply = circuit ? circuit.trunkX : columnLeft;
        room.return = circuit ? circuit.trunkReturnX : columnLeft + 16;
        nextY.set(room.circuit, base + height + PANE_GAP);
      }
      const bottom = rooms.length ? Math.max(...rooms.map((r) => r.y + r.h)) : y;
      level.top = y;
      level.bottom = bottom;
      y = bottom + LEVEL_GAP;
    }

    let maxRight = widestTop;
    for (const room of scene.rooms) maxRight = Math.max(maxRight, room.x + room.w);
    for (const circuit of scene.circuits) {
      maxRight = Math.max(maxRight, (circuitX.get(circuit.id) || 0) + COL_W);
    }
    return {
      circuitX,
      levels: orderedLevels,

      trunkBottom,
      width: maxRight + PAD,
      height: Math.max(y, trunkBottom + 30) + PAD,
    };
  }

  function sceneSignature(scene) {
    // Layout-only fields: editing a scalar must not rebuild the drawing, but
    // devices, topology and levels must. Panes are recomputed per layout, so
    // they are deliberately not part of the signature.
    return JSON.stringify([
      scene.scenario.id,
      scene.circuits.map((c) => [c.id, c.pump, c.mixer, c.boiler]),
      scene.boilers.map((b) => b.id),
      scene.levels,
      scene.circuitMixers,
      scene.rooms.map((r) => [
        r.id,
        r.circuit,
        r.level,
        r.radiators.map((x) => x.valve),
        r.acs,
        r.sensors,
        r.couplings.map((c) => c.room),
      ]),
    ]);
  }

  // ---------------------------------------------------------------- drawing

  function drawSvg(scene) {
    const layout = buildLayout(scene);
    const svg = el("svg", {
      viewBox: `0 0 ${layout.width} ${layout.height}`,
      class: "sch-svg",
      role: "img",
      "aria-label": "Heating scene schematic",
    });
    const nodes = {};

    // Each boiler feeds a horizontal collector at header height, and every
    // circuit column drops from it.
    const headerY = ROOM_TOP - 62 - 20;
    for (const boiler of scene.boilers) {
      const g = el("g", { class: "sch-trunk" }, svg);
      const mains = scene.circuits.filter((c) => c.boiler === boiler.id);
      if (!mains.length) continue;
      const first = mains[0].trunkX;
      const last = mains[mains.length - 1].trunkX;
      el("path", { d: `M ${boiler.left + 34} ${boiler.top + boiler.h} V ${headerY} H ${first}`, class: "sch-pipe" }, g);
      el("path", { d: `M ${last} ${headerY} H ${boiler.left + 52} V ${boiler.top + boiler.h}`, class: "sch-pipe" }, g);
      for (const circuit of mains) {
        nodes[`trunkSupply:${circuit.id}`] = el(
          "path",
          { d: `M ${circuit.trunkX} ${headerY} V ${layout.trunkBottom}`, class: "sch-pipe" },
          g,
        );
        nodes[`trunkReturn:${circuit.id}`] = el(
          "path",
          { d: `M ${circuit.trunkReturnX} ${layout.trunkBottom} V ${headerY}`, class: "sch-pipe" },
          g,
        );
      }
    }

    // Boilers.
    for (const boiler of scene.boilers) {
      const g = el("g", { class: "sch-boiler", "data-id": boiler.id }, svg);
      const body = el(
        "rect",
        { x: boiler.left, y: boiler.top, width: boiler.w, height: boiler.h, rx: 10, class: "sch-boiler-body" },
        g,
      );
      nodes[boiler.id] = { kind: "boiler", body };
      text(g, boiler.left + 10, boiler.top + 18, boiler.name, "sch-label");
      nodes[boiler.id].title = text(g, boiler.left + 10, boiler.top + 36, "", "sch-value");
      nodes[boiler.id].sub = text(g, boiler.left + 10, boiler.top + 52, "", "sch-sub");
    }

    // Weather box above the first circuit column.
    if (scene.circuits.length) {
      const lastBoilerLeft = scene.boilers.length ? Math.max(...scene.boilers.map((b) => b.left)) : PAD;
      const firstX = lastBoilerLeft + BOILER_W + 30;
      const weather = el("g", {}, svg);
      el("rect", { x: firstX, y: PAD, width: COL_W, height: 34, rx: 8, class: "sch-weather-box" }, weather);
      nodes.weather = text(weather, firstX + 10, PAD + 22, "", "sch-value");
    }

    // Circuit headers.
    for (const circuit of scene.circuits) {
      const x = layout.circuitX.get(circuit.id) || PAD;
      const g = el("g", { class: "sch-circuit", "data-id": circuit.id }, svg);
      const pumpX = x + 22;
      const pumpY = ROOM_TOP - 62;
      nodes[`circuitHeaderSupply:${circuit.id}`] = null;

      nodes[`headerSupply:${circuit.id}`] = el(
        "path",
        { d: `M ${circuit.trunkX} ${pumpY} H ${pumpX - 11}`, class: "sch-pipe" },
        g,
      );
      // Supply stub to the pump, then a warm return run back to the return trunk.
      el("path", { d: `M ${pumpX + 11} ${pumpY} H ${x + 126}`, class: "sch-pipe" }, g);

      const pump = el("g", { class: "sch-pumpgroup", transform: `translate(${pumpX} ${pumpY})` }, g);
      nodes[`pump:${circuit.id}`] = el("circle", { cx: 0, cy: 0, r: 11, class: "sch-pump" }, pump);
      const motor = el("g", { class: "sch-pump-motor" }, pump);
      el("circle", { cx: 14, cy: -11, r: 6, class: "sch-pump-motor-dot" }, motor);
      nodes[`pumpMotor:${circuit.id}`] = motor;
      if (circuit.pump) {
        text(g, pumpX, pumpY + 26, circuit.pump.replace(/^pump\./, ""), "sch-sub", "middle");
      }

      if (circuit.mixer) {
        const mx = x + COL_W - 34;
        const mixer = el("g", { class: "sch-mixergroup", transform: `translate(${mx} ${pumpY})` }, g);
        nodes[`mixer:${circuit.id}`] = el(
          "rect",
          { x: -15, y: -9, width: 30, height: 18, rx: 4, class: "sch-mixer" },
          mixer,
        );
        el("circle", { cx: 0, cy: -16, r: 5, class: "sch-mixer-knob" }, mixer);
        nodes[`mixerText:${circuit.id}`] = text(mixer, 0, 38, "", "sch-sub", "middle");
        el("path", { d: `M ${x + 150} ${pumpY} H ${mx - 15}`, class: "sch-pipe" }, g);
      }
    }

    // Floor labels.
    for (const level of layout.levels) {
      if (!level.rooms.length) continue;
      text(el("g", {}, svg), PAD, level.top - 10, level.name, "sch-level-title");
    }

    // Rooms.
    for (const room of scene.rooms) drawRoom(svg, room, nodes);

    // Room supply/return drops into the trunks.
    for (const room of scene.rooms) {
      const drop = el(
        "path",
        {
          d: `M ${room.supply} ${room.y + room.h - 8} V ${layout.trunkBottom} M ${room.return} ${layout.trunkBottom} V ${room.y + room.h - 8}`,
          class: "sch-pipe sch-drop",
        },
        svg,
      );
      nodes[`drop:${room.id}`] = drop;
    }

    // Couplings.
    const couplings = el("g", {}, svg);
    for (const room of scene.rooms) {
      for (const coupling of room.couplings) {
        const other = scene.rooms.find((r) => r.id === coupling.room);
        if (!other) continue;
        nodes[`coupling:${room.id}|${other.id}`] = el(
          "line",
          {
            x1: room.x + room.w / 2,
            y1: room.y + room.h / 2,
            x2: other.x + other.w / 2,
            y2: other.y + other.h / 2,
            class: "sch-coupling",
          },
          couplings,
        );
      }
    }

    return { svg, nodes, signature: sceneSignature(scene) };
  }

  function drawRoom(svg, room, nodes) {
    const g = el("g", { class: "sch-room", "data-id": room.id }, svg);
    const box = el("rect", { x: room.x, y: room.y, width: room.w, height: room.h, rx: 10, class: "sch-room-box" }, g);
    const name = text(g, room.x + 10, room.y + 18, room.name, "sch-room-name");
    if (room.name.length > 18) name.setAttribute("textLength", String(room.w - 20));
    const meta = text(g, room.x + room.w - 10, room.y + 18, "", "sch-sub", "end");
    const temp = text(g, room.x + 10, room.y + 44, "", "sch-room-temp");
    const gain = text(g, room.x + room.w - 10, room.y + 44, "", "sch-sub", "end");

    // Radiators on the bottom edge, each followed by its valve.
    let rx = room.x + 14;
    for (const radiator of room.radiators) {
      el("rect", { x: rx, y: room.y + room.h - 34, width: 46, height: 14, rx: 2, class: "sch-radiator" }, g);
      const fins = el("g", { class: "sch-radiator-fins" }, g);
      for (let i = 1; i < 5; i += 1) {
        el("line", { x1: rx + i * 9, y1: room.y + room.h - 32, x2: rx + i * 9, y2: room.y + room.h - 22 }, fins);
      }
      nodes[radiator.valve] = {
        kind: "valve",
        shape: el("circle", { cx: rx + 54, cy: room.y + room.h - 27, r: 6, class: "sch-valve" }, g),
      };
      rx += 76;
    }

    // ACs on the right side.
    let ay = room.y + 62;
    for (const acId of room.acs) {
      const ag = el("g", {}, g);
      const body = el(
        "rect",
        { x: room.x + room.w - 104, y: ay, width: 88, height: 28, rx: 6, class: "sch-ac" },
        ag,
      );
      el(
        "line",
        { x1: room.x + room.w - 98, y1: ay + 22, x2: room.x + room.w - 24, y2: ay + 22, class: "sch-ac-louver" },
        ag,
      );
      nodes[acId] = {
        kind: "ac",
        shape: body,
        text: text(ag, room.x + room.w - 96, ay + 15, "", "sch-sub"),
      };
      ay += 36;
    }

    // Wireless sensors: dots along the bottom right.
    const sensorNodes = room.sensors.map((sensorId, index) => ({
      id: sensorId,
      shape: el(
        "circle",
        { cx: room.x + room.w - 18 - index * 14, cy: room.y + room.h - 27, r: 4, class: "sch-sensor" },
        g,
      ),
    }));

    nodes[room.id] = { kind: "room", box, temp, gain, meta, sensors: sensorNodes };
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
    const wanted = active ? heatBand(temp) : "idle";
    const cls = active ? `pipe-${wanted}` : "pipe-idle";
    for (const name of PIPE_CLASSES) node.classList.remove(name);
    node.classList.add(cls);
  }

  function setText(node, value) {
    if (node && node.textContent !== value) node.textContent = value;
  }

  function update(snapshot) {
    const nodes = state.nodes;
    const scene = state.scene;
    const boilers = snapshot.boilers || {};
    const circuits = snapshot.circuits || {};
    const rooms = snapshot.rooms || {};
    const pumps = snapshot.pumps || {};
    const mixers = snapshot.mixers || {};

    for (const [id, boiler] of Object.entries(boilers)) {
      const node = nodes[id];
      if (!node) continue;
      setText(node.title, `${boiler.firing ? "FIRING" : "idle"}  ${boiler.flow_temperature} °C`);
      setText(node.sub, `sp ${boiler.setpoint} °C · ret ${boiler.return_temperature} °C`);
      node.title.classList.toggle("hot", !!boiler.firing);
      node.body.classList.toggle("firing", !!boiler.firing);
      node.body.classList.toggle("fault", !!boiler.fault);
      node.body.classList.toggle("disabled", !boiler.enabled);
    }

    if (nodes.weather) setText(nodes.weather, `Outdoor ${snapshot.outdoor?.temperature ?? "?"} °C`);

    for (const circuit of scene.circuits) {
      const live = circuits[circuit.id] || {};
      const on = !!live.pump_on;
      nodes[`pump:${circuit.id}`].classList.toggle("on", on);
      nodes[`pumpMotor:${circuit.id}`].classList.toggle("on", on);
      if (nodes[`headerSupply:${circuit.id}`]) {
        if (!on) nodes[`headerSupply:${circuit.id}`].removeAttribute("class"), nodes[`headerSupply:${circuit.id}`].setAttribute("class", "sch-pipe");
        setPipe(nodes[`headerSupply:${circuit.id}`], live.flow_temperature, on);
      }
      setPipe(nodes[`trunkSupply:${circuit.id}`], live.flow_temperature, on);
      setPipe(nodes[`trunkReturn:${circuit.id}`], live.return_temperature, on);

      const mixer = nodes[`mixer:${circuit.id}`];
      const mixerPos = scene.circuitMixers ? scene.circuitMixers[circuit.id] : null;
      const livePos = live.mixer_position !== null && live.mixer_position !== undefined
        ? live.mixer_position
        : mixerPos;
      if (mixer && livePos !== null && livePos !== undefined) {
        const pos = Math.round(livePos);
        mixer.classList.toggle("open", pos > 50);
        mixer.setAttribute("data-pos", `${pos}%`);
        setText(nodes[`mixerText:${circuit.id}`], `${pos}%`);
      }
    }

    for (const [id, pump] of Object.entries(pumps)) {
      const node = nodes[`pump:${id}`];
      if (node) node.classList.toggle("fault", !!pump.fault);
    }
    for (const [id, mixer] of Object.entries(mixers)) {
      const node = nodes[`mixer:${id}`];
      if (node) node.classList.toggle("fault", !!mixer.fault);
    }

    for (const room of scene.rooms) {
      const node = nodes[room.id];
      const live = rooms[room.id];
      const circuitLive = circuits[room.circuit] || {};
      // Room drops follow their circuit.
      const on = !!circuitLive.pump_on;
      for (const pipe of [nodes[`drop:${room.id}`]]) {
        setPipe(pipe, circuitLive.flow_temperature, on);
      }
      if (!live) continue;
      setText(node.temp, `${live.temperature.toFixed(2)} °C`);
      setText(node.gain, `${live.heat_input_kw.toFixed(2)} kW`);
      node.temp.classList.toggle("cold", live.temperature < 19);
      node.temp.classList.toggle("normal", live.temperature >= 19 && live.temperature < 21.5);
      node.temp.classList.toggle("warm", live.temperature >= 21.5);
      node.gain.classList.toggle("active", live.heat_input_kw > 0.05);
      for (const sensor of node.sensors) {
        const reading = (snapshot.sensors || {})[sensor.id];
        if (!reading) continue;
        sensor.shape.classList.toggle("fault", !!reading.fault);
        sensor.shape.classList.toggle("offline", !reading.available);
      }
    }

    for (const [id, valve] of Object.entries(snapshot.radiator_valves || {})) {
      const node = nodes[id];
      if (!node) continue;
      node.shape.classList.toggle("open", !!valve.on);
      node.shape.classList.toggle("fault", !!valve.fault);
    }

    for (const [id, ac] of Object.entries(snapshot.acs || {})) {
      const node = nodes[id];
      if (!node) continue;
      const running = ac.mode !== "off" && !ac.fault;
      node.shape.classList.toggle("on", running);
      node.shape.classList.toggle("heating", !!ac.heating);
      node.shape.classList.toggle("fault", !!ac.fault);
      setText(node.text, `${running ? (ac.heating ? "HEAT" : "idle") : "off"} ${ac.target} °C`);
    }
  }

  // -------------------------------------------------------------- public API

  function buildScene(scenario) {
    // Layout only depends on topology; keep the parsed scenario on the object
    // (not part of the signature) for callers that need other fields.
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
    scene.scenario = state.lastScenario || scene.scenario;
    state.scene = scene;
    const drawing = drawSvg(scene);
    state.nodes = drawing.nodes;
    if (container) {
      container.replaceChildren(drawing.svg);
      state.attached = container;
    }
    return drawing.svg;
  }

  function layoutForTest(scenario) {
    const scene = buildScene(scenario);
    const layout = buildLayout(scene);
    return { scene, layout };
  }

  // Cheap path for the 2 s refresh: reuse the drawing, update values/classes.
  function refresh(snapshot) {
    if (state.scene) update(snapshot);
  }

  // Attach the drawing to another container (e.g. the overlay) without
  // rebuilding it; the module then updates that attached copy.
  function moveTo(container) {
    if (!state.scene) return false;
    const drawing = drawSvg(state.scene);
    state.nodes = drawing.nodes;
    state.attached = container;
    container.replaceChildren(drawing.svg);
    return true;
  }

  const api = { buildScene, render, refresh, moveTo, layoutForTest };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (typeof window !== "undefined") window.Schematic = api;
})();

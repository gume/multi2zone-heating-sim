"""Standalone HeatpumpsN controller double (port of floor_simulator mock).

HeatpumpsN's own mock lives in
`HeatpumpsN/floor_simulator/app/mock_controller.py` but has no HTTP entry
point. This module exposes the same contract as a small uvicorn service so the
adapter can be exercised end to end without an ESP32 bench:

    python mock_hpn.py --port 8089

It is a contract double, not a model of the real L2 control: a demanded
circuit runs its pump, any demand calls the heater, and the mixer is a
deadband P controller on the injected `mix` temperature.

Contract used by the adapter and covered here:

    GET  /api/status           -> portal.emulation True (adapter preflight)
    GET  /api/state            -> circuits, heater, temps, safety, system
    GET  /api/sim              -> injected temperatures, effective relays, mixer
    POST /api/sim/temperature  -> {"role": boiler|return|mix, "value": C}
    POST /api/sim/intent       -> circuit demands, keepalive, floor_setpoint
    POST /api/sim/mode         -> follow-controller / manual mode
"""

from __future__ import annotations

import argparse
import logging
import threading
import time
from typing import Any

from fastapi import FastAPI, HTTPException, Request

log = logging.getLogger("hpn-mock")

TRAVEL_S = 120.0
DEMAND_TIMEOUT_S = 600.0
RELAY_KEYS = ("floor", "rad1", "rad2")


class MockController:
    """Stateful controller double, thread-safe for uvicorn workers."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.temps = {"boiler": 45.0, "return": 30.0, "mix": 35.0}
        self.intent = {"heating_loop_1": False, "heating_loop_2": False, "floor_heating": False}
        self.intent_ts = {k: time.time() for k in self.intent}
        self.dhw = False
        self.setpoint = 35.0
        self.pos = 0.0  # 0..1
        self.motion = False
        self.dir = 0
        self.follow = True
        self.manual = {k: False for k in RELAY_KEYS}
        self.last = time.time()
        self.boot = time.time()
        self.cycles = {k: 0 for k in ("heater", "rad1", "rad2", "floor", "mix_open", "mix_close")}
        self.relays = {k: False for k in RELAY_KEYS}
        self.heater = False
        self.revision = 0
        self.grad_trips = 0
        self._last_mix = (time.time(), 35.0)
        self.error_code = 0

    def demand(self, key: str) -> bool:
        return self.intent[key] and time.time() - self.intent_ts[key] < DEMAND_TIMEOUT_S

    def advance(self) -> None:
        now = time.time()
        dt = now - self.last
        self.last = now
        if self.follow:
            relays = {
                "floor": self.demand("floor_heating"),
                "rad1": self.demand("heating_loop_1"),
                "rad2": self.demand("heating_loop_2"),
            }
        else:
            relays = dict(self.manual)
        relays["heater"] = any(relays.values())
        for key in RELAY_KEYS:
            if relays[key] and not self.relays[key]:
                self.cycles[key] += 1
        self.relays = relays
        self.heater = relays["heater"]

        if self.follow and relays["floor"]:
            error = self.setpoint - self.temps["mix"]
            low, high = 0.20, 0.85
            if error > 1.0 and self.pos < high:
                self.motion, self.dir = True, 1
            elif error < -1.0 and self.pos > low:
                self.motion, self.dir = True, -1
            elif abs(error) < 0.3:
                self.motion, self.dir = False, 0
        elif self.follow:
            self.motion, self.dir = (self.pos > 0.0), (-1 if self.pos > 0.0 else 0)
        if self.motion:
            was_open = self.pos >= 1.0 or (self.dir > 0)
            self.pos = min(max(self.pos + self.dir * dt / TRAVEL_S, 0.0), 1.0)
            if self.dir > 0 and was_open is False:
                self.cycles["mix_open"] += 1

    def state(self) -> dict[str, Any]:
        with self._lock:
            self.advance()
            demand_age = {k: int(time.time() - self.intent_ts[k]) for k in self.intent}

            def circuit(key: str, relay: str) -> dict[str, Any]:
                active = int(self.demand(key))
                return {
                    "intended": active,
                    "demand": active,
                    "cmd": int(self.relays[relay]),
                    "phys": int(self.relays[relay]),
                    "demandAge": demand_age[key],
                    "afterRun": 300,
                }

            floor = circuit("floor_heating", "floor")
            floor.update(
                mixerPos=round(self.pos * 100, 1),
                mixerTarget=0,
                mixerMotion=self.motion,
                mixerDir=self.dir,
            )
            return {
                "uptime": int(time.time() - self.boot),
                "mqtt": {"connected": False},
                "circuits": {
                    "rad1": circuit("heating_loop_1", "rad1"),
                    "rad2": circuit("heating_loop_2", "rad2"),
                    "floor": floor,
                },
                "temps": {
                    "boilerSupply": self.temps["boiler"],
                    "mixerForward": self.temps["mix"],
                    "return": self.temps["return"],
                },
                "heater": {"phys": int(self.heater)},
                "safety": {
                    "flags": [],
                    "errorCode": self.error_code,
                    "errorText": "No error" if not self.error_code else "gradient cutoff",
                },
                "system": {"errorCode": self.error_code, "dhwActive": self.dhw, "mixerIntegrator": 0},
                "power": {
                    "floor": 10.0 * self.relays["floor"],
                    "rad1": 10.0 * self.relays["rad1"],
                    "rad2": 10.0 * self.relays["rad2"],
                    "mixer": 2.0 * self.motion,
                },
            }

    def sim_snapshot(self) -> dict[str, Any]:
        with self._lock:
            self.advance()
            return {
                "enabled": True,
                "revision": self.revision,
                "temperatures": [
                    {"role": role, "value": value, "valid": True}
                    for role, value in self.temps.items()
                ],
                "relays": dict(self.relays),
                "mixer": {"motion": self.motion, "open": self.dir > 0, "position": round(self.pos, 4)},
            }

    def set_temperature(self, role: str, value: float) -> None:
        with self._lock:
            if role not in self.temps:
                raise HTTPException(400, "unknown temperature role")
            if not isinstance(value, (int, float)) or not 15.0 <= value <= 85.0:
                raise HTTPException(400, "temperature out of range (15-85 C)")
            if role == "mix":
                t0, v0 = self._last_mix
                now = time.time()
                if now - t0 > 0.5 and abs(value - v0) / (now - t0) > 0.3:
                    self.grad_trips += 1
                    self.error_code = 102
                self._last_mix = (now, value)
            self.temps[role] = float(value)
            self.revision += 1

    def set_intent(self, body: dict[str, Any]) -> None:
        with self._lock:
            for key in self.intent:
                if isinstance(body.get(key), bool):
                    self.intent[key] = body[key]
                    self.intent_ts[key] = time.time()
            if isinstance(body.get("floor_setpoint"), (int, float)):
                self.setpoint = float(body["floor_setpoint"])
            if isinstance(body.get("dhw_active"), bool):
                self.dhw = body["dhw_active"]
            if body.get("keepalive"):
                for key in self.intent_ts:
                    self.intent_ts[key] = time.time()


def create_app(mock: MockController | None = None) -> FastAPI:
    controller = mock or MockController()
    app = FastAPI(title="HeatpumpsN mock controller")
    app.state.controller = controller

    @app.get("/api/status")
    def status() -> dict[str, Any]:
        return {
            "ok": True,
            "version": "mock",
            "build": "mock",
            "hostname": "mock",
            "portal": {"emulation": True},
            "ramp": False,
        }

    @app.get("/api/state")
    def state() -> dict[str, Any]:
        return controller.state()

    @app.get("/api/sim")
    def sim() -> dict[str, Any]:
        return controller.sim_snapshot()

    @app.post("/api/sim/temperature")
    async def temperature(request: Request) -> dict[str, Any]:
        body = await request.json()
        controller.set_temperature(str(body.get("role")), body.get("value"))
        return {"ok": True, "role": body.get("role"), "value": body.get("value")}

    @app.post("/api/sim/intent")
    async def intent(request: Request) -> dict[str, Any]:
        controller.set_intent(await request.json())
        return {"ok": True, **controller.intent, "dhw_active": controller.dhw}

    @app.post("/api/sim/mode")
    async def mode(request: Request) -> dict[str, Any]:
        body = await request.json()
        with controller._lock:
            if isinstance(body.get("follow_controller"), bool):
                controller.follow = body["follow_controller"]
        return {"ok": True, **body}

    @app.post("/api/sim/overrides/clear")
    def clear() -> dict[str, Any]:
        with controller._lock:
            controller.manual = {k: False for k in RELAY_KEYS}
            controller.follow = True
        return {"ok": True}

    @app.get("/api/counters")
    def counters() -> dict[str, Any]:
        with controller._lock:
            return {"counters": [{"id": k, "cycles": v} for k, v in controller.cycles.items()]}

    @app.get("/api/config/runtime")
    def runtime() -> dict[str, Any]:
        return {"ha": {"floor_setpoint_shadow": controller.setpoint}}

    @app.get("/api/config/network")
    def network() -> dict[str, Any]:
        return {"mqtt_base_topic": "heatpumpsn/controller", "mqtt_host": "", "mqtt_port": 1883}

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="HeatpumpsN mock controller")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8089)
    args = parser.parse_args()
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    uvicorn.run(create_app(), host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()

"""FastAPI application for the Multi2Zone heating simulator."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Body, Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .capabilities import describe
from .config import Settings
from .events import EventLog
from .ha import HAManager
from .manifest import build_manifest
from .models import (
    ACCommand,
    AssertRequest,
    BoilerCommand,
    FaultConfig,
    FaultCreate,
    MixerCommand,
    PumpCommand,
    Scenario,
    ScenarioCreate,
    ScenarioSaveActive,
    ScenarioValidate,
    SensorCommand,
    SettleRequest,
    TimeAdvance,
    TimeUpdate,
    ValveCommand,
    WaitRequest,
)
from .mqtt import MqttPublisher
from .plant import Plant
from .scenarios import ScenarioError, ScenarioStore

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("m2z.simulator")

WEB_DIR = Path(__file__).parent / "web"
bearer = HTTPBearer(auto_error=False)


class Context:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.store = ScenarioStore(settings.scenarios_dir)
        self.events = EventLog()
        self.plant: Plant | None = None
        self.ha = HAManager(settings)
        self.mqtt: MqttPublisher | None = None
        self.loop_task: asyncio.Task[None] | None = None
        self.last_tick = time.monotonic()
        self.accumulator = 0.0

    def load_initial(self) -> None:
        if not self.store.list():
            template = self.settings.scenarios_dir / "templates" / "basic.yaml"
            if not template.exists():
                raise RuntimeError(
                    "no scenarios found and no scenarios/templates/basic.yaml template"
                )
            self.store.create_from_template("basic", "demo-basic", "Basic demo", {})
        active = "demo-basic" if any(s["id"] == "demo-basic" for s in self.store.list()) else self.store.list()[0]["id"]
        self.load(active)

    def load(self, scenario_id: str) -> Scenario:
        scenario = self.store.get(scenario_id)
        self.store.active_id = scenario_id
        self.plant = Plant(scenario, self.events)
        self.last_tick = time.monotonic()
        self.accumulator = 0.0
        self.events.add(
            "simulator",
            "scenario_loaded",
            {"scenario": scenario_id},
            sim_time=self.plant.clock.iso(),
        )
        return scenario

    def snapshot(self) -> dict[str, Any]:
        assert self.plant is not None
        return self.plant.snapshot()

    def manifest(self) -> dict[str, Any]:
        assert self.plant is not None
        return build_manifest(self.plant.scenario, self.plant.revision)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings.ensure_dirs()
        ctx = Context(settings)
        ctx.load_initial()
        app.state.ctx = ctx

        ctx.mqtt = MqttPublisher(
            settings.mqtt_url,
            settings.mqtt_base,
            settings.bridge_mode,
            on_command=lambda sid, sig, payload: _mqtt_command(ctx, sid, sig, payload),
            controller_base=settings.controller_mqtt_base,
            on_controller=lambda suffix, payload: _controller_message(ctx, suffix, payload),
        )
        ctx.mqtt.start()

        async def loop() -> None:
            while True:
                try:
                    await asyncio.sleep(settings.loop_interval_s)
                    _run_loop(ctx)
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001
                    log.exception("simulation loop error")

        ctx.loop_task = asyncio.create_task(loop())
        log.info("simulator started with scenario %s", ctx.store.active_id)
        try:
            yield
        finally:
            if ctx.loop_task:
                ctx.loop_task.cancel()
            if ctx.mqtt:
                ctx.mqtt.stop()

    app = FastAPI(
        title="Multi2Zone Heating Simulator",
        version="0.1.0",
        description="Device-level heating and cooling plant simulator for Home Assistant.",
        lifespan=lifespan,
    )

    def ctx_of(request: Request) -> Context:
        return request.app.state.ctx

    async def auth(
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    ) -> None:
        if not settings.api_token:
            return
        if credentials is None or credentials.credentials != settings.api_token:
            raise HTTPException(status_code=401, detail="invalid or missing API token")

    # ------------------------------------------------------------------- health
    @app.get("/api/v1/health")
    async def health(request: Request) -> dict[str, Any]:
        ctx = ctx_of(request)
        plant = ctx.plant
        return {
            "status": "ok" if plant else "starting",
            "scenario": ctx.store.active_id,
            "sim_time": plant.clock.iso() if plant else None,
            "paused": plant.clock.paused if plant else None,
            "scale": plant.clock.scale if plant else None,
            "mqtt": {
                "mode": settings.bridge_mode,
                "connected": bool(ctx.mqtt and ctx.mqtt.connected),
                "error": ctx.mqtt.last_error if ctx.mqtt else None,
            },
        }

    # ------------------------------------------------------------ state/describe
    @app.get("/api/v1/state", dependencies=[Depends(auth)])
    async def state(request: Request) -> dict[str, Any]:
        return ctx_of(request).snapshot()

    @app.get("/api/v1/manifest", dependencies=[Depends(auth)])
    async def manifest(request: Request) -> dict[str, Any]:
        return ctx_of(request).manifest()

    @app.get("/api/v1/describe", dependencies=[Depends(auth)])
    async def description(request: Request) -> dict[str, Any]:
        data = describe()
        data["scenarios"] = ctx_of(request).store.list()
        data["active_scenario"] = ctx_of(request).store.active_id
        return data

    @app.get("/api/v1/events", dependencies=[Depends(auth)])
    async def events(request: Request, since: int = 0, limit: int = 200) -> dict[str, Any]:
        return {"events": ctx_of(request).events.since(since, limit)}

    @app.get("/api/v1/schemas/scenario.json", dependencies=[Depends(auth)])
    async def scenario_schema() -> JSONResponse:
        return JSONResponse(Scenario.model_json_schema())

    # --------------------------------------------------------------------- time
    @app.post("/api/v1/time", dependencies=[Depends(auth)])
    async def set_time(request: Request, body: TimeUpdate) -> dict[str, Any]:
        ctx = ctx_of(request)
        assert ctx.plant is not None
        ctx.plant.set_time(body.scale, body.paused, body.mode)
        return ctx.plant.clock.snapshot()

    @app.post("/api/v1/time/step", dependencies=[Depends(auth)])
    async def step(request: Request, body: TimeAdvance) -> dict[str, Any]:
        ctx = ctx_of(request)
        assert ctx.plant is not None
        ctx.plant.advance(body.seconds)
        return ctx.snapshot()

    @app.post("/api/v1/time/advance", dependencies=[Depends(auth)])
    async def advance(request: Request, body: TimeAdvance) -> dict[str, Any]:
        ctx = ctx_of(request)
        assert ctx.plant is not None
        ctx.plant.advance(body.seconds)
        return ctx.snapshot()

    @app.post("/api/v1/time/reset", dependencies=[Depends(auth)])
    async def reset_time(request: Request) -> dict[str, Any]:
        ctx = ctx_of(request)
        assert ctx.plant is not None
        ctx.plant.clock.reset()
        return ctx.plant.clock.snapshot()

    # ---------------------------------------------------------------- actuators
    @app.patch("/api/v1/boilers/{boiler_id}", dependencies=[Depends(auth)])
    @app.patch("/api/v1/boiler/{boiler_id}", dependencies=[Depends(auth)])
    async def set_boiler(request: Request, boiler_id: str, body: BoilerCommand) -> dict[str, Any]:
        ctx = ctx_of(request)
        assert ctx.plant is not None
        try:
            ctx.plant.set_boiler(boiler_id, body.enabled, body.setpoint)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return ctx.snapshot()["boilers"][boiler_id]

    @app.patch("/api/v1/pumps/{pump_id}", dependencies=[Depends(auth)])
    async def set_pump(request: Request, pump_id: str, body: PumpCommand) -> dict[str, Any]:
        ctx = ctx_of(request)
        assert ctx.plant is not None
        try:
            ctx.plant.set_pump(pump_id, body.on)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return ctx.snapshot()["pumps"][pump_id]

    @app.patch("/api/v1/circuits/{circuit_id}/pump", dependencies=[Depends(auth)])
    async def set_circuit_pump(request: Request, circuit_id: str, body: PumpCommand) -> dict[str, Any]:
        ctx = ctx_of(request)
        assert ctx.plant is not None
        pumps = [p for p in ctx.plant.pumps.values() if p.cfg.circuit == circuit_id]
        if not pumps:
            raise HTTPException(status_code=404, detail=f"no pump for circuit {circuit_id}")
        for pump in pumps:
            ctx.plant.set_pump(pump.cfg.id, body.on)
        return ctx.snapshot()["circuits"][circuit_id]

    @app.patch("/api/v1/mixers/{mixer_id}", dependencies=[Depends(auth)])
    async def set_mixer(request: Request, mixer_id: str, body: MixerCommand) -> dict[str, Any]:
        ctx = ctx_of(request)
        assert ctx.plant is not None
        try:
            ctx.plant.set_mixer(mixer_id, body.command, body.position)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return ctx.snapshot()["mixers"][mixer_id]

    @app.patch("/api/v1/circuits/{circuit_id}/mixer", dependencies=[Depends(auth)])
    async def set_circuit_mixer(request: Request, circuit_id: str, body: MixerCommand) -> dict[str, Any]:
        ctx = ctx_of(request)
        assert ctx.plant is not None
        mixers = [m for m in ctx.plant.mixers.values() if m.cfg.circuit == circuit_id]
        if not mixers:
            raise HTTPException(status_code=404, detail=f"no mixer for circuit {circuit_id}")
        for mixer in mixers:
            ctx.plant.set_mixer(mixer.cfg.id, body.command, body.position)
        return ctx.snapshot()["circuits"][circuit_id]

    @app.patch("/api/v1/radiator-valves/{valve_id}", dependencies=[Depends(auth)])
    @app.patch("/api/v1/radiators/{valve_id}/valve", dependencies=[Depends(auth)])
    async def set_valve(request: Request, valve_id: str, body: ValveCommand) -> dict[str, Any]:
        ctx = ctx_of(request)
        assert ctx.plant is not None
        try:
            ctx.plant.set_valve(valve_id, body.on)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return ctx.snapshot()["radiator_valves"][valve_id]

    @app.patch("/api/v1/acs/{ac_id}", dependencies=[Depends(auth)])
    async def set_ac(request: Request, ac_id: str, body: ACCommand) -> dict[str, Any]:
        ctx = ctx_of(request)
        assert ctx.plant is not None
        try:
            ctx.plant.set_ac(ac_id, body.mode, body.target)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return ctx.snapshot()["acs"][ac_id]

    @app.patch("/api/v1/sensors/{sensor_id}", dependencies=[Depends(auth)])
    async def set_sensor(request: Request, sensor_id: str, body: SensorCommand) -> dict[str, Any]:
        ctx = ctx_of(request)
        assert ctx.plant is not None
        try:
            ctx.plant.set_sensor(sensor_id, body.value, body.available, body.offset, body.frozen)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return ctx.snapshot()["sensors"][sensor_id]

    @app.patch("/api/v1/outdoor", dependencies=[Depends(auth)])
    async def set_outdoor(request: Request, value: float | None = Body(default=None, embed=True)) -> dict[str, Any]:
        ctx = ctx_of(request)
        assert ctx.plant is not None
        ctx.plant.set_outdoor_override(value)
        return ctx.snapshot()["outdoor"]

    # -------------------------------------------------------------------- faults
    @app.post("/api/v1/faults", dependencies=[Depends(auth)])
    async def add_fault(request: Request, body: FaultCreate) -> dict[str, Any]:
        ctx = ctx_of(request)
        assert ctx.plant is not None
        fault_id = body.id or f"fault.{body.type}.{body.target}".replace("/", "_")
        fault = FaultConfig(id=fault_id, target=body.target, type=body.type, params=body.params)
        ctx.plant.add_fault(fault)
        return {"id": fault.id, "target": fault.target, "type": fault.type}

    @app.delete("/api/v1/faults/{fault_id}", dependencies=[Depends(auth)])
    async def delete_fault(request: Request, fault_id: str) -> dict[str, Any]:
        ctx = ctx_of(request)
        assert ctx.plant is not None
        try:
            ctx.plant.remove_fault(fault_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"removed": fault_id}

    @app.delete("/api/v1/faults", dependencies=[Depends(auth)])
    async def clear_faults(request: Request) -> dict[str, Any]:
        ctx = ctx_of(request)
        assert ctx.plant is not None
        ctx.plant.clear_faults()
        return {"removed": "all"}

    # ----------------------------------------------------------------- scenarios
    @app.get("/api/v1/scenarios", dependencies=[Depends(auth)])
    async def list_scenarios(request: Request) -> dict[str, Any]:
        ctx = ctx_of(request)
        return {"active": ctx.store.active_id, "scenarios": ctx.store.list()}

    @app.post("/api/v1/scenarios", dependencies=[Depends(auth)])
    async def create_scenario(request: Request, body: ScenarioCreate) -> dict[str, Any]:
        ctx = ctx_of(request)
        try:
            if body.scenario is not None:
                scenario = body.scenario
                if body.id:
                    scenario.id = body.id
                if body.name:
                    scenario.name = body.name
                ctx.store.save(scenario)
            elif body.template:
                ctx.store.create_from_template(body.template, body.id, body.name, body.overrides)
            else:
                raise ScenarioError("provide a template or a full scenario")
        except ScenarioError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"id": body.id, "created": True}

    @app.post("/api/v1/scenarios/validate", dependencies=[Depends(auth)])
    async def validate_scenario(request: Request, body: ScenarioValidate) -> dict[str, Any]:
        errors = body.scenario.validate_refs()
        return {"valid": not errors, "errors": errors}

    @app.post("/api/v1/scenarios/save-active", dependencies=[Depends(auth)])
    async def save_active(request: Request, body: ScenarioSaveActive) -> dict[str, Any]:
        ctx = ctx_of(request)
        assert ctx.plant is not None
        scenario = _capture_live(ctx.plant)
        scenario.id = body.id
        if body.name:
            scenario.name = body.name
        try:
            ctx.store.save(scenario)
        except ScenarioError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"id": scenario.id, "saved": True}

    @app.post("/api/v1/scenarios/import", dependencies=[Depends(auth)])
    async def import_scenario(request: Request) -> dict[str, Any]:
        ctx = ctx_of(request)
        raw = (await request.body()).decode("utf-8")
        try:
            scenario = ctx.store.import_text(raw)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"id": scenario.id, "imported": True}

    @app.get("/api/v1/scenarios/{scenario_id}", dependencies=[Depends(auth)])
    async def get_scenario(request: Request, scenario_id: str) -> dict[str, Any]:
        ctx = ctx_of(request)
        try:
            return ctx.store.get(scenario_id).model_dump(mode="json")
        except ScenarioError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.put("/api/v1/scenarios/{scenario_id}", dependencies=[Depends(auth)])
    async def put_scenario(
        request: Request,
        scenario_id: str,
        scenario: Scenario,
        apply: bool = False,
    ) -> dict[str, Any]:
        """Save a scenario. With ``?apply=true`` it is also loaded (plant reset)."""
        ctx = ctx_of(request)
        if scenario.id != scenario_id:
            raise HTTPException(status_code=400, detail="scenario id mismatch")
        try:
            ctx.store.save(scenario)
        except ScenarioError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if apply:
            ctx.load(scenario_id)
        return {"id": scenario_id, "saved": True, "applied": apply}

    @app.delete("/api/v1/scenarios/{scenario_id}", dependencies=[Depends(auth)])
    async def delete_scenario(request: Request, scenario_id: str) -> dict[str, Any]:
        ctx = ctx_of(request)
        try:
            ctx.store.delete(scenario_id)
        except ScenarioError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"removed": scenario_id}

    @app.post("/api/v1/scenarios/{scenario_id}/load", dependencies=[Depends(auth)])
    async def load_scenario(request: Request, scenario_id: str) -> dict[str, Any]:
        ctx = ctx_of(request)
        try:
            ctx.load(scenario_id)
        except ScenarioError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return ctx.snapshot()

    @app.get("/api/v1/scenarios/{scenario_id}/export", dependencies=[Depends(auth)])
    async def export_scenario(request: Request, scenario_id: str) -> PlainTextResponse:
        ctx = ctx_of(request)
        try:
            text = ctx.store.export_text(scenario_id)
        except ScenarioError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return PlainTextResponse(
            text,
            media_type="application/x-yaml",
            headers={"Content-Disposition": f'attachment; filename="{scenario_id}.yaml"'},
        )

    @app.post("/api/v1/scenarios/{scenario_id}/capture-ha", dependencies=[Depends(auth)])
    async def capture_ha(request: Request, scenario_id: str) -> dict[str, Any]:
        ctx = ctx_of(request)
        try:
            ctx.store.get(scenario_id)
        except ScenarioError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        try:
            snapshot = await asyncio.to_thread(ctx.ha.create_snapshot, f"scenario:{scenario_id}")
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        _write_scenario_snapshot(ctx, scenario_id, snapshot["id"])
        return snapshot

    # ------------------------------------------------------------------------ HA
    @app.get("/api/v1/ha/token", dependencies=[Depends(auth)])
    async def get_ha_token(request: Request) -> dict[str, Any]:
        info = ctx_of(request).ha.token_info()
        if info is None:
            return {"configured": False, "url": settings.ha_url}
        return {"configured": True, **info}

    @app.post("/api/v1/ha/token", dependencies=[Depends(auth)])
    async def set_ha_token(request: Request, token: str = Body(..., embed=True)) -> dict[str, Any]:
        info = ctx_of(request).ha.set_token(token)
        return {"configured": True, "url": info["url"], "client_name": info["client_name"]}

    @app.post("/api/v1/ha/provision", dependencies=[Depends(auth)])
    async def provision_ha(request: Request) -> dict[str, Any]:
        return await ctx_of(request).ha.provision()

    @app.post("/api/v1/ha/reconcile", dependencies=[Depends(auth)])
    async def reconcile_ha(request: Request) -> dict[str, Any]:
        ctx = ctx_of(request)
        return {
            "status": "ok",
            "scenario": ctx.store.active_id,
            "entity_prefix": ctx.manifest()["entity_prefix"],
            "entities": len(ctx.manifest()["entries"]),
            "next": "Reload the heating_sim_bridge integration in HA to pick up new entities.",
        }

    @app.get("/api/v1/ha/snapshots", dependencies=[Depends(auth)])
    async def list_ha_snapshots(request: Request) -> dict[str, Any]:
        return {"snapshots": ctx_of(request).ha.list_snapshots()}

    @app.post("/api/v1/ha/snapshots", dependencies=[Depends(auth)])
    async def create_ha_snapshot(request: Request, note: str = Body(default="", embed=True)) -> dict[str, Any]:
        try:
            return await asyncio.to_thread(ctx_of(request).ha.create_snapshot, note)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.delete("/api/v1/ha/snapshots/{snapshot_id}", dependencies=[Depends(auth)])
    async def delete_ha_snapshot(request: Request, snapshot_id: str) -> dict[str, Any]:
        try:
            ctx_of(request).ha.delete_snapshot(snapshot_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"removed": snapshot_id}

    @app.post("/api/v1/ha/snapshots/{snapshot_id}/restore", dependencies=[Depends(auth)])
    async def restore_ha_snapshot(request: Request, snapshot_id: str) -> dict[str, Any]:
        try:
            return ctx_of(request).ha.request_restore(snapshot_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/v1/ha/entities", dependencies=[Depends(auth)])
    async def ha_entities(request: Request) -> dict[str, Any]:
        try:
            return await ctx_of(request).ha.ha_entities()
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    # ----------------------------------------------------------------- test hooks
    @app.post("/api/v1/test/wait", dependencies=[Depends(auth)])
    async def test_wait(request: Request, body: WaitRequest) -> dict[str, Any]:
        ctx = ctx_of(request)
        assert ctx.plant is not None
        elapsed = 0.0
        poll = max(0.1, min(body.poll_sim_s, 600.0))
        while elapsed <= body.timeout_sim_s:
            snapshot = ctx.snapshot()
            if _eval(body.condition, snapshot):
                return {"ok": True, "elapsed_sim_s": elapsed, "condition": body.condition}
            ctx.plant.advance(poll)
            elapsed += poll
        return {"ok": False, "elapsed_sim_s": elapsed, "condition": body.condition}

    @app.post("/api/v1/test/settle", dependencies=[Depends(auth)])
    async def test_settle(request: Request, body: SettleRequest) -> dict[str, Any]:
        ctx = ctx_of(request)
        assert ctx.plant is not None
        elapsed = 0.0
        stable = 0.0
        poll = 10.0
        last: float | None = None
        while elapsed <= body.timeout_sim_s:
            snapshot = ctx.snapshot()
            value = _resolve_path(snapshot, body.path)
            if value is None:
                raise HTTPException(status_code=400, detail=f"unknown path: {body.path}")
            value = float(value)
            if last is not None and abs(value - last) <= body.tolerance:
                stable += poll
            else:
                stable = 0.0
            if stable >= body.stable_sim_s:
                return {"ok": True, "value": value, "elapsed_sim_s": elapsed, "stable_sim_s": stable}
            last = value
            ctx.plant.advance(poll)
            elapsed += poll
        return {"ok": False, "value": last, "elapsed_sim_s": elapsed}

    @app.post("/api/v1/test/assert", dependencies=[Depends(auth)])
    async def test_assert(request: Request, body: AssertRequest) -> dict[str, Any]:
        snapshot = ctx_of(request).snapshot()
        results = []
        for assertion in body.assertions:
            try:
                ok = _eval(assertion.condition, snapshot)
                error = None
            except Exception as exc:  # noqa: BLE001
                ok = False
                error = str(exc)
            results.append({"ok": ok, "message": assertion.message, "error": error})
        return {"ok": all(r["ok"] for r in results), "results": results}

    # --------------------------------------------------------------------- UI/WS
    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html")

    @app.get("/schematic.js", include_in_schema=False)
    async def schematic_js() -> FileResponse:
        return FileResponse(WEB_DIR / "schematic.js", media_type="text/javascript")

    @app.get("/schematic.css", include_in_schema=False)
    async def schematic_css() -> FileResponse:
        return FileResponse(WEB_DIR / "schematic.css", media_type="text/css")

    @app.websocket("/api/v1/ws")
    async def websocket(websocket: WebSocket) -> None:
        await websocket.accept()
        try:
            while True:
                snapshot = websocket.app.state.ctx.snapshot()
                await websocket.send_json({"type": "state", "state": snapshot})
                await asyncio.sleep(1.0)
        except WebSocketDisconnect:
            return
        except Exception:  # noqa: BLE001
            return

    @app.get("/api/v1/schemas/manifest.json", dependencies=[Depends(auth)])
    async def manifest_schema() -> dict[str, Any]:
        return {
            "type": "object",
            "required": ["entries"],
            "properties": {
                "entity_prefix": {"type": "string"},
                "entries": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["sim_id", "signal", "platform", "object_id", "state_path"],
                    },
                },
            },
        }

    return app


# --------------------------------------------------------------------- helpers


def _run_loop(ctx: Context) -> None:
    plant = ctx.plant
    if plant is None or plant.clock.paused or plant.clock.mode != "continuous":
        ctx.last_tick = time.monotonic()
        ctx.accumulator = 0.0
        return
    now = time.monotonic()
    wall_dt = now - ctx.last_tick
    ctx.last_tick = now
    if wall_dt <= 0:
        return
    ctx.accumulator += min(wall_dt, 1.0) * plant.clock.scale
    steps = 0
    while ctx.accumulator >= plant.clock.step_s and steps < 10000:
        plant.tick(plant.clock.step_s)
        ctx.accumulator -= plant.clock.step_s
        steps += 1
    if steps:
        if ctx.mqtt:
            ctx.mqtt.publish_state(ctx.snapshot(), ctx.manifest())


def _controller_message(ctx: Context, suffix: str, payload: str) -> None:
    """Apply a HeatpumpsN controller message (state/# and status)."""
    plant = ctx.plant
    if plant is None:
        return
    if suffix == "status":
        plant.controller["status"] = payload.strip()
        return
    plant.apply_controller(suffix, payload)


def _mqtt_command(ctx: Context, sim_id: str, signal: str, payload: str) -> None:
    plant = ctx.plant
    if plant is None:
        return
    value: Any = payload
    if payload in {"ON", "on", "true", "True", "1"}:
        value = True
    elif payload in {"OFF", "off", "false", "False", "0"}:
        value = False
    else:
        try:
            value = json.loads(payload)
        except Exception:  # noqa: BLE001
            try:
                value = float(payload)
            except ValueError:
                value = payload

    if sim_id == "time" and signal == "scale":
        plant.set_time(float(value), None, None)
    elif sim_id == "time" and signal == "paused":
        plant.set_time(None, bool(value), None)
    elif sim_id == "scenario" and signal == "active":
        ctx.load(str(value))
    elif sim_id in plant.boilers:
        if signal == "enabled":
            plant.set_boiler(sim_id, bool(value), None)
        elif signal == "setpoint":
            plant.set_boiler(sim_id, None, float(value))
    elif sim_id in plant.pumps:
        plant.set_pump(sim_id, bool(value))
    elif sim_id in plant.mixers:
        plant.set_mixer(sim_id, "position", float(value))
    elif sim_id in plant.valves:
        plant.set_valve(sim_id, bool(value))
    elif sim_id in plant.acs:
        if signal == "climate":
            plant.set_ac(sim_id, "heat", float(value))
        elif signal == "target":
            plant.set_ac(sim_id, None, float(value))
        elif signal == "mode":
            plant.set_ac(sim_id, str(value), None)
    elif sim_id in plant.sensors:
        if signal == "temperature":
            plant.set_sensor(sim_id, float(value))
        elif signal == "offset":
            plant.set_sensor(sim_id, None, None, float(value), None)
        elif signal == "available":
            plant.set_sensor(sim_id, None, bool(value), None, None)
    else:
        log.warning("unknown MQTT command %s/%s", sim_id, signal)


def _capture_live(plant: Plant) -> Scenario:
    scenario = plant.scenario.model_copy(deep=True)
    scenario.time.scale = plant.clock.scale
    scenario.time.paused = plant.clock.paused
    scenario.time.start = plant.clock.now.isoformat()
    for boiler in scenario.boilers:
        state = plant.boilers[boiler.id]
        boiler.initial_enabled = state.enabled
        boiler.setpoint = state.cfg.setpoint
        boiler.initial_flow_temperature = round(state.flow_temp, 2)
        boiler.initial_return_temperature = round(state.return_temp, 2)
    for pump in scenario.pumps:
        pump.initial_on = plant.pumps[pump.id].requested_on
    for mixer in scenario.mixers:
        mixer.initial_position = round(plant.mixers[mixer.id].position, 1)
    for valve in scenario.radiator_valves:
        valve.initial_on = plant.valves[valve.id].requested_on
    for ac in scenario.acs:
        state = plant.acs[ac.id]
        ac.target = state.target
        ac.initial_on = state.mode != "off"
    for room in scenario.rooms:
        room.initial_temperature = round(plant.rooms[room.id].temperature, 3)
    return scenario


def _write_scenario_snapshot(ctx: Context, scenario_id: str, snapshot_id: str) -> None:
    path = ctx.settings.data_dir / "scenario-ha.json"
    data: dict[str, Any] = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            data = {}
    data[scenario_id] = snapshot_id
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _safe_builtins() -> dict[str, Any]:
    return {
        "abs": abs,
        "all": all,
        "any": any,
        "bool": bool,
        "float": float,
        "int": int,
        "len": len,
        "max": max,
        "min": min,
        "round": round,
        "sum": sum,
        "True": True,
        "False": False,
        "None": None,
    }


def _eval(condition: str, snapshot: dict[str, Any]) -> bool:
    if "__" in condition or "import" in condition or "lambda" in condition:
        raise ValueError("condition contains a forbidden token")
    env = {
        "state": snapshot,
        "rooms": snapshot.get("rooms", {}),
        "sensors": snapshot.get("sensors", {}),
        "boilers": snapshot.get("boilers", {}),
        "circuits": snapshot.get("circuits", {}),
        "acs": snapshot.get("acs", {}),
        "pumps": snapshot.get("pumps", {}),
        "mixers": snapshot.get("mixers", {}),
    }
    return bool(eval(condition, {"__builtins__": _safe_builtins()}, env))  # noqa: S307


def _resolve_path(data: Any, path: str) -> Any:
    """Resolve a dotted path, allowing IDs that themselves contain dots."""
    if not path:
        return data
    keys = path.split(".")
    value = data
    index = 0
    while index < len(keys):
        if not isinstance(value, dict):
            return None
        matched = None
        for end in range(len(keys), index, -1):
            candidate = ".".join(keys[index:end])
            if candidate in value:
                matched = candidate
                index = end
                break
        if matched is None:
            return None
        value = value[matched]
    return value


app = create_app()

# Roadmap and status

## Implemented in this repository

| Area | Status |
|---|---|
| FastAPI simulator, fixed-step clock, continuous mode | Done |
| Pause, step, advance, reset | Done |
| Boiler, pump, mixer, radiator valve, AC, sensor models | Done |
| Room/level physics, outdoor profile, couplings, passive cooling | Done |
| Fault injection and clearing | Done |
| Scenario store, templates, import/export, validation, save-active | Done |
| Manifest, `/describe`, JSON schema, event log | Done |
| Web UI | Done |
| Scene schematic (SVG) with live values and parameter editor | Done |
| REST/WS API | Done |
| MQTT telemetry and discovery | Done, optional |
| HA bridge custom integration | Done, initial version |
| HeatpumpsN adapter | Done, initial version |
| HA provisioner | Done, initial version |
| HA dashboard and base config | Done |
| Simulator tests | 25 passing (`make test`), including schematic layout |
| HA profile capture/restore | Capture implemented; restore via host script |
| Stack verification | 60 entities in HA 2026.11.0; writes, climate, faults, services, MQTT, snapshot verified |
| Continuous integration | GitHub Actions: pytest, compose validation, Python compile |

## Next steps

| Phase | Work |
|---|---|
| 6 | Extend `multizone_heating` with room demand, valve control, circuit/boiler demand and the controller adapter. See [MULTIZONE_HEATING.md](MULTIZONE_HEATING.md). |
| 7 | Validate the adapter against the exact HeatpumpsN `esp32dev_sim` key names and `/api/sim` contract. Add QEMU sidecar if the firmware must run in Docker. |
| 8 | Add richer UI charts, event timeline and fault presets. |
| 9 | Add full E2E tests with HA, VTherm and HeatpumpsN; add CI. |
| 10 | Active AC cooling behind the `cooling_source` interface. |

## Acceptance criteria

1. `docker compose up -d --build` starts simulator, HA, MQTT, adapter and provisioner.
2. Simulator UI and API are reachable; HA is reachable.
3. HA shows room temperatures and device entities from the manifest.
4. Time scale, pause, step and deterministic advance work.
5. Scenario create/save/load/delete/import/export work.
6. Boiler, pump, mixer, valve, AC and sensor faults appear in HA and the UI.
7. HeatpumpsN controls boiler, pumps and mixer through the adapter.
8. `multizone_heating` turns thermostat demand into circuit/boiler demand and valve states.
9. VTherm is optional; the stack works without it.
10. HA token retrieval and HA profile snapshot/restore work.
11. `/describe`, `/manifest` and JSON schemas document devices, sensors and commands.
12. Deterministic advance and test hooks support external test cases.

## Known limitations

- `esp32dev_sim` is not a Linux binary. The adapter expects an external
  endpoint. QEMU-in-Docker is a separate task.
- HA and HeatpumpsN run in real time. At 60x or 300x their control loops lag.
- VTherm uses real-time cycles; 10x is the practical upper bound for VTherm
  demos.
- MQTT `both` mode deliberately disables discovery to avoid duplicate entities.
- HA profile restore is a host operation because HA must be stopped.
- The bridge is an initial version: it covers the manifest platforms used by
  this simulator, but not every HA entity feature.
- The `multizone_heating` extension is specified but not yet implemented in
  this repository.

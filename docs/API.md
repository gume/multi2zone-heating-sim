# API

Base URL: `http://localhost:8088/api/v1`

Authentication: `Authorization: Bearer <SIM_API_TOKEN>`.
If `SIM_API_TOKEN` is empty, authentication is disabled for local development.

OpenAPI: `/docs`, `/openapi.json`.

## State and description

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Liveness and component health |
| GET | `/state` | Full simulator snapshot |
| GET | `/manifest` | Entity mapping for the HA bridge |
| GET | `/describe` | Capabilities, limits, schemas |
| GET | `/events?since=` | Event log |
| WS | `/ws` | State/event push |

## Time

```json
POST /time
{"scale": 60, "paused": false, "mode": "continuous"}
```

| Method | Path | Body |
|---|---|---|
| POST | `/time` | `{scale, paused, mode}` |
| POST | `/time/step` | `{seconds}` |
| POST | `/time/advance` | `{seconds}` |
| POST | `/time/reset` | `{}` |

## Actuators

| Method | Path | Body |
|---|---|---|
| PATCH | `/boilers/{id}` (alias `/boiler/{id}`) | `{enabled, setpoint}` |
| PATCH | `/pumps/{id}` | `{on}` |
| PATCH | `/circuits/{id}/pump` | `{on}` (all pumps on the circuit) |
| PATCH | `/mixers/{id}` | `{command, position}` |
| PATCH | `/circuits/{id}/mixer` | `{command, position}` (all mixers on the circuit) |
| PATCH | `/radiator-valves/{id}` (alias `/radiators/{id}/valve`) | `{on}` |
| PATCH | `/acs/{id}` | `{mode, target}` |
| PATCH | `/sensors/{id}` | `{value, available, offset, frozen}` |
| PATCH | `/outdoor` | `{value}` (null clears the override) |

`command` for a mixer is `open`, `close`, `stop` or `position`.

## Faults

```json
POST /faults
{"target": "boiler.main", "type": "boiler_off", "params": {}}
```

| Method | Path |
|---|---|
| POST | `/faults` |
| DELETE | `/faults/{id}` |

## Scenarios

| Method | Path | Description |
|---|---|---|
| GET | `/scenarios` | List stored scenarios and active ID |
| POST | `/scenarios` | Create from template or full scenario |
| GET | `/scenarios/{id}` | Read |
| PUT | `/scenarios/{id}` | Replace; `?apply=true` also loads it |
| DELETE | `/scenarios/{id}` | Delete |
| POST | `/scenarios/{id}/load` | Load and reset |
| POST | `/scenarios/save-active` | Save live state as scenario |
| POST | `/scenarios/{id}/capture-ha` | Capture HA profile (stub) |
| POST | `/scenarios/validate` | Validate a scenario |
| GET | `/scenarios/{id}/export` | Export YAML |
| POST | `/scenarios/import` | Import YAML/JSON |

## HA integration

| Method | Path | Description |
|---|---|---|
| GET | `/ha/token` | Return HA URL and stored token |
| POST | `/ha/token` | Store a token |
| POST | `/ha/provision` | Provision HA (delegates to provisioner) |
| POST | `/ha/reconcile` | Reconcile HA with active scenario |
| GET/POST | `/ha/snapshots` | List/create HA profile snapshots |
| DELETE | `/ha/snapshots/{id}` | Delete snapshot |
| POST | `/ha/snapshots/{id}/restore` | Mark a snapshot for host restore |
| GET | `/ha/entities` | Proxy HA entity states |

`POST /ha/snapshots/{id}/restore` writes a restore marker. The actual file
replacement happens on the host with `make ha-restore SNAPSHOT=<id>`, because
HA must be stopped while its `.storage` is rewritten.

## Test hooks

| Method | Path | Description |
|---|---|---|
| POST | `/test/wait` | Advance until a condition is true |
| POST | `/test/settle` | Advance until a value is stable |
| POST | `/test/assert` | Evaluate assertions |

See [TEST_HOOKS.md](TEST_HOOKS.md).

## Web UI

`GET /` serves the simulator page. It draws the active scenario as an SVG
schematic (`schematic.js` + `schematic.css`) with live values:

- boiler: firing state, flow/return/setpoint,
- circuits: pump, mixer position, header and trunk pipe colours,
- rooms: temperature and heat input, radiator valves, AC state, sensor dots,
- outdoor temperature.

The same page has a parameter editor (boiler, pump, mixer, rooms, radiators,
ACs, sensors). **Apply & reload** sends `PUT /scenarios/{id}?apply=true`.

The page accepts `?token=<SIM_API_TOKEN>` in the URL in addition to the
Connection panel.

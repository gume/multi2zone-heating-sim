# Test hooks

The simulator provides deterministic time control and server-side conditions so
external test projects do not need to poll and sleep.

## Deterministic advance

```bash
curl -X POST -H "Authorization: Bearer $SIM_API_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"seconds": 3600}' \
  http://localhost:8088/api/v1/time/advance
```

The simulator runs exactly `seconds / step` fixed steps and returns the new
state.

## Wait for a condition

```json
POST /api/v1/test/wait
{
  "condition": "state['rooms']['room.living']['temperature'] >= 21.0",
  "timeout_sim_s": 7200,
  "poll_sim_s": 10
}
```

The condition is evaluated with:

- `state`: the current snapshot,
- `rooms`: alias for `state["rooms"]`,
- `sensors`: alias for `state["sensors"]`,
- `boilers`, `circuits`, `acs`.

Only a restricted expression is allowed. Do not use imports or attribute access
on arbitrary objects.

## Settle

```json
POST /api/v1/test/settle
{
  "path": "rooms.room.living.temperature",
  "tolerance": 0.05,
  "stable_sim_s": 300,
  "timeout_sim_s": 7200
}
```

## Assert

```json
POST /api/v1/test/assert
{
  "assertions": [
    {"condition": "rooms['room.living']['temperature'] > 19.0", "message": "room warmed"},
    {"condition": "boilers['boiler.main']['firing'] == true", "message": "boiler fired"}
  ]
}
```

## Scenario import

External test projects can import scenario YAML:

```bash
curl -X POST -H "Authorization: Bearer $SIM_API_TOKEN" \
  -H 'Content-Type: application/x-yaml' \
  --data-binary @tc-01.yaml \
  http://localhost:8088/api/v1/scenarios/import
```

and then load it by ID.

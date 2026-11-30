# Extending

## Add a device type

1. Add a config model in `simulator/app/models.py`.
2. Add a state class and update logic in `simulator/app/plant.py`.
3. Add manifest entries in `simulator/app/manifest.py`.
4. Add API command endpoints if the device is writable.
5. Add a bridge platform entity if a new HA platform is needed.
6. Document the device in `docs/FEATURES.md`.

## Add a sensor

Sensors are generic. Add a `SensorConfig` to the scenario with a room and an
offset. The manifest and API handle it automatically.

## Add a fault type

1. Add the fault name to `capabilities.py`.
2. Handle it in `plant.py`.
3. Add it to the UI fault panel.
4. Add a test.

## Add a scenario template

Create `scenarios/templates/<name>.yaml` and reference it from
`POST /api/v1/scenarios` with `{"template": "<name>"}`.

## External test cases

External projects can:

- import scenario YAML via `/scenarios/import`,
- load it via `/scenarios/{id}/load`,
- use `/test/wait`, `/test/settle`, `/test/assert`,
- read `/manifest` to map simulator signals to HA entities.

The simulator does not ship project-specific test cases, room controllers or
custom Lovelace cards. Those belong to the consuming project.

## Consuming projects

The bridge creates generic devices and suggests room areas. A consuming project
can install its own cards, controllers and automations, then capture the
resulting HA setup with:

```bash
POST /api/v1/scenarios/{id}/capture-ha
```

The captured profile is stored with the scenario and can be restored with
`make ha-restore SNAPSHOT=<id>`.

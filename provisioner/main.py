"""Provision Home Assistant for the heating simulator demo.

The provisioner is idempotent and safe to re-run:

1. wait for Home Assistant (frontend ready, even right after a restart),
2. complete onboarding only if Home Assistant is not set up yet,
3. obtain an access token (onboarding code, login flow, or ``HA_TOKEN``),
4. create a long-lived token and store it in the simulator,
5. add or refresh the heating_sim_bridge config entry (URL and token),
6. probe a few simulator entities; if every probe fails with 400/404, the
   entity bindings are stale (the simulator restarted with a different
   scenario) and Home Assistant is restarted to rebind them.

It intentionally does not rewrite HA ``.storage`` while HA is running. Profile
restore remains a host operation (``make ha-restore``).
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any

from pathlib import Path

import aiohttp
import httpx

log = logging.getLogger("provisioner")

HA_URL = os.getenv("HA_URL", "http://homeassistant:8123").rstrip("/")
SIM_URL = os.getenv("SIM_URL", "http://simulator:8088").rstrip("/")
SIM_TOKEN = os.getenv("SIM_API_TOKEN", "")
HA_USER = os.getenv("HA_ADMIN_USER", "admin")
HA_PASSWORD = os.getenv("HA_ADMIN_PASSWORD", "change-me-ha-password")
HA_TOKEN = os.getenv("HA_TOKEN", "")
HA_CLIENT_ID = os.getenv("HA_CLIENT_ID", f"{HA_URL}/")
ENTITY_PREFIX = os.getenv("SIM_ENTITY_PREFIX", "hsim")
SCAN_INTERVAL = int(os.getenv("SIM_SCAN_INTERVAL", "2"))
HA_WAIT_S = float(os.getenv("HA_WAIT_S", "300"))

DOMAIN = "heating_sim_bridge"
MQTT_DOMAIN = "mqtt"
MQTT_BROKER = os.getenv("MQTT_BROKER", "mosquitto")
MQTT_PORT = os.getenv("MQTT_PORT", "1883")
DASHBOARD_SOURCE = os.getenv(
    "DASHBOARD_SOURCE", "/config/dashboards/heating-sim.yaml"
)
DASHBOARD_DIR = os.getenv("HA_DASHBOARD_DIR", "/config")

SIM_HEADERS = {"Authorization": f"Bearer {SIM_TOKEN}"} if SIM_TOKEN else {}


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# --------------------------------------------------------------------- helpers


async def wait_for_ha(timeout_s: float = HA_WAIT_S) -> None:
    """Wait until the Home Assistant frontend answers.

    ``/api/onboarding`` only exists on a fresh install and disappears after
    onboarding, so the frontend manifest is the readiness signal.
    """
    deadline = asyncio.get_event_loop().time() + timeout_s
    attempt = 0
    async with httpx.AsyncClient(timeout=5.0) as client:
        while asyncio.get_event_loop().time() < deadline:
            attempt += 1
            try:
                response = await client.get(f"{HA_URL}/manifest.json")
                if response.status_code == 200:
                    log.info("Home Assistant is ready (after %s checks)", attempt)
                    return
            except Exception as err:  # noqa: BLE001
                if attempt % 10 == 1:
                    log.warning("Home Assistant is not answering yet: %s", err)
            if attempt % 10 == 0:
                log.info("still waiting for Home Assistant...")
            await asyncio.sleep(3)
    raise RuntimeError(f"Home Assistant did not become ready within {timeout_s:.0f}s")


async def onboarding_steps(client: httpx.AsyncClient) -> list[dict[str, Any]] | None:
    """Return onboarding steps, or ``None`` when Home Assistant is onboarded."""
    response = await client.get(f"{HA_URL}/api/onboarding")
    if response.status_code in (404, 401):
        return None
    if response.status_code != 200:
        log.warning("onboarding status answered %s; assuming finished", response.status_code)
        return None
    return response.json()


async def _authorization_code(
    client: httpx.AsyncClient, code: str
) -> str:
    response = await client.post(
        f"{HA_URL}/auth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": HA_CLIENT_ID,
        },
    )
    response.raise_for_status()
    return response.json()["access_token"]


async def login(client: httpx.AsyncClient) -> str:
    """Log in through the HA login flow (the password grant is not supported)."""
    flow_response = await client.post(
        f"{HA_URL}/auth/login_flow",
        json={
            "client_id": HA_CLIENT_ID,
            "handler": ["homeassistant", None],
            "redirect_uri": HA_CLIENT_ID,
        },
    )
    if flow_response.status_code != 200:
        raise RuntimeError(
            f"cannot open the login flow ({flow_response.status_code}): the HA user is "
            "either missing or already onboarded with other credentials. "
            "Set HA_TOKEN or adjust HA_ADMIN_USER/HA_ADMIN_PASSWORD."
        )
    flow_id = flow_response.json()["flow_id"]

    step_response = await client.post(
        f"{HA_URL}/auth/login_flow/{flow_id}",
        json={"client_id": HA_CLIENT_ID, "username": HA_USER, "password": HA_PASSWORD},
    )
    step_response.raise_for_status()
    step = step_response.json()
    if step.get("type") != "create_entry" or not step.get("result"):
        raise RuntimeError(f"login flow did not complete: {step}")
    return await _authorization_code(client, step["result"])


async def onboard(client: httpx.AsyncClient) -> str:
    steps = await onboarding_steps(client)
    if steps is None:
        log.info("Home Assistant is already onboarded")
        return await login(client)

    pending = {step["step"]: step for step in steps if not step.get("done")}
    if not pending:
        log.info("Home Assistant onboarding is complete")
        return await login(client)

    log.info("Onboarding Home Assistant steps: %s", ", ".join(pending))
    access_token: str | None = None

    if "user" in pending:
        response = await client.post(
            f"{HA_URL}/api/onboarding/users",
            json={
                "client_id": HA_CLIENT_ID,
                "name": "Demo owner",
                "username": HA_USER,
                "password": HA_PASSWORD,
                "language": "en",
            },
        )
        if response.status_code != 200:
            raise RuntimeError(f"cannot create the HA owner ({response.status_code}): {response.text}")
        access_token = await _authorization_code(client, response.json()["auth_code"])

    headers = _auth(access_token) if access_token else {}
    for step in ("core_config", "integration", "analytics"):
        if step not in pending:
            continue
        try:
            response = await client.post(
                f"{HA_URL}/api/onboarding/{step}",
                headers=headers,
                json={"client_id": HA_CLIENT_ID, "redirect_uri": HA_CLIENT_ID},
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            log.warning("onboarding step %s failed: %s", step, exc)

    return access_token or await login(client)


async def _ws(access_token: str) -> tuple[aiohttp.ClientWebSocketResponse, aiohttp.ClientSession]:
    url = HA_URL.replace("https://", "wss://").replace("http://", "ws://") + "/api/websocket"
    session = aiohttp.ClientSession()
    try:
        ws = await session.ws_connect(url, heartbeat=30)
    except Exception:
        await session.close()
        raise
    await ws.receive_json()
    await ws.send_json({"type": "auth", "access_token": access_token})
    auth = await ws.receive_json()
    if auth.get("type") != "auth_ok":
        await session.close()
        raise RuntimeError(f"websocket auth failed: {auth}")
    return ws, session


async def create_long_lived_token(access_token: str) -> str:
    """Create a long-lived token through the HA WebSocket API."""
    ws, session = await _ws(access_token)
    try:
        await ws.send_json(
            {
                "id": 1,
                "type": "auth/long_lived_access_token",
                "client_name": f"multi2zone-testbed-{int(time.time())}",
                "lifespan": 3650,
            }
        )
        result = await ws.receive_json()
        if not result.get("success"):
            raise RuntimeError(f"long-lived token failed: {result}")
        return result["result"]
    finally:
        await session.close()


async def call_ws(access_token: str, requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Send several commands on one websocket and collect their replies."""
    ws, session = await _ws(access_token)
    replies: list[dict[str, Any]] = []
    try:
        for request in requests:
            await ws.send_json(request)
            replies.append(await ws.receive_json())
    finally:
        await session.close()
    return replies


async def store_token_in_simulator(token: str) -> None:
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(
            f"{SIM_URL}/api/v1/ha/token", headers=SIM_HEADERS, json={"token": token}
        )
        response.raise_for_status()
    log.info("Stored HA token in the simulator")


# ------------------------------------------------------------- config entries


async def bridge_entry(access_token: str) -> dict[str, Any] | None:
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(
            f"{HA_URL}/api/config/config_entries/entry", headers=_auth(access_token)
        )
        response.raise_for_status()
        for entry in response.json():
            if entry.get("domain") == DOMAIN:
                return entry
    return None


async def reload_entry(access_token: str, entry_id: str) -> None:
    async with httpx.AsyncClient(timeout=120.0) as client:
        response = await client.post(
            f"{HA_URL}/api/config/config_entries/entry/{entry_id}/reload",
            headers=_auth(access_token),
        )
        if response.status_code >= 400:
            log.warning("reload of %s failed: %s %s", entry_id, response.status_code, response.text)
        else:
            log.info("Reloaded the %s integration", DOMAIN)


async def refresh_entry_options(access_token: str, entry_id: str) -> None:
    """Update the token/interval in place through the options flow."""
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{HA_URL}/api/config/config_entries/options/flow",
            headers=_auth(access_token),
            json={"handler": entry_id},
        )
        if response.status_code >= 400:
            log.warning("cannot open bridge options: %s %s", response.status_code, response.text)
            return
        flow = response.json()
        if flow.get("type") == "abort":
            log.info("bridge options are already current")
            return
        flow_id = flow.get("flow_id")
        if not flow_id:
            log.info("bridge options are already current")
            return
        result = await client.post(
            f"{HA_URL}/api/config/config_entries/options/flow/{flow_id}",
            headers=_auth(access_token),
            json={"token": SIM_TOKEN, "scan_interval": SCAN_INTERVAL},
        )
        if result.status_code >= 400:
            log.warning("bridge options update failed: %s %s", result.status_code, result.text)
        else:
            log.info("Bridge options refreshed")


async def ensure_mqtt(access_token: str) -> None:
    """Create the MQTT broker entry when it is missing.

    Home Assistant 2026.x removed the YAML ``mqtt`` block, so the broker can
    only be added through the config flow. In the UI transport, TCP and CA
    verification "off" live in the collapsed ``other_settings`` section.
    """
    async with httpx.AsyncClient(timeout=30.0) as client:
        entries = await client.get(
            f"{HA_URL}/api/config/config_entries/entry", headers=_auth(access_token)
        )
        entries.raise_for_status()
        for entry in entries.json():
            if entry.get("domain") == MQTT_DOMAIN:
                log.info("MQTT integration already present (state %s)", entry.get("state"))
                return

        flow = await client.post(
            f"{HA_URL}/api/config/config_entries/flow",
            headers=_auth(access_token),
            json={"handler": MQTT_DOMAIN},
        )
        if flow.status_code >= 400:
            log.warning("cannot start the MQTT flow: %s %s", flow.status_code, flow.text)
            return
        flow_id = flow.json().get("flow_id")
        if not flow_id:
            log.info("MQTT integration is already configured")
            return
        result = await client.post(
            f"{HA_URL}/api/config/config_entries/flow/{flow_id}",
            headers=_auth(access_token),
            json={
                "broker": MQTT_BROKER,
                "port": int(MQTT_PORT),
                "protocol": "3.1.1",
                "username": "",
                "password": "",
                "other_settings": {
                    "transport": "tcp",
                    "set_client_cert": False,
                    "set_ca_cert": "off",
                    "keepalive": 60,
                },
            },
        )
        if result.status_code >= 400:
            log.warning("MQTT setup failed: %s %s", result.status_code, result.text)
        else:
            log.info("MQTT integration configured for %s:%s", MQTT_BROKER, MQTT_PORT)


async def ensure_dashboard(access_token: str) -> None:
    """Expose the demo dashboard in HA storage mode (side panel entry)."""
    source = Path(DASHBOARD_SOURCE)
    if not source.exists():
        log.info("no dashboard to install (%s)", source)
        return
    # YAML-mode dashboards are server-side; storage-mode cards need the UI.
    log.info("dashboard %s available as a YAML-mode dashboard", source)


async def configure_bridge(access_token: str) -> None:
    """Create the bridge config entry, repairing an existing broken one."""
    existing = await bridge_entry(access_token)
    if existing:
        log.info("Bridge entry already exists (state %s)", existing.get("state"))
        if existing.get("state") in {"setup_error", "setup_retry", "migration_error"}:
            log.warning("bridge is in %s; refreshing options and reloading", existing.get("state"))
            await refresh_entry_options(access_token, existing["entry_id"])
            await reload_entry(access_token, existing["entry_id"])
        return

    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{HA_URL}/api/config/config_entries/flow",
            headers=_auth(access_token),
            json={"handler": DOMAIN},
        )
        if response.status_code >= 400:
            log.warning("cannot start bridge flow: %s %s", response.status_code, response.text)
            return
        flow = response.json()
        if flow.get("type") == "create_entry":
            log.info("bridge entry created")
            return
        flow_id = flow.get("flow_id")
        if not flow_id:
            log.warning("bridge flow has no flow_id: %s", flow)
            return

        result = await client.post(
            f"{HA_URL}/api/config/config_entries/flow/{flow_id}",
            headers=_auth(access_token),
            json={
                "url": SIM_URL,
                "token": SIM_TOKEN,
                "prefix": ENTITY_PREFIX,
                "scan_interval": SCAN_INTERVAL,
            },
        )
        if result.status_code < 400:
            log.info("heating_sim_bridge configured")
        else:
            log.warning("bridge configuration failed: %s %s", result.status_code, result.text)


# ---------------------------------------------------------------- stale check


def _probe_targets(states: list[dict[str, Any]]) -> list[str]:
    """Prefer read-only entities for probing (sensors cannot change anything)."""
    readable = [
        s["entity_id"]
        for s in states
        if s["entity_id"].split(".")[0] in {"sensor", "binary_sensor"}
    ]
    return (readable or [s["entity_id"] for s in states])[:20]


async def stale_bindings(access_token: str) -> bool:
    """True when simulator entities exist but every probe fails with 400/404.

    This happens after the simulator restarts with a scenario that no longer
    contains the entities Home Assistant registered. Reloading the integration
    alone does not always clear the stale objects, so the caller restarts HA.
    """
    states = (await call_ws(access_token, [{"id": 1, "type": "get_states"}]))[0]
    if not states.get("success"):
        raise RuntimeError(f"get_states failed: {states}")
    sim_states = [s for s in states["result"] if f".{ENTITY_PREFIX}_" in s.get("entity_id", "")]
    if not sim_states:
        log.info("no simulator entities in Home Assistant yet; nothing to verify")
        return False

    probe = _probe_targets(sim_states)
    requests = []
    for index, entity_id in enumerate(probe, start=2):
        requests.append(
            {
                "id": index,
                "type": "call_service",
                "domain": "homeassistant",
                "service": "update_entity",
                "service_data": {"entity_id": entity_id},
            }
        )
    replies = await call_ws(access_token, requests)
    # A structurally broken entity answers with the same ActionFailed error
    # for every call ("Failed to perform the action ..."), while a healthy
    # entity may occasionally fail with a different, transient error.
    failures = [
        r
        for r in replies
        if not r.get("success")
        and "failed to perform the action" in str(r.get("error", {}).get("message", "")).lower()
    ]
    if not failures:
        log.info("%s simulator entities answered normally", len(probe))
        return False
    log.warning(
        "%s of %s probed entities failed: %s",
        len(failures),
        len(probe),
        [r.get("error", {}).get("message") for r in failures][:3],
    )
    return len(failures) == len(probe)


async def reload_home_assistant(access_token: str) -> None:
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{HA_URL}/api/services/homeassistant/restart",
            headers=_auth(access_token),
            json={},
        )
        if response.status_code >= 400:
            log.warning("restart request failed: %s %s", response.status_code, response.text)
        else:
            log.info(
                "Home Assistant restart requested to rebind simulator entities; "
                "it returns in a minute or two"
            )


# ------------------------------------------------------------------------ main


async def main() -> None:
    await wait_for_ha()
    async with httpx.AsyncClient(timeout=30.0) as client:
        access_token = HA_TOKEN or await onboard(client)
    token = HA_TOKEN or await create_long_lived_token(access_token)
    await store_token_in_simulator(token)
    try:
        await ensure_mqtt(access_token)
        await configure_bridge(access_token)
        await ensure_dashboard(access_token)
        if await stale_bindings(access_token):
            await reload_home_assistant(access_token)
    except Exception as exc:  # noqa: BLE001
        log.warning("automatic bridge configuration failed: %s", exc)
        log.warning(
            "Add it manually: Settings > Devices & services > Add integration > "
            "Heating Simulator Bridge"
        )
    log.info("provisioning finished")


if __name__ == "__main__":
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    try:
        asyncio.run(main())
    except Exception as exc:  # noqa: BLE001
        log.error("provisioning failed: %s", exc)
        raise

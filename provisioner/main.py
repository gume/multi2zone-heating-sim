"""Provision Home Assistant for the heating simulator demo.

The provisioner is idempotent:

1. wait for Home Assistant,
2. complete the owner onboarding if needed,
3. obtain an access token (password grant or a provided HA_TOKEN),
4. create a long-lived token and store it in the simulator,
5. add the heating_sim_bridge config entry through the WebSocket API.

It intentionally does not rewrite HA `.storage` while HA is running. Profile
restore remains a host operation (`make ha-restore`).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from typing import Any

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

SIM_HEADERS = {"Authorization": f"Bearer {SIM_TOKEN}"} if SIM_TOKEN else {}


async def wait_for_ha(timeout_s: float = 180.0) -> None:
    deadline = asyncio.get_event_loop().time() + timeout_s
    async with httpx.AsyncClient(timeout=5.0) as client:
        while asyncio.get_event_loop().time() < deadline:
            try:
                response = await client.get(f"{HA_URL}/api/onboarding")
                if response.status_code == 200:
                    log.info("Home Assistant is reachable")
                    return
            except Exception:  # noqa: BLE001
                pass
            await asyncio.sleep(3)
    raise RuntimeError("Home Assistant did not become reachable")


async def get_onboarding(client: httpx.AsyncClient) -> list[dict[str, Any]]:
    response = await client.get(f"{HA_URL}/api/onboarding")
    response.raise_for_status()
    return response.json()


async def login(client: httpx.AsyncClient) -> str:
    """Log in through the HA login flow (password grant is not supported)."""
    flow_response = await client.post(
        f"{HA_URL}/auth/login_flow",
        json={
            "client_id": HA_CLIENT_ID,
            "handler": ["homeassistant", None],
            "redirect_uri": HA_CLIENT_ID,
        },
    )
    flow_response.raise_for_status()
    flow_id = flow_response.json()["flow_id"]

    step_response = await client.post(
        f"{HA_URL}/auth/login_flow/{flow_id}",
        json={
            "client_id": HA_CLIENT_ID,
            "username": HA_USER,
            "password": HA_PASSWORD,
        },
    )
    step_response.raise_for_status()
    step = step_response.json()
    if step.get("type") != "create_entry" or not step.get("result"):
        raise RuntimeError(f"login flow did not complete: {step}")

    token_response = await client.post(
        f"{HA_URL}/auth/token",
        data={
            "grant_type": "authorization_code",
            "code": step["result"],
            "client_id": HA_CLIENT_ID,
        },
    )
    token_response.raise_for_status()
    return token_response.json()["access_token"]


async def onboard(client: httpx.AsyncClient) -> str | None:
    steps = await get_onboarding(client)
    pending = {step["step"]: step for step in steps if not step.get("done")}
    if not pending:
        log.info("Home Assistant is already onboarded")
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
        response.raise_for_status()
        auth_code = response.json()["auth_code"]
        token_response = await client.post(
            f"{HA_URL}/auth/token",
            data={
                "grant_type": "authorization_code",
                "code": auth_code,
                "client_id": HA_CLIENT_ID,
            },
        )
        token_response.raise_for_status()
        access_token = token_response.json()["access_token"]

    headers = {"Authorization": f"Bearer {access_token}"} if access_token else {}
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


async def create_long_lived_token(access_token: str) -> str:
    """Create a long-lived token through the HA WebSocket API."""
    url = HA_URL.replace("https://", "wss://").replace("http://", "ws://") + "/api/websocket"
    async with aiohttp.ClientSession() as session:
        async with session.ws_connect(url, heartbeat=30) as ws:
            await ws.receive_json()
            await ws.send_json({"type": "auth", "access_token": access_token})
            auth = await ws.receive_json()
            if auth.get("type") != "auth_ok":
                raise RuntimeError(f"websocket auth failed: {auth}")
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


async def store_token_in_simulator(token: str) -> None:
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(
            f"{SIM_URL}/api/v1/ha/token",
            headers=SIM_HEADERS,
            json={"token": token},
        )
        response.raise_for_status()
    log.info("Stored HA token in the simulator")


async def configure_bridge(token: str) -> None:
    """Create the heating_sim_bridge config entry through the HA REST API."""
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{HA_URL}/api/config/config_entries/flow",
            headers=headers,
            json={"handler": "heating_sim_bridge"},
        )
        if response.status_code >= 400:
            log.warning("cannot start bridge flow: %s %s", response.status_code, response.text)
            return
        flow = response.json()
        if flow.get("type") == "create_entry":
            log.info("bridge entry already created")
            return
        flow_id = flow.get("flow_id")
        if not flow_id:
            log.warning("bridge flow has no flow_id: %s", flow)
            return

        result = await client.post(
            f"{HA_URL}/api/config/config_entries/flow/{flow_id}",
            headers=headers,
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


async def main() -> None:
    await wait_for_ha()
    async with httpx.AsyncClient(timeout=30.0) as client:
        access_token = HA_TOKEN or await onboard(client)
        if not HA_TOKEN:
            token = await create_long_lived_token(access_token)
            await store_token_in_simulator(token)
        else:
            await store_token_in_simulator(HA_TOKEN)
            token = HA_TOKEN
    try:
        await configure_bridge(token)
    except Exception as exc:  # noqa: BLE001
        log.warning("automatic bridge configuration failed: %s", exc)
        log.warning("Add the integration manually: Settings > Devices & services > Add integration > Heating Simulator Bridge")
    log.info("provisioning finished")


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        asyncio.run(main())
    except Exception as exc:  # noqa: BLE001
        log.error("provisioning failed: %s", exc)
        raise

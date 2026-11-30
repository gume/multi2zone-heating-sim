"""Simulator health helper used by the config flow and the provisioner."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__name__)

HEALTH_PATH = "/api/v1/health"
TOKEN_HINT = (
    "the simulator is reachable but rejected its API token: it was most likely "
    "restarted with a different SIM_API_TOKEN. Re-run `make provision` or update "
    "the token in the integration options."
)


async def async_check_simulator(
    hass: Any,
    url: str,
    token: str,
    timeout: int = 10,
) -> tuple[bool, str | None, str | None]:
    """Return ``(ok, version, reason)`` for a simulator endpoint.

    ``reason`` is one of ``unreachable``, ``unauthorized``, ``http_<status>``
    or ``None``. The health endpoint is token protected together with the rest
    of the API, so a 401 means the URL is right but the token is stale.
    """
    session = async_get_clientsession(hass)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    target = f"{url.rstrip('/')}{HEALTH_PATH}"
    try:
        async with session.get(target, headers=headers, timeout=timeout) as response:
            if response.status == 401:
                return False, None, "unauthorized"
            if response.status != 200:
                return False, None, f"http_{response.status}"
            payload: dict[str, Any] = await response.json()
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("simulator health check failed for %s: %s", target, err)
        return False, None, "unreachable"
    return True, str(payload.get("version") or ""), None


def describe_failure(reason: str | None) -> str:
    """Human readable hint for a failed health check."""
    if reason == "unauthorized":
        return TOKEN_HINT
    if reason == "unreachable":
        return "cannot reach the simulator; check the URL and that the simulator is running"
    return f"simulator returned {reason}"


async def async_simulator_version(hass: Any, url: str, token: str) -> str | None:
    ok, version, _ = await async_check_simulator(hass, url, token)
    return version if ok else None

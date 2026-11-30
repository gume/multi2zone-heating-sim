"""Data coordinator for the heating simulator bridge."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any
from urllib.parse import quote

from aiohttp import ClientError, ClientResponseError

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import CONF_SCAN_INTERVAL, CONF_TOKEN, CONF_URL, DOMAIN

_LOGGER = logging.getLogger(__name__)


class HeatingSimCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Poll the simulator and translate entity writes into API calls."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        self.url = str(entry.data[CONF_URL]).rstrip("/")
        self.token = str(entry.data.get(CONF_TOKEN, ""))
        self.manifest: dict[str, Any] = {}
        self.scenarios: list[dict[str, Any]] = []
        self._headers: dict[str, str] = {"Accept": "application/json"}
        if self.token:
            self._headers["Authorization"] = f"Bearer {self.token}"

        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(
                seconds=int(entry.options.get(CONF_SCAN_INTERVAL, entry.data.get(CONF_SCAN_INTERVAL, 2)))
            ),
        )

    # ------------------------------------------------------------------ polling
    async def _async_update_data(self) -> dict[str, Any]:
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(f"{self.url}/api/v1/state", headers=self._headers) as response:
                response.raise_for_status()
                state = await response.json()
            async with session.get(f"{self.url}/api/v1/manifest", headers=self._headers) as response:
                response.raise_for_status()
                self.manifest = await response.json()
            async with session.get(f"{self.url}/api/v1/scenarios", headers=self._headers) as response:
                if response.status == 200:
                    payload = await response.json()
                    self.scenarios = payload.get("scenarios", [])
        except (ClientError, ClientResponseError, TimeoutError) as err:
            raise UpdateFailed(f"simulator unavailable: {err}") from err
        except Exception as err:  # noqa: BLE001
            raise UpdateFailed(f"simulator response error: {err}") from err
        return state

    # ------------------------------------------------------------------- writes
    async def async_call(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
    ) -> Any:
        """Call an arbitrary simulator API endpoint and refresh state."""
        session = async_get_clientsession(self.hass)
        url = f"{self.url}{path if path.startswith('/') else '/' + path}"
        headers = dict(self._headers)
        if body is not None:
            headers["Content-Type"] = "application/json"
        async with session.request(method.upper(), url, headers=headers, json=body) as response:
            response.raise_for_status()
            if response.content_type == "application/json":
                result = await response.json()
            else:
                result = await response.text()
        await self.async_request_refresh()
        return result

    async def async_write(self, entry: dict[str, Any], value: Any) -> None:
        """Write a value using the manifest write descriptor."""
        write = entry.get("write") or {}
        if not write:
            raise ValueError(f"{entry.get('key')} is not writable")
        method = write.get("method", "PATCH")
        path = write["path"]
        # Tolerate older manifests that omit the API base prefix.
        if path.startswith("/api/"):
            pass
        elif path.startswith("/scenarios/") or path.startswith("/boilers/") or path.startswith("/pumps/"):
            path = "/api/v1" + path
        elif path in {"/time", "/faults", "/outdoor"} or path.startswith(("/acs/", "/sensors/", "/mixers/", "/radiator-valves/")):
            path = "/api/v1" + path
        if "{value}" in path:
            path = path.replace("{value}", quote(str(value), safe=""))
            await self.async_call(method, path)
            return
        field = write.get("field")
        body = {field: value} if field else {"value": value}
        await self.async_call(method, path, body)

    # ------------------------------------------------------------------ helpers
    def entry_by_key(self, key: str) -> dict[str, Any] | None:
        for item in self.manifest.get("entries", []):
            if item.get("key") == key:
                return item
        return None

    def value(self, entry: dict[str, Any]) -> Any:
        path = entry.get("state_path")
        if not path or self.data is None:
            return None
        value: Any = self.data
        for key in path:
            if not isinstance(value, dict):
                return None
            value = value.get(key)
        return value

    def extra_value(self, entry: dict[str, Any], name: str) -> Any:
        path = (entry.get("extra") or {}).get(name)
        if not path or self.data is None:
            return None
        value: Any = self.data
        for key in path:
            if not isinstance(value, dict):
                return None
            value = value.get(key)
        return value

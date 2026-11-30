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



class SimulatorUnavailable(UpdateFailed):
    """The simulator could not be reached."""


class SimulatorAuthError(UpdateFailed):
    """The simulator rejected the configured token."""


class HeatingSimCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Poll the simulator and translate entity writes into API calls."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        # Options may be an empty string after the options flow, so fall back
        # whenever the value is falsy rather than only when the key is absent.
        self.url = str(entry.options.get(CONF_URL) or entry.data[CONF_URL]).rstrip("/")
        self.token = str(entry.options.get(CONF_TOKEN) or entry.data.get(CONF_TOKEN, ""))
        self.manifest: dict[str, Any] = {}
        self.scenarios: list[dict[str, Any]] = []

        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(
                seconds=int(
                    entry.options.get(CONF_SCAN_INTERVAL)
                    or entry.data.get(CONF_SCAN_INTERVAL, 2)
                )
            ),
        )

    # ------------------------------------------------------------------ headers
    @property
    def headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _api(self, path: str) -> str:
        """Build a simulator URL from ``/state``, ``/api/v1/state`` or a full URL."""
        if path.startswith("http://") or path.startswith("https://"):
            return path
        if not path.startswith("/"):
            path = "/" + path
        return f"{self.url}{path}"

    # ------------------------------------------------------------------ polling
    async def _async_update_data(self) -> dict[str, Any]:
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(self._api("/api/v1/state"), headers=self.headers) as response:
                self._raise_for_auth(response)
                response.raise_for_status()
                state = await response.json()
            async with session.get(self._api("/api/v1/manifest"), headers=self.headers) as response:
                self._raise_for_auth(response)
                response.raise_for_status()
                self.manifest = await response.json()
            async with session.get(self._api("/api/v1/scenarios"), headers=self.headers) as response:
                if response.status == 200:
                    payload = await response.json()
                    self.scenarios = payload.get("scenarios", [])
                elif response.status == 401:
                    self._raise_for_auth(response)
        except (SimulatorAuthError, SimulatorUnavailable):
            raise
        except ClientResponseError as err:
            raise SimulatorUnavailable(f"simulator returned {err.status}") from err
        except (ClientError, TimeoutError) as err:
            raise SimulatorUnavailable(f"simulator unreachable: {err}") from err
        except Exception as err:  # noqa: BLE001
            raise SimulatorUnavailable(f"unexpected simulator response: {err}") from err
        return state

    @staticmethod
    def _raise_for_auth(response: Any) -> None:
        if response.status == 401:
            raise SimulatorAuthError(
                "the simulator rejected the API token; re-run `make provision` "
                "or update the token in the integration options"
            )

    # ------------------------------------------------------------------- writes
    async def async_call(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
    ) -> Any:
        """Call a simulator API endpoint and refresh state."""
        session = async_get_clientsession(self.hass)
        headers = self.headers
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            async with session.request(
                method.upper(), self._api(path), headers=headers, json=body
            ) as response:
                self._raise_for_auth(response)
                response.raise_for_status()
                if response.content_type == "application/json":
                    result = await response.json()
                else:
                    result = await response.text()
        except (ClientResponseError, ClientError, TimeoutError) as err:
            raise SimulatorUnavailable(f"simulator command failed: {err}") from err
        await self.async_request_refresh()
        return result

    async def async_write(self, entry: dict[str, Any], value: Any) -> None:
        """Write a value using the manifest write descriptor."""
        write = entry.get("write") or {}
        if not write:
            raise ValueError(f"{entry.get('key')} is not writable")
        method = write.get("method", "PATCH")
        path = write["path"]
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

"""Config flow for the heating simulator bridge."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, OptionsFlow
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_PREFIX,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    CONF_URL,
    DEFAULT_PREFIX,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_URL,
    DOMAIN,
)


class HeatingSimConfigFlow(ConfigFlow, domain=DOMAIN):
    """Configure the simulator bridge."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            url = str(user_input[CONF_URL]).rstrip("/")
            self._async_abort_entries_match({CONF_URL: url})
            if await self._async_validate(url, str(user_input.get(CONF_TOKEN, ""))):
                await self.async_set_unique_id(url)
                self._abort_if_unique_id_configured()
                data = dict(user_input)
                data[CONF_URL] = url
                return self.async_create_entry(
                    title=f"Heating simulator ({url})",
                    data=data,
                )
            errors["base"] = "cannot_connect"

        schema = vol.Schema(
            {
                vol.Required(CONF_URL, default=DEFAULT_URL): str,
                vol.Optional(CONF_TOKEN, default=""): str,
                vol.Optional(CONF_PREFIX, default=DEFAULT_PREFIX): str,
                vol.Optional(CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=60)
                ),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def _async_validate(self, url: str, token: str) -> bool:
        session = async_get_clientsession(self.hass)
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            async with session.get(f"{url}/api/v1/health", headers=headers, timeout=10) as response:
                return response.status == 200
        except Exception:  # noqa: BLE001
            return False

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        del config_entry
        return HeatingSimOptionsFlow()


class HeatingSimOptionsFlow(OptionsFlow):
    """Options for polling interval and token."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_SCAN_INTERVAL,
                        default=self.config_entry.options.get(
                            CONF_SCAN_INTERVAL,
                            self.config_entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                        ),
                    ): vol.All(vol.Coerce(int), vol.Range(min=1, max=60)),
                    vol.Optional(
                        CONF_TOKEN,
                        default=self.config_entry.options.get(
                            CONF_TOKEN, self.config_entry.data.get(CONF_TOKEN, "")
                        ),
                    ): str,
                }
            ),
        )

"""Config flow for the heating simulator bridge."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, OptionsFlow
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult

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
from .health import TOKEN_HINT, async_check_simulator


class HeatingSimConfigFlow(ConfigFlow, domain=DOMAIN):
    """Configure the simulator bridge."""

    VERSION = 1

    def __init__(self) -> None:
        self._check_error: str | None = None
        self._check_hint: str | None = None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            url = str(user_input[CONF_URL]).rstrip("/")
            token = str(user_input.get(CONF_TOKEN, ""))
            self._async_abort_entries_match({CONF_URL: url})
            ok, _version, reason = await async_check_simulator(self.hass, url, token)
            if ok:
                await self.async_set_unique_id(url)
                self._abort_if_unique_id_configured()
                data = dict(user_input)
                data[CONF_URL] = url
                return self.async_create_entry(title=f"Heating simulator ({url})", data=data)
            self._check_error = reason
            self._check_hint = TOKEN_HINT if reason == "unauthorized" else None
            errors["base"] = "invalid_auth" if reason == "unauthorized" else "cannot_connect"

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
        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            errors=errors,
            description_placeholders={"hint": self._check_hint or ""},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return HeatingSimOptionsFlow()


class HeatingSimOptionsFlow(OptionsFlow):
    """Update the token or polling interval without reinstalling."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        entry = self.config_entry
        errors: dict[str, str] = {}
        if user_input is not None:
            url = str(user_input.get(CONF_URL, entry.data[CONF_URL])).rstrip("/")
            token = str(user_input.get(CONF_TOKEN, entry.data.get(CONF_TOKEN, "")))
            ok, _version, reason = await async_check_simulator(self.hass, url, token)
            if not ok:
                errors["base"] = "invalid_auth" if reason == "unauthorized" else "cannot_connect"
            else:
                options = dict(entry.options)
                if url != entry.data[CONF_URL]:
                    # The URL is part of the entry identity, not an option.
                    self.hass.config_entries.async_update_entry(
                        entry, data={**entry.data, CONF_URL: url, CONF_TOKEN: token}
                    )
                else:
                    options[CONF_TOKEN] = token
                options[CONF_SCAN_INTERVAL] = user_input.get(CONF_SCAN_INTERVAL)
                return self.async_create_entry(title="", data=options)

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_URL,
                        default=self.config_entry.options.get(
                            CONF_URL, self.config_entry.data.get(CONF_URL, DEFAULT_URL)
                        ),
                    ): str,
                    vol.Optional(
                        CONF_TOKEN,
                        default=self.config_entry.options.get(
                            CONF_TOKEN, self.config_entry.data.get(CONF_TOKEN, "")
                        ),
                    ): str,
                    vol.Optional(
                        CONF_SCAN_INTERVAL,
                        default=self.config_entry.options.get(
                            CONF_SCAN_INTERVAL,
                            self.config_entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                        ),
                    ): vol.All(vol.Coerce(int), vol.Range(min=1, max=60)),
                }
            ),
            errors=errors,
            description_placeholders={"hint": TOKEN_HINT if errors else ""},
        )

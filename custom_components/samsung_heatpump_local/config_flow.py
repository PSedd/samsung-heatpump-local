"""Config flow: ask for the unit's address, mint a certificate, check that the unit answers."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_NAME

from .client import Unit, UnitUnavailable, mint_certificate
from .const import CONF_CERT, CONF_KEY, DOMAIN

SCHEMA = vol.Schema({vol.Required(CONF_HOST): str, vol.Optional(CONF_NAME, default="Heat pump"): str})


def _probe(host: str, cert: str, key: str) -> tuple[dict, str | None]:
    unit = Unit(host, cert, key)
    try:
        return unit.read(), unit.device_id()
    finally:
        unit.close()


class HeatPumpConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            cert, key = await self.hass.async_add_executor_job(mint_certificate)
            try:
                state, device_id = await self.hass.async_add_executor_job(_probe, host, cert, key)
            except UnitUnavailable:
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(device_id or host)
                self._abort_if_unique_id_configured(updates={CONF_HOST: host})
                return self.async_create_entry(
                    title=user_input[CONF_NAME],
                    data={CONF_HOST: host, CONF_CERT: cert, CONF_KEY: key, "model": state.get("model")},
                )
        return self.async_show_form(step_id="user", data_schema=SCHEMA, errors=errors)

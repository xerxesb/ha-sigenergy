from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import SigenApi, SigenAuthError

DOMAIN = "sigenergy"
DEFAULT_BASE = "https://api-aus.sigencloud.com"


async def _validate(hass, data: dict[str, Any]) -> str | None:
    api = SigenApi(async_get_clientsession(hass), data["base"], data["token"], data["station_id"],
                   refresh_token=data.get("refresh_token") or None, verify=data.get("verify", True))
    try:
        flow = await api.energy_flow(attempts=1)
    except SigenAuthError:
        return "invalid_auth"
    except Exception:  # noqa: BLE001
        return "cannot_connect"
    if not flow:
        return "cannot_connect"
    # keep any token the validation refreshed
    data["token"], data["refresh_token"] = api.token, api.refresh_token or ""
    return None


class SigenergyFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors: dict[str, str] = {}
        if user_input is not None:
            await self.async_set_unique_id(str(user_input["station_id"]))
            self._abort_if_unique_id_configured()
            err = await _validate(self.hass, user_input)
            if err is None:
                return self.async_create_entry(title="Sigenergy", data=user_input)
            errors["base"] = err
        schema = vol.Schema({
            vol.Required("base", default=DEFAULT_BASE): str,
            vol.Required("token"): str,
            vol.Optional("refresh_token", default=""): str,
            vol.Required("station_id"): str,
            vol.Optional("verify", default=True): bool,
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**entry.data, **user_input}
            err = await _validate(self.hass, data)
            if err is None:
                return self.async_update_reload_and_abort(entry, data=data)
            errors["base"] = err
        schema = vol.Schema({
            vol.Required("token"): str,
            vol.Optional("refresh_token", default=""): str,
        })
        return self.async_show_form(step_id="reauth_confirm", data_schema=schema, errors=errors)

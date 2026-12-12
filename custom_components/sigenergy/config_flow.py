from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import SigenApi, SigenAuthError

_LOGGER = logging.getLogger(__name__)

DOMAIN = "sigenergy"
DEFAULT_BASE = "https://api-aus.sigencloud.com"
PASSWORD = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD))


async def _validate(hass, data: dict[str, Any], detail: dict[str, str]) -> str | None:
    """Log in with the mySigen account, then read the station once."""
    data["username"] = str(data.get("username") or "").strip()
    data["station_id"] = str(data["station_id"]).strip()
    api = SigenApi(async_get_clientsession(hass), data.get("base", DEFAULT_BASE), "", data["station_id"],
                   verify=data.get("verify", True), sg_session=data.get("sg_session") or None,
                   username=data["username"], password=data.get("password"))
    if not await api.login():
        detail["error"] = "mySigen rejected the email or password (see the Home Assistant log for the reply)"
        return "invalid_auth"
    try:
        flow = await api.energy_flow(attempts=1)
    except SigenAuthError as err:
        detail["error"] = f"logged in, but the station refused the token: {err}"
        return "invalid_auth"
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Sigenergy setup: energy flow request failed: %r", err)
        detail["error"] = f"{type(err).__name__}: {err}"[:300]
        return "cannot_connect"
    if not flow:
        detail["error"] = "logged in, but no data came back for this station ID"
        return "cannot_connect"
    data["token"], data["refresh_token"], data["sg_session"] = api.token, api.refresh_token or "", api.sg_session
    return None


class SigenergyFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors: dict[str, str] = {}
        detail: dict[str, str] = {"error": ""}
        if user_input is not None:
            await self.async_set_unique_id(str(user_input["station_id"]).strip())
            self._abort_if_unique_id_configured()
            err = await _validate(self.hass, user_input, detail)
            if err is None:
                return self.async_create_entry(title="Sigenergy", data=user_input)
            errors["base"] = err
        schema = vol.Schema({
            vol.Required("username"): str,
            vol.Required("password"): PASSWORD,
            vol.Required("station_id"): str,
            vol.Optional("base", default=DEFAULT_BASE): str,
            vol.Optional("verify", default=True): bool,
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors,
                                    description_placeholders=detail)

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reconfigure(self, user_input=None):
        return await self.async_step_reauth_confirm(user_input)

    async def async_step_reauth_confirm(self, user_input=None):
        entry = self._get_reauth_entry() if self.source == config_entries.SOURCE_REAUTH else self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        detail: dict[str, str] = {"error": ""}
        if user_input is not None:
            data = {**entry.data, **user_input}
            err = await _validate(self.hass, data, detail)
            if err is None:
                return self.async_update_reload_and_abort(entry, data=data)
            errors["base"] = err
        schema = vol.Schema({
            vol.Required("username", default=entry.data.get("username", "")): str,
            vol.Required("password"): PASSWORD,
        })
        return self.async_show_form(step_id="reauth_confirm", data_schema=schema, errors=errors,
                                    description_placeholders=detail)

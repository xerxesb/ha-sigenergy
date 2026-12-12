from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.helpers.aiohttp_client import async_get_clientsession

import logging

from .api import SigenApi, SigenAuthError, clean_token

_LOGGER = logging.getLogger(__name__)

DOMAIN = "sigenergy"
DEFAULT_BASE = "https://api-aus.sigencloud.com"


async def _validate(hass, data: dict[str, Any], detail: dict[str, str]) -> str | None:
    data["token"] = clean_token(data["token"])
    data["station_id"] = str(data["station_id"]).strip()
    data["sg_session"] = str(data.get("sg_session") or "").strip()
    api = SigenApi(async_get_clientsession(hass), data["base"], data["token"], data["station_id"],
                   refresh_token=data.get("refresh_token") or None, verify=data.get("verify", True),
                   sg_session=data.get("sg_session"))
    try:
        flow = await api.energy_flow(attempts=1)
    except SigenAuthError as err:
        _LOGGER.warning("Sigenergy setup: token rejected: %s", err)
        detail["error"] = str(err)
        return "invalid_auth"
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Sigenergy setup: energy flow request failed: %r", err)
        detail["error"] = f"{type(err).__name__}: {err}"[:300]
        return "cannot_connect"
    if not flow:
        _LOGGER.warning("Sigenergy setup: energy flow returned no data")
        detail["error"] = "API answered but returned no data for this station ID"
        return "cannot_connect"
    # keep any token the validation refreshed
    data["token"], data["refresh_token"] = api.token, api.refresh_token or ""
    data["sg_session"] = data.get("sg_session") or api.sg_session
    return None


class SigenergyFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors: dict[str, str] = {}
        detail: dict[str, str] = {"error": ""}
        if user_input is not None:
            await self.async_set_unique_id(str(user_input["station_id"]))
            self._abort_if_unique_id_configured()
            err = await _validate(self.hass, user_input, detail)
            if err is None:
                return self.async_create_entry(title="Sigenergy", data=user_input)
            errors["base"] = err
        schema = vol.Schema({
            vol.Required("base", default=DEFAULT_BASE): str,
            vol.Required("token"): str,
            vol.Optional("refresh_token", default=""): str,
            vol.Optional("sg_session", default=""): str,
            vol.Required("station_id"): str,
            vol.Optional("verify", default=True): bool,
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors,
                                    description_placeholders=detail)

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        detail: dict[str, str] = {"error": ""}
        if user_input is not None:
            data = {**entry.data, **user_input}
            err = await _validate(self.hass, data, detail)
            if err is None:
                return self.async_update_reload_and_abort(entry, data=data)
            errors["base"] = err
        schema = vol.Schema({
            vol.Required("token"): str,
            vol.Optional("refresh_token", default=""): str,
            vol.Optional("sg_session", default=entry.data.get("sg_session", "")): str,
        })
        return self.async_show_form(step_id="reauth_confirm", data_schema=schema, errors=errors,
                                    description_placeholders=detail)

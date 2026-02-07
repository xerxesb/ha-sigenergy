from __future__ import annotations

from homeassistant import config_entries
import voluptuous as vol

from . import DOMAIN

class SigenergyFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="Sigenergy", data=user_input)
        schema = vol.Schema({
            vol.Required("base", default="https://api-aus.sigencloud.com"): str,
            vol.Required("token"): str,
            vol.Required("station_id"): str,
            vol.Optional("verify", default=False): bool,
        })
        return self.async_show_form(step_id="user", data_schema=schema)

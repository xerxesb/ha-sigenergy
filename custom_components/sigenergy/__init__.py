from __future__ import annotations

import logging
from datetime import timedelta

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import DURATIONS, MODE_CODES, SigenApi, SigenApiError, SigenAuthError

DOMAIN = "sigenergy"
PLATFORMS = ["sensor"]
SCAN_INTERVAL = timedelta(seconds=30)
_LOGGER = logging.getLogger(__name__)

SET_MODE_SCHEMA = vol.Schema({
    vol.Required("mode"): vol.In(list(MODE_CODES)),
    vol.Optional("duration", default=30): vol.All(vol.Coerce(int), vol.In(DURATIONS)),
    vol.Optional("power"): vol.All(vol.Coerce(float), vol.Range(min=0.5, max=16)),
})


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    data = entry.data

    def _save_tokens(token: str, refresh: str | None) -> None:
        hass.config_entries.async_update_entry(entry, data={**entry.data, "token": token, "refresh_token": refresh or "",
                                                                  "sg_session": api.sg_session})

    api = SigenApi(async_get_clientsession(hass), data.get("base", "https://api-aus.sigencloud.com"), data.get("token", ""), data["station_id"],
                   refresh_token=data.get("refresh_token") or None, verify=data.get("verify", True),
                   on_tokens=_save_tokens, sg_session=data.get("sg_session"),
                   username=data.get("username"), password=data.get("password"))

    async def _update() -> dict:
        try:
            return await api.energy_flow()
        except SigenAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except Exception as err:  # noqa: BLE001 - surface any cloud failure as unavailable
            raise UpdateFailed(str(err)) from err

    coordinator = DataUpdateCoordinator(hass, _LOGGER, name=DOMAIN, update_method=_update,
                                        update_interval=SCAN_INTERVAL, config_entry=entry)
    await coordinator.async_config_entry_first_refresh()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {"api": api, "coordinator": coordinator}
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def handle_set_mode(call: ServiceCall) -> dict:
        mode = call.data["mode"]
        try:
            resp = await api.set_mode(mode, call.data.get("duration", 30), call.data.get("power"))
        except SigenAuthError as err:
            entry.async_start_reauth(hass)
            raise HomeAssistantError(f"Sigenergy login expired: {err}") from err
        except (SigenApiError, ValueError) as err:
            raise HomeAssistantError(f"Sigenergy set_mode failed: {err}") from err
        _LOGGER.info("Sigenergy mode %s applied: %s", mode, resp)
        await coordinator.async_request_refresh()
        return {"code": resp.get("code"), "msg": resp.get("msg")}

    if not hass.services.has_service(DOMAIN, "set_mode"):
        hass.services.async_register(DOMAIN, "set_mode", handle_set_mode, schema=SET_MODE_SCHEMA,
                                     supports_response=SupportsResponse.OPTIONAL)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    hass.data[DOMAIN].pop(entry.entry_id, None)
    if not hass.data[DOMAIN]:
        hass.services.async_remove(DOMAIN, "set_mode")
    return ok

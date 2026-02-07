from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

DOMAIN = "sigenergy"
PLATFORMS = ["sensor"]
_LOGGER = logging.getLogger(__name__)


class SigenClient:
    def __init__(self, base: str, token: str, station_id: str, verify: bool):
        import requests
        self.base = base
        self.token = token
        self.station_id = station_id
        self.verify = verify
        self.session = requests.Session()

    def _auth_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"bearer {self.token}",
            "Content-Type": "application/json; charset=utf-8",
        }

    def energyflow(self) -> dict:
        url = f"{self.base}/device/energy-flow/instant?stationId={self.station_id}"
        r = self.session.get(url, headers=self._auth_headers(), timeout=10, verify=self.verify)
        r.raise_for_status()
        return r.json()

    def set_mode(self, mode_code: str, duration: str, power_limitation: str = "") -> dict:
        body = {
            "enable": mode_code != "",
            "stationId": int(self.station_id),
            "mode": mode_code,
            "duration": duration,
            "powerLimitation": power_limitation,
        }
        url = f"{self.base}/device/energy-profile/instant/manunal"
        r = self.session.put(url, headers=self._auth_headers(), json=body, timeout=10, verify=self.verify)
        r.raise_for_status()
        return r.json()


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    data = entry.data
    client = SigenClient(data["base"], data["token"], data["station_id"], data.get("verify", False))

    async def _async_update() -> dict:
        return await hass.async_add_executor_job(client.energyflow)

    coordinator = DataUpdateCoordinator(
        hass,
        _LOGGER,
        name=DOMAIN,
        update_method=_async_update,
        update_interval=timedelta(seconds=15),
    )
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "client": client,
        "coordinator": coordinator,
    }

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def handle_service(call):
        mode = call.data.get("mode")
        duration = str(call.data.get("duration", 30))
        power = call.data.get("power")
        code_map = {"charge": "0", "discharge": "1", "hold": "2", "self_consume": "3", "stop": ""}
        code = code_map.get(mode, "")
        power_str = ""
        if mode in ("charge", "discharge") and power is not None:
            power_str = str(int(round(float(power))))
        resp = await hass.async_add_executor_job(client.set_mode, code, duration, power_str)
        _LOGGER.info("sigenergy service %s applied: %s", mode, resp)

    hass.services.async_register(DOMAIN, "set_mode", handle_service)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    hass.data[DOMAIN].pop(entry.entry_id, None)
    return unload_ok

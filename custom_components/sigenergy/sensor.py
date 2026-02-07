from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import DOMAIN

SENSORS = [
    ("pv_power", "PV Power", "kW"),
    ("grid_export", "Grid Export", "kW"),
    ("grid_import", "Grid Import", "kW"),
    ("load", "Load", "kW"),
    ("battery_soc", "Battery SOC", "%"),
]

async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities):
    data = hass.data[DOMAIN][entry.entry_id]
    coord = data["coordinator"]
    ents = [SigenergySensor(coord, key, name, unit) for key, name, unit in SENSORS]
    async_add_entities(ents)

class SigenergySensor(CoordinatorEntity, SensorEntity):
    def __init__(self, coordinator, key: str, name: str, unit: str):
        super().__init__(coordinator)
        self._attr_name = name
        self._attr_unique_id = f"sigenergy_{key}"
        self._key = key
        self._unit = unit

    @property
    def native_unit_of_measurement(self):
        return self._unit

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        ef = data.get("data") or {}
        return ef.get(self._key)

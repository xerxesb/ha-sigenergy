from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import DOMAIN


def _num(d: dict, key: str) -> float | None:
    v = d.get(key)
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _grid_export(d: dict) -> float | None:
    v = _num(d, "buySellPower")  # positive = selling to the grid
    return None if v is None else max(v, 0.0)


def _grid_import(d: dict) -> float | None:
    v = _num(d, "buySellPower")
    return None if v is None else max(-v, 0.0)


@dataclass(frozen=True, kw_only=True)
class SigenSensorDescription(SensorEntityDescription):
    value: Callable[[dict], Any]


POWER = dict(device_class=SensorDeviceClass.POWER, native_unit_of_measurement=UnitOfPower.KILO_WATT,
             state_class=SensorStateClass.MEASUREMENT)

SENSORS: tuple[SigenSensorDescription, ...] = (
    SigenSensorDescription(key="battery_soc", name="Battery SOC", device_class=SensorDeviceClass.BATTERY,
                           native_unit_of_measurement=PERCENTAGE, state_class=SensorStateClass.MEASUREMENT,
                           value=lambda d: _num(d, "batterySoc")),
    SigenSensorDescription(key="battery_power", name="Battery power", **POWER,
                           value=lambda d: _num(d, "batteryPower")),
    SigenSensorDescription(key="pv_power", name="PV power", **POWER, value=lambda d: _num(d, "pvPower")),
    SigenSensorDescription(key="load", name="Load", **POWER, value=lambda d: _num(d, "loadPower")),
    SigenSensorDescription(key="grid_power", name="Grid power (export +)", **POWER,
                           value=lambda d: _num(d, "buySellPower")),
    SigenSensorDescription(key="grid_export", name="Grid export", **POWER, value=_grid_export),
    SigenSensorDescription(key="grid_import", name="Grid import", **POWER, value=_grid_import),
    SigenSensorDescription(key="ev_power", name="EV power", **POWER, value=lambda d: _num(d, "evPower")),
    SigenSensorDescription(key="pv_today", name="PV energy today", device_class=SensorDeviceClass.ENERGY,
                           native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
                           state_class=SensorStateClass.TOTAL_INCREASING, value=lambda d: _num(d, "pvDayNrg")),
)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities) -> None:
    coord = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    async_add_entities(SigenergySensor(coord, entry, desc) for desc in SENSORS)


class SigenergySensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True
    entity_description: SigenSensorDescription

    def __init__(self, coordinator, entry: ConfigEntry, desc: SigenSensorDescription) -> None:
        super().__init__(coordinator)
        self.entity_description = desc
        # keep v0.1 unique ids so existing entities carry over
        self._attr_unique_id = f"sigenergy_{desc.key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, str(entry.data["station_id"]))},
                                            name="Sigenergy", manufacturer="Sigenergy")

    @property
    def native_value(self):
        return self.entity_description.value(self.coordinator.data or {})

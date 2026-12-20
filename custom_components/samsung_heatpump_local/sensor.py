"""Humidity and filter sensors."""
from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import HeatPumpConfigEntry, HeatPumpCoordinator
from .entity import HeatPumpEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: HeatPumpConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    co = entry.runtime_data
    async_add_entities([HumiditySensor(co), FilterSensor(co)])


class _Percent(HeatPumpEntity, SensorEntity):
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _field: str

    def __init__(self, coordinator: HeatPumpCoordinator) -> None:
        super().__init__(coordinator, self._field)

    @property
    def native_value(self) -> int | None:
        return self.coordinator.data.get(self._field)


class HumiditySensor(_Percent):
    _field = "humidity"
    _attr_device_class = SensorDeviceClass.HUMIDITY


class FilterSensor(_Percent):
    _field = "filter_usage"
    _attr_translation_key = "filter_usage"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

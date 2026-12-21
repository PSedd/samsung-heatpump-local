"""Display light switch."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import HeatPumpConfigEntry, HeatPumpCoordinator
from .entity import HeatPumpEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: HeatPumpConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    if coordinator.data.get("display_light") is not None:
        async_add_entities([DisplayLightSwitch(coordinator)])


class DisplayLightSwitch(HeatPumpEntity, SwitchEntity):
    """The light and temperature display on the front of the indoor unit."""

    _attr_translation_key = "display_light"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: HeatPumpCoordinator) -> None:
        super().__init__(coordinator, "display_light")

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.data.get("display_light")

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_command(self.coordinator.unit.set_display_light, True, display_light=True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_command(self.coordinator.unit.set_display_light, False, display_light=False)

"""Climate entity."""
from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    FAN_AUTO, FAN_HIGH, FAN_LOW, FAN_MEDIUM,
    SWING_BOTH, SWING_HORIZONTAL, SWING_OFF, SWING_VERTICAL,
    ClimateEntity, ClimateEntityFeature, HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import HeatPumpConfigEntry
from .entity import HeatPumpEntity

MODES = {"Heat": HVACMode.HEAT, "Cool": HVACMode.COOL, "Dry": HVACMode.DRY, "Wind": HVACMode.FAN_ONLY, "Auto": HVACMode.AUTO}
FANS = {"0": FAN_AUTO, "1": FAN_LOW, "2": FAN_MEDIUM, "3": FAN_HIGH, "4": "turbo"}
SWINGS = {"Fix": SWING_OFF, "All": SWING_BOTH, "Up_And_Low": SWING_VERTICAL, "Left_And_Right": SWING_HORIZONTAL}


def _key(mapping: dict, value) -> str | None:
    return next((k for k, v in mapping.items() if v == value), None)


async def async_setup_entry(
    hass: HomeAssistant, entry: HeatPumpConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([HeatPumpClimate(entry.runtime_data)])


class HeatPumpClimate(HeatPumpEntity, ClimateEntity):
    _attr_name = None
    _attr_target_temperature_step = 1
    _attr_fan_modes = list(FANS.values())
    _attr_swing_modes = list(SWINGS.values())
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.FAN_MODE
        | ClimateEntityFeature.SWING_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )

    @property
    def _d(self) -> dict:
        return self.coordinator.data

    @property
    def native_temperature_unit(self) -> str:
        return UnitOfTemperature.CELSIUS if self._d.get("units") == "C" else UnitOfTemperature.FAHRENHEIT

    @property
    def hvac_modes(self) -> list[HVACMode]:
        return [HVACMode.OFF, *(MODES[m] for m in self._d.get("supported_modes", []) if m in MODES)]

    @property
    def hvac_mode(self) -> HVACMode | None:
        if not self._d.get("power"):
            return HVACMode.OFF
        return MODES.get(self._d.get("mode"))

    @property
    def native_target_temperature(self) -> float | None:
        return self._d.get("target")

    @property
    def native_current_temperature(self) -> float | None:
        return self._d.get("current")

    @property
    def min_temp(self) -> float:
        return self._d.get("range", [47, 86])[0]

    @property
    def max_temp(self) -> float:
        return self._d.get("range", [47, 86])[1]

    @property
    def fan_mode(self) -> str | None:
        return FANS.get(self._d.get("fan"))

    @property
    def swing_mode(self) -> str | None:
        return SWINGS.get(self._d.get("swing"))

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        unit, co = self.coordinator.unit, self.coordinator
        if hvac_mode == HVACMode.OFF:
            await co.async_command(unit.set_power, False, power=False)
            return
        device_mode = _key(MODES, hvac_mode)
        if device_mode is None:
            return
        if self._d.get("mode") != device_mode:
            await self.hass.async_add_executor_job(unit.set_mode, device_mode)
        if self._d.get("power"):
            await co.async_command(lambda: True, mode=device_mode)
        else:
            await co.async_command(unit.set_power, True, power=True, mode=device_mode)

    async def async_turn_on(self) -> None:
        await self.coordinator.async_command(self.coordinator.unit.set_power, True, power=True)

    async def async_turn_off(self) -> None:
        await self.coordinator.async_command(self.coordinator.unit.set_power, False, power=False)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        if (mode := kwargs.get("hvac_mode")) is not None:
            await self.async_set_hvac_mode(mode)
        if (temperature := kwargs.get(ATTR_TEMPERATURE)) is not None:
            target = float(int(round(temperature)))
            await self.coordinator.async_command(self.coordinator.unit.set_target, target, target=target)

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        if (code := _key(FANS, fan_mode)) is not None:
            await self.coordinator.async_command(self.coordinator.unit.set_fan, code, fan=code)

    async def async_set_swing_mode(self, swing_mode: str) -> None:
        if (code := _key(SWINGS, swing_mode)) is not None:
            await self.coordinator.async_command(self.coordinator.unit.set_swing, code, swing=code)

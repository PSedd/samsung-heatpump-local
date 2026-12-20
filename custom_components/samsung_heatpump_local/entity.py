"""Shared entity base."""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import HeatPumpCoordinator


class HeatPumpEntity(CoordinatorEntity[HeatPumpCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: HeatPumpCoordinator, key: str | None = None) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        uid = entry.unique_id or entry.entry_id
        self._attr_unique_id = f"{uid}_{key}" if key else uid
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, uid)},
            name=entry.title,
            manufacturer="Samsung",
            model=coordinator.data.get("model"),
            sw_version=coordinator.data.get("software"),
        )

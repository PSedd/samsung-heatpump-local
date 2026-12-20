"""Diagnostics download: what the unit reported, with identifying values removed."""
from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntry
from homeassistant.loader import async_get_integration

from .const import DOMAIN
from .coordinator import HeatPumpConfigEntry

# Substrings of field names whose values identify a unit or a household.
SECRET = ("serialNum", "otnDUID", "deviceId", "triggeredTime", "blob")
REDACTED = "**REDACTED**"


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: REDACTED if v and any(s in str(k) for s in SECRET) else _redact(v) for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact(v) for v in value]
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    return value


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: HeatPumpConfigEntry) -> dict[str, Any]:
    coordinator = entry.runtime_data
    integration = await async_get_integration(hass, DOMAIN)
    return {
        "integration_version": str(integration.version),
        "dtls_port": coordinator.unit.port,
        "last_update_success": coordinator.last_update_success,
        "session_counters": dict(coordinator.unit.stats),
        "parsed_state": coordinator.data,
        "device_resources": _redact(coordinator.unit.raw),
    }


async def async_get_device_diagnostics(
    hass: HomeAssistant, entry: HeatPumpConfigEntry, device: DeviceEntry
) -> dict[str, Any]:
    return await async_get_config_entry_diagnostics(hass, entry)

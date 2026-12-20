"""Polling coordinator for one unit."""
from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
import time

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import Unit, UnitUnavailable
from .const import CONF_CERT, CONF_KEY, DEFAULT_PORT, DOMAIN, GRACE_SECONDS, POLL_SECONDS, SETTLE_SECONDS

_LOGGER = logging.getLogger(__name__)

type HeatPumpConfigEntry = ConfigEntry[HeatPumpCoordinator]


class HeatPumpCoordinator(DataUpdateCoordinator[dict]):
    """Reads one unit's state on an interval and sends its commands."""

    config_entry: HeatPumpConfigEntry

    def __init__(self, hass: HomeAssistant, entry: HeatPumpConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.data[CONF_HOST]}",
            update_interval=timedelta(seconds=POLL_SECONDS),
        )
        self.unit = Unit(
            entry.data[CONF_HOST],
            entry.data[CONF_CERT],
            entry.data[CONF_KEY],
            entry.data.get(CONF_PORT, DEFAULT_PORT),
        )
        self._last_ok = 0.0

    async def _async_update_data(self) -> dict:
        try:
            data = await self.hass.async_add_executor_job(self.unit.read)
        except UnitUnavailable as err:
            age = time.monotonic() - self._last_ok
            if self.data is not None and age < GRACE_SECONDS:
                _LOGGER.debug("%s; keeping the state read %.0f s ago", err, age)
                return self.data
            raise UpdateFailed(str(err)) from err
        self._last_ok = time.monotonic()
        return data

    async def async_command(self, func, *args, **optimistic) -> None:
        """Send one write, show the expected result at once, then read back after a pause."""
        ok = await self.hass.async_add_executor_job(func, *args)
        if ok and self.data:
            self.async_set_updated_data({**self.data, **optimistic})
        await asyncio.sleep(SETTLE_SECONDS)
        await self.async_request_refresh()

    async def async_close(self) -> None:
        await self.hass.async_add_executor_job(self.unit.close)

"""Sensor platform for the GLaDOS memory integration (VM edition).

Polls the memory file from the Mac host over HTTP instead of reading a
local file, because this integration runs inside the HAOS VM.
"""

from __future__ import annotations

import asyncio
import logging

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory

from .const import DOMAIN, FETCH_TIMEOUT_S, MEMORY_URL

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities) -> None:
    """Set up the memory sensor (config-entry based)."""
    async_add_entities([GladosMemorySensor()], True)


class GladosMemorySensor(SensorEntity):
    """The GLaDOS assistant's long-term memory, live from memory.md."""

    _attr_name = "GLaDOS Memory"
    _attr_unique_id = "glados_memory"
    _attr_icon = "mdi:brain"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_should_poll = True
    _attr_native_unit_of_measurement = None

    def __init__(self) -> None:
        self._last_body: str | None = None
        self._attr_native_value = ""

    @property
    def available(self) -> bool:
        return True

    async def async_update(self) -> None:
        text = await self._fetch()
        if text is None:
            # Host unreachable: keep the last known value, don't flap.
            return
        if text == self._last_body:
            return
        self._last_body = text
        # Only the bullet lines are the memory; the header is documentation.
        bullets = [
            line.strip()
            for line in text.splitlines()
            if line.strip().startswith("- [")
        ]
        self._attr_native_value = "\n".join(bullets) if bullets else "(nothing yet)"
        # NOTE: no async_write_ha_state() here — HA 2026.11 runs the initial
        # update before the entity_id exists; the platform writes state for us.

    async def _fetch(self) -> str | None:
        import aiohttp

        try:
            timeout = aiohttp.ClientTimeout(total=FETCH_TIMEOUT_S)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(MEMORY_URL) as resp:
                    if resp.status != 200:
                        _LOGGER.warning("memory fetch HTTP %s", resp.status)
                        return None
                    return await resp.text()
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            _LOGGER.debug("memory fetch failed: %s", err)
            return None
        except Exception:  # noqa: BLE001
            _LOGGER.exception("memory fetch error")
            return None
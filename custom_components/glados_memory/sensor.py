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

from .const import DOMAIN, ENTRIES_URL, FETCH_TIMEOUT_S, MEMORY_URL

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities) -> None:
    """Set up the memory sensor (config-entry based)."""
    sensor = GladosMemorySensor()
    hass.data.setdefault(DOMAIN, {})["sensor"] = sensor
    async_add_entities([sensor], True)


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
        self._attr_extra_state_attributes: dict = {"entries": []}

    @property
    def extra_state_attributes(self) -> dict:
        """Expose parsed entries (index/category/text) for the dashboard card."""
        return self._attr_extra_state_attributes

    @property
    def available(self) -> bool:
        return True

    async def async_update(self) -> None:
        entries: list[dict] | None = None
        text = await self._fetch()
        if text is not None:
            # Only the bullet lines are the memory; the header is documentation.
            entries = []
            for line in text.splitlines():
                stripped = line.strip()
                if stripped.startswith("- ["):
                    category, _, rest = stripped[3:].partition("]")
                    entries.append(
                        {"category": category.strip(), "text": rest.strip()}
                    )
        else:
            # Markdown fetch failed; try the structured endpoint.
            entries = await self._fetch_entries()
        if entries is None:
            # Host unreachable: keep the last known value, don't flap.
            return

        new_attributes = [{"index": i, **e} for i, e in enumerate(entries)]
        if new_attributes == self._attr_extra_state_attributes.get("entries"):
            return
        self._attr_extra_state_attributes["entries"] = new_attributes
        bullets = [f"- [{e['category']}] {e['text']}" for e in entries]
        self._attr_native_value = "\n".join(bullets) if bullets else "(nothing yet)"
        # Only write directly once fully registered: HA 2026.11 runs the
        # initial update during platform add, before an entity_id exists
        # (async_write_ha_state would raise NoEntitySpecifiedError); in that
        # case the platform writes the state for us.
        if self.entity_id:
            self.async_write_ha_state()

    async def _fetch_entries(self) -> list[dict] | None:
        """Fetch structured entries from the memory server."""
        import aiohttp

        try:
            timeout = aiohttp.ClientTimeout(total=FETCH_TIMEOUT_S)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(ENTRIES_URL) as resp:
                    if resp.status != 200:
                        return None
                    data = await resp.json(content_type=None)
            return [
                {"category": e.get("category", "note"), "text": e.get("text", "")}
                for e in data
            ]
        except Exception:  # noqa: BLE001
            return None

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
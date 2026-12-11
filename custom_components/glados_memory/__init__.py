"""The GLaDOS memory integration (VM edition).

Exposes the GLaDOS voice assistant's long-term memory (memory.md on the
Mac host, fetched over HTTP) as ``sensor.glados_memory`` and ensures the
litellm conversation agent's prompt template renders that sensor, so
learned memory reaches every conversation turn live.

A config flow exists so the sensor gets a registered entity_id; the entry
is also created automatically at startup (no user interaction needed).
"""

from __future__ import annotations

import asyncio
import logging

from homeassistant.config_entries import SOURCE_SYSTEM, ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.typing import ConfigType

from .const import (
    DOMAIN,
    SERVICE_ADD,
    SERVICE_REFRESH,
    SERVICE_REMOVE,
    SERVICE_UPDATE,
)

_LOGGER = logging.getLogger(__name__)

PLATFORMS = ["sensor"]

AUTO_SETUP_UNIQUE_ID = "glados-memory"  # keep in sync with const.py


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the integration: ensure a config entry exists, then wire."""
    hass.async_create_task(_auto_setup_entry(hass))
    hass.async_create_task(_ensure_prompt_wiring(hass))
    await _async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


# --- memory editor services (used by the GLaDOS dashboard card) ----------------


async def _async_setup_services(hass: HomeAssistant) -> None:
    """Register add/remove/update/refresh services for the memory file."""

    async def _call_memory_server(action: str, **fields) -> list[dict]:
        """POST an action to the host memory server; return new entries."""
        import aiohttp

        from .const import ENTRIES_URL

        payload: dict = {"action": action}
        payload.update({k: v for k, v in fields.items() if v is not None})
        try:
            timeout = aiohttp.ClientTimeout(total=10)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(ENTRIES_URL, json=payload) as resp:
                    data = await resp.json(content_type=None)
        except Exception as err:  # noqa: BLE001
            raise HomeAssistantError(
                f"memory server unreachable: {err}"
            ) from err
        if resp.status != 200:
            raise HomeAssistantError(
                f"memory server error ({resp.status}): {data.get('error', '?')}"
            )
        return data.get("entries", [])

    async def _handle_add(call: ServiceCall) -> None:
        await _call_memory_server(
            "add", text=call.data.get("text"), category=call.data.get("category")
        )
        await _async_refresh_sensor(hass)

    async def _handle_remove(call: ServiceCall) -> None:
        await _call_memory_server("remove", index=call.data.get("index"))
        await _async_refresh_sensor(hass)

    async def _handle_update(call: ServiceCall) -> None:
        await _call_memory_server(
            "update",
            index=call.data.get("index"),
            text=call.data.get("text"),
            category=call.data.get("category"),
        )
        await _async_refresh_sensor(hass)

    async def _handle_refresh(call: ServiceCall) -> None:
        await _async_refresh_sensor(hass)

    hass.services.async_register(DOMAIN, SERVICE_ADD, _handle_add)
    hass.services.async_register(DOMAIN, SERVICE_REMOVE, _handle_remove)
    hass.services.async_register(DOMAIN, SERVICE_UPDATE, _handle_update)
    hass.services.async_register(DOMAIN, SERVICE_REFRESH, _handle_refresh)


async def _async_refresh_sensor(hass: HomeAssistant) -> None:
    """Re-run the sensor's update right after a write (best effort)."""
    sensor = hass.data.get(DOMAIN, {}).get("sensor")
    if sensor is not None:
        await sensor.async_update()


@callback
def _find_auto_entry(hass: HomeAssistant) -> ConfigEntry | None:
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.unique_id == AUTO_SETUP_UNIQUE_ID:
            return entry
    return None


async def _auto_setup_entry(hass: HomeAssistant) -> None:
    """Create the config entry on first start (idempotent)."""
    await asyncio.sleep(2)  # let config entries load first
    if _find_auto_entry(hass) is not None:
        return

    try:
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": SOURCE_SYSTEM},
            data={},
        )
        _LOGGER.info(
            "Auto-setup flow result: %s", result.get("type", "?")
        )
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Failed to auto-create GLaDOS memory config entry")


async def _ensure_prompt_wiring(hass: HomeAssistant) -> None:
    """Append the memory section to the litellm agent prompt if missing.

    Retries until the litellm integration is loaded, then patches every
    conversation subentry's prompt (idempotent, marked with MEMORY_MARKER).
    """
    from .const import MEMORY_MARKER, MEMORY_TEMPLATE

    for attempt in range(30):
        try:
            entries = hass.config_entries.async_entries("litellm")
        except Exception:  # noqa: BLE001
            entries = []
        patched = False
        for ce in entries:
            for sub in list(ce.subentries.values()):
                if sub.subentry_type != "conversation":
                    continue
                prompt = sub.data.get("prompt") or ""
                if MEMORY_MARKER in prompt:
                    continue
                new_prompt = prompt.rstrip() + "\n\n" + MEMORY_MARKER + MEMORY_TEMPLATE
                try:
                    hass.config_entries.async_update_subentry(
                        ce, sub, data={**sub.data, "prompt": new_prompt}
                    )
                    _LOGGER.info(
                        "Added GLaDOS memory section to litellm agent prompt (%s)",
                        ce.title,
                    )
                    patched = True
                except Exception:  # noqa: BLE001
                    _LOGGER.exception("Failed to patch litellm prompt")
        if patched or (entries and attempt > 5):
            return
        await asyncio.sleep(5)
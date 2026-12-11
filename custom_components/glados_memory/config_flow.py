"""Config flow for the GLaDOS memory integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import DOMAIN


class GladosMemoryFlowHandler(ConfigFlow, domain=DOMAIN):
    """Handler for the GLaDOS memory config flow."""

    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        return await self.async_step_init()

    async def async_step_system(self, user_input=None) -> ConfigFlowResult:
        return await self.async_step_init()

    async def async_step_init(self, user_input=None) -> ConfigFlowResult:
        from .const import AUTO_SETUP_UNIQUE_ID

        await self.async_set_unique_id(AUTO_SETUP_UNIQUE_ID)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title="GLaDOS Memory", data={})
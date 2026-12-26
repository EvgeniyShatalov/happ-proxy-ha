import logging

import aiohttp
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
import homeassistant.helpers.config_validation as cv

from .const import (
    CONF_ALLOWED_IPS,
    CONF_ALLOWED_USERS,
    CONF_API_ADMIN_ONLY,
    CONF_PANEL_ADMIN_ONLY,
    CONF_VM_URL,
    DEFAULT_API_ADMIN_ONLY,
    DEFAULT_PANEL_ADMIN_ONLY,
    DEFAULT_VM_URL,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


async def _test_connection(url: str) -> bool:
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{url.rstrip('/')}/health", timeout=aiohttp.ClientTimeout(total=5)
            ) as r:
                return r.status == 200
    except Exception:
        return False


class HappProxyConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}

        if user_input is not None:
            url = user_input[CONF_VM_URL].rstrip("/")
            if await _test_connection(url):
                await self.async_set_unique_id(DOMAIN)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title="Happ Proxy",
                    data={
                        CONF_VM_URL: url,
                        CONF_PANEL_ADMIN_ONLY: DEFAULT_PANEL_ADMIN_ONLY,
                        CONF_API_ADMIN_ONLY: DEFAULT_API_ADMIN_ONLY,
                        CONF_ALLOWED_IPS: [],
                        CONF_ALLOWED_USERS: [],
                    },
                )
            errors["base"] = "cannot_connect"

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Required(CONF_VM_URL, default=DEFAULT_VM_URL): cv.url,
            }),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return HappProxyOptionsFlow()


class HappProxyOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        errors = {}
        entry = self.config_entry
        cfg = {**entry.data, **entry.options}

        if user_input is not None:
            url = user_input[CONF_VM_URL].rstrip("/")
            if await _test_connection(url):
                data = {
                    CONF_VM_URL: url,
                    CONF_PANEL_ADMIN_ONLY: user_input[CONF_PANEL_ADMIN_ONLY],
                    CONF_API_ADMIN_ONLY: user_input[CONF_API_ADMIN_ONLY],
                    CONF_ALLOWED_IPS: user_input[CONF_ALLOWED_IPS],
                    CONF_ALLOWED_USERS: user_input[CONF_ALLOWED_USERS],
                }
                return self.async_create_entry(title="", data=data)
            errors["base"] = "cannot_connect"

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({
                vol.Required(CONF_VM_URL, default=cfg.get(CONF_VM_URL, DEFAULT_VM_URL)): cv.url,
                vol.Optional(
                    CONF_PANEL_ADMIN_ONLY,
                    default=cfg.get(CONF_PANEL_ADMIN_ONLY, DEFAULT_PANEL_ADMIN_ONLY),
                ): cv.boolean,
                vol.Optional(
                    CONF_API_ADMIN_ONLY,
                    default=cfg.get(CONF_API_ADMIN_ONLY, DEFAULT_API_ADMIN_ONLY),
                ): cv.boolean,
                vol.Optional(
                    CONF_ALLOWED_IPS,
                    default=cfg.get(CONF_ALLOWED_IPS, []),
                ): vol.All(cv.ensure_list, [str]),
                vol.Optional(
                    CONF_ALLOWED_USERS,
                    default=cfg.get(CONF_ALLOWED_USERS, []),
                ): vol.All(cv.ensure_list, [str]),
            }),
            errors=errors,
        )
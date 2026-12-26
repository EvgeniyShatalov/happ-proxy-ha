import logging

import aiohttp
import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import homeassistant.helpers.config_validation as cv

from .const import CONF_VM_URL, DEFAULT_VM_URL, DOMAIN

_LOGGER = logging.getLogger(__name__)

SERVICE_RESTART = "restart_service"
SERVICE_UPDATE = "update_subscription"
SERVICE_SWITCH = "switch_server"
SERVICE_NEXT = "next_valid"
SERVICE_BEST = "switch_best"
SERVICE_REFRESH = "refresh"

RESTART_SCHEMA = vol.Schema({vol.Optional("service", default="happ-proxy"): cv.string})
UPDATE_SCHEMA = vol.Schema({vol.Optional("name", default="imp"): cv.string})
SWITCH_SCHEMA = vol.Schema({vol.Required("index"): vol.Coerce(int)})
BEST_SCHEMA = vol.Schema({vol.Optional("force_ping", default=False): cv.boolean})


def _vm_url(hass: HomeAssistant) -> str:
    entries = hass.config_entries.async_entries(DOMAIN)
    if not entries:
        return DEFAULT_VM_URL.rstrip("/")
    cfg = {**entries[0].data, **entries[0].options}
    return (cfg.get(CONF_VM_URL) or DEFAULT_VM_URL).rstrip("/")


async def _post(hass: HomeAssistant, path: str, payload=None, timeout=30):
    session = async_get_clientsession(hass)
    url = f"{_vm_url(hass)}{path}"
    async with session.post(url, json=payload or {}, timeout=aiohttp.ClientTimeout(total=timeout)) as r:
        text = await r.text()
        return r.status, text


async def async_setup_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, SERVICE_RESTART):
        return

    async def handle_restart(call: ServiceCall):
        service = call.data.get("service", "happ-proxy")
        status, text = await _post(hass, f"/ui/api/restart-service?service={service}")
        _LOGGER.info("happ_proxy restart_service %s -> %s %s", service, status, text[:200])

    async def handle_update(call: ServiceCall):
        name = call.data.get("name", "imp")
        status, text = await _post(hass, "/ui/api/update-sub", {"name": name}, timeout=40)
        _LOGGER.info("happ_proxy update_subscription %s -> %s %s", name, status, text[:200])

    async def handle_switch(call: ServiceCall):
        idx = call.data["index"]
        status, text = await _post(hass, f"/ui/api/switch?index={idx}")
        _LOGGER.info("happ_proxy switch_server %s -> %s %s", idx, status, text[:200])

    async def handle_next(call: ServiceCall):
        status, text = await _post(hass, "/ui/api/next-valid")
        _LOGGER.info("happ_proxy next_valid -> %s %s", status, text[:200])

    async def handle_best(call: ServiceCall):
        force = bool(call.data.get("force_ping", False))
        force_q = "1" if force else "0"
        status, text = await _post(hass, f"/ui/api/switch-best?force={force_q}", timeout=60)
        _LOGGER.info("happ_proxy switch_best force=%s -> %s %s", force, status, text[:300])

    async def handle_refresh(call: ServiceCall):
        entries = hass.config_entries.async_entries(DOMAIN)
        for entry in entries:
            coord = hass.data.get(DOMAIN, {}).get(entry.entry_id)
            if coord:
                await coord.async_request_refresh()

    hass.services.async_register(DOMAIN, SERVICE_RESTART, handle_restart, schema=RESTART_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_UPDATE, handle_update, schema=UPDATE_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_SWITCH, handle_switch, schema=SWITCH_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_NEXT, handle_next)
    hass.services.async_register(DOMAIN, SERVICE_BEST, handle_best, schema=BEST_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_REFRESH, handle_refresh)
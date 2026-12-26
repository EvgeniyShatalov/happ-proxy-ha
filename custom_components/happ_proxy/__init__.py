import ipaddress
import logging
from pathlib import Path

from aiohttp import web

from homeassistant.components.frontend import async_register_built_in_panel, async_remove_panel
from homeassistant.components.http import HomeAssistantView
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    API_MAP,
    CONF_ALLOWED_IPS,
    CONF_ALLOWED_USERS,
    CONF_API_ADMIN_ONLY,
    CONF_PANEL_ADMIN_ONLY,
    CONF_VM_URL,
    DEFAULT_VM_URL,
    DOMAIN,
    PANEL_URL_PATH,
    STATIC_URL_PATH,
)
from .coordinator import HappProxyCoordinator
from .services import async_setup_services

_LOGGER = logging.getLogger(__name__)


def _ip_allowed(remote_ip: str, allowed: list) -> bool:
    if not allowed:
        return True
    if not remote_ip:
        return False
    try:
        addr = ipaddress.ip_address(remote_ip)
    except ValueError:
        return False
    for item in allowed:
        try:
            if "/" in item:
                if addr in ipaddress.ip_network(item, strict=False):
                    return True
            elif remote_ip == item:
                return True
        except ValueError:
            continue
    return False


def _user_allowed(user, cfg: dict) -> bool:
    if user is None:
        return False
    allowed = cfg.get(CONF_ALLOWED_USERS) or []
    if allowed:
        return user.name in allowed or user.id in allowed
    if cfg.get(CONF_API_ADMIN_ONLY, True):
        return bool(user.is_admin)
    return True


class HappProxyView(HomeAssistantView):
    url = "/api/happ_proxy/{path:.*}"
    name = "api:happ_proxy"
    requires_auth = True

    def __init__(self, hass: HomeAssistant):
        self.hass = hass

    def _cfg(self) -> dict:
        entries = self.hass.config_entries.async_entries(DOMAIN)
        if not entries:
            return {}
        entry = entries[0]
        return {**entry.data, **entry.options}

    def _check_access(self, request):
        cfg = self._cfg()
        remote_ip = request.remote or ""
        try:
            real_ip = self.hass.http.get_real_ip(request) or remote_ip
        except Exception:
            real_ip = remote_ip

        if not _ip_allowed(real_ip, cfg.get(CONF_ALLOWED_IPS) or []):
            _LOGGER.warning("happ_proxy: deny ip=%s (real=%s)", remote_ip, real_ip)
            return web.json_response({"error": "ip not allowed"}, status=403)

        user = request.get("hass_user")
        if not _user_allowed(user, cfg):
            _LOGGER.warning(
                "happ_proxy: deny user=%s admin=%s",
                getattr(user, "name", None),
                getattr(user, "is_admin", None),
            )
            return web.json_response({"error": "user not allowed"}, status=403)
        return None

    async def _proxy(self, request, path):
        denied = self._check_access(request)
        if denied is not None:
            return denied

        target = API_MAP.get(path)
        if not target:
            return web.json_response({"error": "not found"}, status=404)

        vm_url = (self._cfg().get(CONF_VM_URL) or DEFAULT_VM_URL).rstrip("/")
        url = f"{vm_url}{target}"
        if request.query_string:
            url += "?" + request.query_string

        session = async_get_clientsession(self.hass)
        try:
            if request.method == "GET":
                async with session.get(url, timeout=15) as r:
                    body = await r.read()
                    return web.Response(body=body, status=r.status, content_type="application/json")
            data = await request.read()
            headers = {"Content-Type": request.headers.get("Content-Type", "application/json")}
            async with session.post(url, data=data, headers=headers, timeout=30) as r:
                body = await r.read()
                return web.Response(body=body, status=r.status, content_type="application/json")
        except Exception as e:
            return web.json_response({"ok": False, "error": str(e)}, status=502)

    async def get(self, request, path):
        return await self._proxy(request, path)

    async def post(self, request, path):
        return await self._proxy(request, path)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    static_dir = str(Path(__file__).parent / "frontend")
    try:
        from homeassistant.components.http import StaticPathConfig
        await hass.http.async_register_static_paths([
            StaticPathConfig(STATIC_URL_PATH, static_dir, False)
        ])
    except ImportError:
        hass.http.register_static_path(STATIC_URL_PATH, static_dir, False)

    hass.http.register_view(HappProxyView(hass))
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    cfg = {**entry.data, **entry.options}

    coordinator = HappProxyCoordinator(hass, cfg.get(CONF_VM_URL, DEFAULT_VM_URL))
    await coordinator.async_config_entry_first_refresh()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    async_register_built_in_panel(
        hass,
        component_name="custom",
        sidebar_title="Happ Proxy",
        sidebar_icon="mdi:vpn",
        frontend_url_path=PANEL_URL_PATH,
        config={
            "_panel_custom": {
                "name": "happ-proxy-panel",
                "module_url": f"{STATIC_URL_PATH}/happ-panel.js",
            }
        },
        require_admin=bool(cfg.get(CONF_PANEL_ADMIN_ONLY, True)),
    )

    await hass.config_entries.async_forward_entry_setups(entry, ["sensor", "binary_sensor"])
    await async_setup_services(hass)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, ["sensor", "binary_sensor"])
    if unload_ok:
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
        async_remove_panel(hass, PANEL_URL_PATH)
    return unload_ok


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry):
    await hass.config_entries.async_reload(entry.entry_id)
from datetime import timedelta
import logging

import aiohttp

from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


class HappProxyCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, url: str):
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=30),
        )
        self.url = url.rstrip("/")

    async def _async_update_data(self):
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(
                f"{self.url}/status", timeout=aiohttp.ClientTimeout(total=15)
            ) as resp:
                if resp.status != 200:
                    raise UpdateFailed(f"HTTP {resp.status}")
                return await resp.json()
        except Exception as e:
            raise UpdateFailed(f"Ошибка получения /status: {e}")
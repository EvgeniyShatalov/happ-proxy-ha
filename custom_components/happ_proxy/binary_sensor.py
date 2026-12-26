from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        VpnActiveBinary(coordinator, entry),
        HappServiceBinary(coordinator, entry),
    ])


class HappBaseBinary(CoordinatorEntity, BinarySensorEntity):
    def __init__(self, coordinator, entry):
        super().__init__(coordinator)
        self._entry = entry

    @property
    def device_info(self):
        return {
            "identifiers": {(DOMAIN, self._entry.entry_id)},
            "name": "Happ Proxy",
            "manufacturer": "custom",
            "model": "VM Monitor",
        }


class VpnActiveBinary(HappBaseBinary):
    _attr_name = "Happ Proxy VPN Active"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_vpn_active"

    @property
    def is_on(self):
        data = self.coordinator.data or {}
        return bool((data.get("vpn") or {}).get("vpn_active"))


class HappServiceBinary(HappBaseBinary):
    _attr_name = "Happ Proxy Service"
    _attr_device_class = BinarySensorDeviceClass.RUNNING

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_happ_service"

    @property
    def is_on(self):
        data = self.coordinator.data or {}
        svc = (data.get("services") or {}).get("happ-proxy") or {}
        return svc.get("state") == "active"
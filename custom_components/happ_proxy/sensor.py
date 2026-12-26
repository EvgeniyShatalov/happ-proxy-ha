from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        VpnLatencySensor(coordinator, entry),
        DirectLatencySensor(coordinator, entry),
        ExitIpSensor(coordinator, entry),
        DirectIpSensor(coordinator, entry),
        ActiveConnectionsSensor(coordinator, entry),
        ServersCountSensor(coordinator, entry),
        ActiveServerIndexSensor(coordinator, entry),
        ActiveServerAddressSensor(coordinator, entry),
    ])


class HappBaseSensor(CoordinatorEntity, SensorEntity):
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


class VpnLatencySensor(HappBaseSensor):
    _attr_name = "Happ Proxy VPN Latency"
    _attr_native_unit_of_measurement = "ms"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:speedometer"

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_vpn_latency"

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        return ((data.get("vpn") or {}).get("http") or {}).get("latency_ms")


class DirectLatencySensor(HappBaseSensor):
    _attr_name = "Happ Proxy Direct Latency"
    _attr_native_unit_of_measurement = "ms"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:speedometer"

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_direct_latency"

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        return ((data.get("vpn") or {}).get("direct") or {}).get("latency_ms")


class ExitIpSensor(HappBaseSensor):
    _attr_name = "Happ Proxy Exit IP"
    _attr_icon = "mdi:earth"

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_exit_ip"

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        return (data.get("vpn") or {}).get("exit_ip")


class DirectIpSensor(HappBaseSensor):
    _attr_name = "Happ Proxy Direct IP"
    _attr_icon = "mdi:lan"

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_direct_ip"

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        return (data.get("vpn") or {}).get("direct_ip")


class ActiveConnectionsSensor(HappBaseSensor):
    _attr_name = "Happ Proxy Active Connections"
    _attr_native_unit_of_measurement = "conn"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:lan-connect"

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_active_connections"

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        return ((data.get("connections") or {}).get("proxy_total")) or 0


class ServersCountSensor(HappBaseSensor):
    _attr_name = "Happ Proxy Servers Count"
    _attr_icon = "mdi:server-network"

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_servers_count"

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        return (data.get("happ") or {}).get("servers_count")


class ActiveServerIndexSensor(HappBaseSensor):
    _attr_name = "Happ Proxy Active Server Index"
    _attr_icon = "mdi:numeric"

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_active_server_index"

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        return (data.get("happ") or {}).get("selected_selector")


class ActiveServerAddressSensor(HappBaseSensor):
    _attr_name = "Happ Proxy Active Server Address"
    _attr_icon = "mdi:server"

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_active_server_address"

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        srv = (data.get("happ") or {}).get("active_server") or {}
        return srv.get("address")
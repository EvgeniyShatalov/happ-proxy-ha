import logging

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if coordinator is None:
        _LOGGER.error("happ_proxy: coordinator not found for entry %s", entry.entry_id)
        return

    entities = [
        VpnLatencySensor(coordinator, entry),
        DirectLatencySensor(coordinator, entry),
        ActiveServerPingSensor(coordinator, entry),
        ExitIpSensor(coordinator, entry),
        DirectIpSensor(coordinator, entry),
        ActiveConnectionsSensor(coordinator, entry),
        ServersCountSensor(coordinator, entry),
        ExcludedServersCountSensor(coordinator, entry),
        ActiveServerIndexSensor(coordinator, entry),
        ActiveServerAddressSensor(coordinator, entry),
        ActiveServerTagSensor(coordinator, entry),
        ActiveServerProtocolSensor(coordinator, entry),
        CpuUsageSensor(coordinator, entry),
        RamUsageSensor(coordinator, entry),
        DiskUsageSensor(coordinator, entry),
        Load1Sensor(coordinator, entry),
        NetRxRateSensor(coordinator, entry),
        NetTxRateSensor(coordinator, entry),
        UptimeSensor(coordinator, entry),
        LastErrorsCountSensor(coordinator, entry),
    ]

    _LOGGER.info(
        "happ_proxy: setup sensors count=%d, data_keys=%s",
        len(entities),
        list((coordinator.data or {}).keys()) if coordinator.data else None,
    )
    async_add_entities(entities)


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

    @property
    def available(self):
        return self.coordinator.last_update_success and self.coordinator.data is not None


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
        vpn = data.get("vpn") or {}
        http = vpn.get("http") or {}
        socks = vpn.get("socks") or {}
        return http.get("latency_ms", socks.get("latency_ms"))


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


class ActiveServerPingSensor(HappBaseSensor):
    _attr_name = "Happ Proxy Active Server Ping"
    _attr_native_unit_of_measurement = "ms"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:speedometer"

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_active_server_ping"

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        return (data.get("happ") or {}).get("active_server_ping_ms")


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


class ExcludedServersCountSensor(HappBaseSensor):
    _attr_name = "Happ Proxy Excluded Servers Count"
    _attr_icon = "mdi:server-off"

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_excluded_servers_count"

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        return (data.get("happ") or {}).get("excluded_count")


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


class ActiveServerTagSensor(HappBaseSensor):
    _attr_name = "Happ Proxy Active Server Tag"
    _attr_icon = "mdi:tag"

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_active_server_tag"

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        srv = (data.get("happ") or {}).get("active_server") or {}
        return srv.get("tag")


class ActiveServerProtocolSensor(HappBaseSensor):
    _attr_name = "Happ Proxy Active Server Protocol"
    _attr_icon = "mdi:protocol"

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_active_server_protocol"

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        srv = (data.get("happ") or {}).get("active_server") or {}
        return srv.get("protocol")


class CpuUsageSensor(HappBaseSensor):
    _attr_name = "Happ Proxy CPU Usage"
    _attr_native_unit_of_measurement = "%"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:cpu-64-bit"

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_cpu_usage"

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        return ((data.get("system") or {}).get("cpu_usage_pct"))


class RamUsageSensor(HappBaseSensor):
    _attr_name = "Happ Proxy RAM Usage"
    _attr_native_unit_of_measurement = "%"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:memory"

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_ram_usage"

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        return ((data.get("system") or {}).get("mem_used_pct"))


class DiskUsageSensor(HappBaseSensor):
    _attr_name = "Happ Proxy Disk Usage"
    _attr_native_unit_of_measurement = "%"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:harddisk"

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_disk_usage"

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        return ((data.get("system") or {}).get("disk_used_pct"))


class Load1Sensor(HappBaseSensor):
    _attr_name = "Happ Proxy Load 1m"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:gauge"

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_load1"

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        return ((data.get("system") or {}).get("load1"))


class NetRxRateSensor(HappBaseSensor):
    _attr_name = "Happ Proxy Net RX Rate"
    _attr_native_unit_of_measurement = "B/s"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:download-network"

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_net_rx_rate"

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        return ((data.get("system") or {}).get("net_rx_rate_bps"))


class NetTxRateSensor(HappBaseSensor):
    _attr_name = "Happ Proxy Net TX Rate"
    _attr_native_unit_of_measurement = "B/s"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:upload-network"

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_net_tx_rate"

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        return ((data.get("system") or {}).get("net_tx_rate_bps"))


class UptimeSensor(HappBaseSensor):
    _attr_name = "Happ Proxy Uptime"
    _attr_native_unit_of_measurement = "s"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_icon = "mdi:timer-outline"

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_uptime"

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        return ((data.get("system") or {}).get("uptime_sec"))


class LastErrorsCountSensor(HappBaseSensor):
    _attr_name = "Happ Proxy Last Errors Count"
    _attr_native_unit_of_measurement = "err"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:alert"

    @property
    def unique_id(self):
        return f"{self._entry.entry_id}_errors_count"

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        errs = data.get("errors") or {}
        if not isinstance(errs, dict):
            return 0
        total = 0
        for v in errs.values():
            if isinstance(v, list):
                total += len(v)
        return total

    @property
    def extra_state_attributes(self):
        data = self.coordinator.data or {}
        errs = data.get("errors") or {}
        if not isinstance(errs, dict):
            return {}
        return {
            "happ_errors": errs.get("happ-proxy", [])[-5:],
            "telemt_errors": errs.get("mtproxyl-telemt", [])[-5:],
        }
"""Anenji Local: read an Anenji (SMG II) inverter through its EyBond Wi-Fi stick,
on the local network only. A few charge and priority settings can be changed on
verified models; every change is checked and read back (coordinator.py).
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_SCAN_INTERVAL, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import entity_registry as er

from .const import CONF_ADVERTISED_IP, DEFAULT_PORT, DEFAULT_SCAN_INTERVAL, DOMAIN
from .coordinator import AnenjiCoordinator
from .link import EybondLink, LinkError

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.NUMBER, Platform.SELECT]

# Read-only sensors replaced by number/select entities in 0.4.0.
_REPLACED_SENSORS = (
    "output_priority",
    "charger_priority",
    "bulk_charge_voltage",
    "float_charge_voltage",
    "back_to_grid_voltage",
    "back_to_battery_voltage",
    "low_dc_cutoff_voltage",
    "max_charge_current",
)

type AnenjiConfigEntry = ConfigEntry[AnenjiCoordinator]


@callback
def _remove_replaced_sensors(hass: HomeAssistant, entry: AnenjiConfigEntry) -> None:
    registry = er.async_get(hass)
    for key in _REPLACED_SENSORS:
        unique_id = f"{entry.entry_id}_{key}"
        if entity_id := registry.async_get_entity_id(Platform.SENSOR, DOMAIN, unique_id):
            registry.async_remove(entity_id)


async def async_setup_entry(hass: HomeAssistant, entry: AnenjiConfigEntry) -> bool:
    _remove_replaced_sensors(hass, entry)
    link = EybondLink(
        entry.data[CONF_HOST],
        entry.data.get(CONF_PORT, DEFAULT_PORT),
        advertised_ip=entry.data.get(CONF_ADVERTISED_IP) or None,
    )
    try:
        await link.start()
    except LinkError as err:
        raise ConfigEntryNotReady(str(err)) from err

    coordinator = AnenjiCoordinator(
        hass, entry, link, entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
    )

    @callback
    def _link_changed() -> None:
        # Poll right away when the stick connects; show "disconnected" at once.
        if link.connected:
            hass.async_create_task(coordinator.async_request_refresh())
        else:
            coordinator.async_update_listeners()

    link.on_change = _link_changed
    entry.runtime_data = coordinator

    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        await link.stop()
        raise
    return True


async def async_unload_entry(hass: HomeAssistant, entry: AnenjiConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        coordinator = entry.runtime_data
        coordinator.link.on_change = None
        await coordinator.link.stop()
    return unloaded

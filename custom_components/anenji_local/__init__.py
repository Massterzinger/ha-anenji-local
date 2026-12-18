"""Anenji Local: read an Anenji (SMG II) inverter through its EyBond Wi-Fi stick,
on the local network only. The only thing ever written is one setting, the max
grid (AC) charge current, on verified models, with a read-back check (number.py).
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_SCAN_INTERVAL, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady

from .const import CONF_ADVERTISED_IP, DEFAULT_PORT, DEFAULT_SCAN_INTERVAL
from .coordinator import AnenjiCoordinator
from .link import EybondLink, LinkError

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.NUMBER]

type AnenjiConfigEntry = ConfigEntry[AnenjiCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: AnenjiConfigEntry) -> bool:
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

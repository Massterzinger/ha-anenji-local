"""Diagnostics download for the Anenji Local integration.

Serial numbers and addresses are redacted: the file is meant to be attached
to public bug reports.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from . import AnenjiConfigEntry
from .const import CONF_ADVERTISED_IP

TO_REDACT = {CONF_HOST, CONF_ADVERTISED_IP, "serial"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: AnenjiConfigEntry
) -> dict[str, Any]:
    coordinator = entry.runtime_data
    identity = coordinator.identity
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "link": {
            "connected": coordinator.link.connected,
            "port": coordinator.link.port,
            "advertised_ip_set": coordinator.link.advertised_ip is not None,
        },
        "identity": async_redact_data(
            {
                "device_type": f"0x{identity.device_type:04X}",
                "protocol": identity.protocol,
                "firmware": identity.firmware,
                "serial": identity.serial,
            },
            TO_REDACT,
        )
        if identity
        else None,
        "writes_allowed": coordinator.writes_allowed,
        "last_write_result": coordinator.last_write_result,
        "last_update_success": coordinator.last_update_success,
        "data": coordinator.data,
        # Raw settings words help map a new inverter model's registers.
        "settings_registers": {str(reg): raw for reg, raw in coordinator.settings_raw.items()},
    }

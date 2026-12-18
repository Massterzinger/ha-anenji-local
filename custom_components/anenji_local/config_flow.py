"""Config flow for the Anenji Local integration."""

from __future__ import annotations

import ipaddress
from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_SCAN_INTERVAL

from .const import (
    CONF_ADVERTISED_IP,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)


def _schema(defaults: Mapping[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): str,
            vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): vol.All(
                vol.Coerce(int), vol.Range(min=1024, max=65535)
            ),
            vol.Required(
                CONF_SCAN_INTERVAL, default=defaults.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            ): vol.All(vol.Coerce(int), vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL)),
            vol.Optional(
                CONF_ADVERTISED_IP,
                description={"suggested_value": defaults.get(CONF_ADVERTISED_IP, "")},
            ): str,
        }
    )


def _ipv4(value: str) -> ipaddress.IPv4Address | None:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return None
    return address if isinstance(address, ipaddress.IPv4Address) else None


def _validate(user_input: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Return (entry data, errors)."""
    errors: dict[str, str] = {}
    host = str(user_input[CONF_HOST]).strip()
    stick = _ipv4(host)
    if stick is None or not stick.is_private:
        errors[CONF_HOST] = "invalid_host"
    advertised = str(user_input.get(CONF_ADVERTISED_IP) or "").strip()
    if advertised and _ipv4(advertised) is None:
        errors[CONF_ADVERTISED_IP] = "invalid_advertised_ip"
    data: dict[str, Any] = {
        CONF_HOST: host,
        CONF_PORT: user_input[CONF_PORT],
        CONF_SCAN_INTERVAL: user_input[CONF_SCAN_INTERVAL],
    }
    if advertised:
        data[CONF_ADVERTISED_IP] = advertised
    return data, errors


class AnenjiLocalConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = _validate(user_input)
            if not errors:
                await self.async_set_unique_id(data[CONF_HOST])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=f"Anenji ({data[CONF_HOST]})", data=data)
        return self.async_show_form(
            step_id="user", data_schema=_schema(user_input or {}), errors=errors
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the stick address, port, interval or advertised IP in place."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data, errors = _validate(user_input)
            if not errors:
                if data[CONF_HOST] != entry.unique_id:
                    await self.async_set_unique_id(data[CONF_HOST])
                    self._abort_if_unique_id_configured()
                return self.async_update_reload_and_abort(
                    entry,
                    unique_id=data[CONF_HOST],
                    title=f"Anenji ({data[CONF_HOST]})",
                    data=data,
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_schema(user_input or entry.data),
            errors=errors,
        )

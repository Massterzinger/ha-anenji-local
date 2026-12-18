"""Polls the inverter through whichever session the stick currently has open."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN, SETTINGS_INTERVAL_S, VERIFIED_WRITE_DEVICE_TYPES
from .link import EybondLink, LinkError, Session, WriteRefused
from .protocol import (
    FAULT_COUNT,
    FAULT_START,
    FIRMWARE_REGISTERS,
    REG_DEVICE_TYPE,
    REG_FIRMWARE,
    REG_PROTOCOL,
    REG_SERIAL,
    SERIAL_REGISTERS,
    SETTINGS_BLOCKS,
    SUPPORTED_PROTOCOLS,
    TELEMETRY_COUNT,
    TELEMETRY_START,
    NumberSetting,
    SelectSetting,
    SettingRejected,
    check_change,
    decode_faults,
    decode_settings,
    decode_telemetry,
    number_to_raw,
    option_to_raw,
    settings_by_register,
    settings_words,
    words_to_ascii,
)

_LOGGER = logging.getLogger(__name__)

# Settings live in the inverter's non-volatile memory: no rapid-fire writes
# to the same setting.
WRITE_COOLDOWN_S = 10.0


@dataclass(frozen=True)
class Identity:
    device_type: int
    protocol: int
    serial: str
    firmware: str


class AnenjiCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, link: EybondLink, scan_interval: int
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=scan_interval),
        )
        self.link = link
        self.device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Anenji",
            manufacturer="Anenji",
            model="Hybrid inverter (EyBond Wi-Fi, local)",
        )
        self._settings: dict[str, Any] = {}
        self._settings_raw: dict[int, int] = {}
        self._settings_at = 0.0
        self._identity_applied: Identity | None = None
        self._warned_protocol: int | None = None
        # Held while settings are read or written, so a poll can't store a
        # settings read that started before a write finished.
        self._settings_lock = asyncio.Lock()
        self._last_write: dict[int, float] = {}
        self._warned_unverified = False
        self.last_write_result: str | None = None

    @property
    def identity(self) -> Identity | None:
        """The last identity read from the inverter (kept across reconnects)."""
        return self._identity_applied

    @property
    def settings_raw(self) -> dict[int, int]:
        """Raw words of the settings registers 300..343, as last read."""
        return self._settings_raw

    @property
    def writes_allowed(self) -> bool:
        """Writing is enabled only on inverter types verified on hardware."""
        identity = self._identity_applied
        return identity is not None and identity.device_type in VERIFIED_WRITE_DEVICE_TYPES

    async def _identify(self, session: Session) -> Identity:
        # The cloud server opens every session with this query; the stick
        # expects it before it forwards Modbus.
        await session.at_query("DTUPN")
        device_type = (await session.read_registers(REG_DEVICE_TYPE, 1))[0]
        protocol = (await session.read_registers(REG_PROTOCOL, 1))[0]
        serial = ""
        for attempt in range(3):
            serial = words_to_ascii(await session.read_registers(REG_SERIAL, SERIAL_REGISTERS))
            if serial or attempt == 2:
                break
            await asyncio.sleep(1)
        try:
            firmware = words_to_ascii(await session.read_registers(REG_FIRMWARE, FIRMWARE_REGISTERS))
        except LinkError:
            if session.closed:
                raise
            firmware = ""
        return Identity(device_type, protocol, serial, firmware)

    def _apply_identity(self, identity: Identity) -> None:
        if identity == self._identity_applied:
            return
        self._identity_applied = identity
        if identity.device_type not in VERIFIED_WRITE_DEVICE_TYPES and not self._warned_unverified:
            self._warned_unverified = True
            _LOGGER.info(
                "inverter device type 0x%04X is not yet verified for writes, so its settings "
                "can be read but not changed; readings are not affected",
                identity.device_type,
            )
        # Creates-or-updates this entry's own device; no lookup needed.
        dr.async_get(self.hass).async_get_or_create(
            config_entry_id=self.config_entry.entry_id,
            identifiers={(DOMAIN, self.config_entry.entry_id)},
            model=f"SMG II, protocol {identity.protocol}",
            model_id=f"0x{identity.device_type:04X}",
            sw_version=identity.firmware or None,
            serial_number=identity.serial or None,
        )

    async def _async_update_data(self) -> dict[str, Any]:
        session = self.link.session
        if session is None or session.closed:
            raise UpdateFailed("the inverter's Wi-Fi stick is not connected")
        try:
            if session.identity is None:
                session.identity = await self._identify(session)
            identity: Identity = session.identity  # type: ignore[assignment]
            self._apply_identity(identity)
            if identity.protocol not in SUPPORTED_PROTOCOLS:
                if self._warned_protocol != identity.protocol:
                    self._warned_protocol = identity.protocol
                    _LOGGER.error(
                        "inverter reports register protocol %s (device type 0x%04X); "
                        "only %s are known, so nothing is decoded",
                        identity.protocol,
                        identity.device_type,
                        SUPPORTED_PROTOCOLS,
                    )
                raise UpdateFailed(f"unsupported register protocol {identity.protocol}")

            data: dict[str, Any] = decode_telemetry(
                await session.read_registers(TELEMETRY_START, TELEMETRY_COUNT)
            )
            data.update(decode_faults(await session.read_registers(FAULT_START, FAULT_COUNT)))

            if self._settings_stale():
                async with self._settings_lock:
                    if self._settings_stale():  # a write may have just refreshed them
                        await self._read_settings(session)
            data.update(self._settings)
        except LinkError as err:
            raise UpdateFailed(str(err)) from err
        return data

    def _settings_stale(self) -> bool:
        return not self._settings or time.monotonic() - self._settings_at >= SETTINGS_INTERVAL_S

    async def _read_settings(self, session: Session) -> None:
        """Read registers 300..343. Call with the settings lock held."""
        words: list[int] = []
        for start, count in SETTINGS_BLOCKS:
            words += await session.read_registers(start, count)
        self._store_settings(settings_by_register(words))

    def _store_settings(self, raw: dict[int, int]) -> None:
        self._settings_raw = raw
        self._settings = decode_settings(settings_words(raw))
        self._settings_at = time.monotonic()

    def _publish_settings(self) -> None:
        if self.data is not None:
            self.async_set_updated_data({**self.data, **self._settings})

    def _writable_session(self, protocols: tuple[int, ...] = SUPPORTED_PROTOCOLS) -> Session:
        session = self.link.session
        identity = session.identity if session is not None and not session.closed else None
        if identity is None or identity.protocol not in protocols:  # type: ignore[attr-defined]
            raise HomeAssistantError("The inverter is not connected and identified right now")
        if identity.device_type not in VERIFIED_WRITE_DEVICE_TYPES:  # type: ignore[attr-defined]
            raise HomeAssistantError(
                "Changing settings is not verified for this inverter model "
                f"(device type 0x{identity.device_type:04X}); readings are not affected"  # type: ignore[attr-defined]
            )
        return session  # type: ignore[return-value]

    async def async_set_number(self, setting: NumberSetting, value: float) -> None:
        try:
            raw = number_to_raw(setting, value)
        except SettingRejected as err:
            raise ServiceValidationError(str(err)) from err
        await self._write_setting(self._writable_session(), setting.register, raw, setting.label)

    async def async_set_option(self, setting: SelectSetting, option: str) -> None:
        try:
            raw = option_to_raw(setting, option)
        except SettingRejected as err:
            raise ServiceValidationError(str(err)) from err
        session = self._writable_session(setting.protocols)
        await self._write_setting(session, setting.register, raw, setting.label)

    async def _write_setting(self, session: Session, register: int, wanted: int, label: str) -> None:
        """Re-read all settings, check the change against them, write it, read it back."""
        async with self._settings_lock:
            try:
                # Fresh values: someone may have changed a setting on the
                # inverter's own panel since the last poll.
                await self._read_settings(session)
                held = self._settings_raw[register]
                if held == wanted:
                    self.last_write_result = f"unchanged: register {register} already {held}"
                    self._publish_settings()
                    return
                try:
                    check_change(register, wanted, self._settings_raw)
                except SettingRejected as err:
                    self._publish_settings()
                    raise ServiceValidationError(str(err)) from err
                wait = WRITE_COOLDOWN_S - (time.monotonic() - self._last_write.get(register, -1e9))
                if wait > 0:
                    raise HomeAssistantError(
                        f"{label} was changed moments ago; try again in {wait:.0f} s"
                    )
                self._last_write[register] = time.monotonic()
                _LOGGER.info("changing %s: register %d, %d -> %d", label, register, held, wanted)
                await session.write_register(register, wanted)
                held = (await session.read_registers(register, 1))[0]
            except WriteRefused as err:
                self.last_write_result = f"register {register} refused (code 0x{err.code:02X}): {err}"
                raise HomeAssistantError(f"{label} not changed: {err}") from err
            except LinkError as err:
                self.last_write_result = f"register {register} unconfirmed: {err}"
                self._settings_at = 0.0  # re-read everything on the next poll
                raise HomeAssistantError(f"Could not confirm the change: {err}") from err
            self._store_settings({**self._settings_raw, register: held})

        self._publish_settings()
        if held != wanted:
            self.last_write_result = f"register {register} not applied: wanted {wanted}, holds {held}"
            raise HomeAssistantError(f"The inverter did not apply the new {label.lower()}")
        self.last_write_result = f"verified: register {register} = {held}"

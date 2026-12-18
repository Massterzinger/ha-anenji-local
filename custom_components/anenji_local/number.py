"""The one writable setting: max grid (AC) charge current."""

from __future__ import annotations

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.const import EntityCategory, UnitOfElectricCurrent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import AnenjiConfigEntry
from .coordinator import AnenjiCoordinator
from .protocol import MAX_AC_CHARGE_MAX_A, MAX_AC_CHARGE_MIN_A


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AnenjiConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([AnenjiMaxAcChargeCurrent(entry.runtime_data)])


class AnenjiMaxAcChargeCurrent(CoordinatorEntity[AnenjiCoordinator], NumberEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "max_ac_charge_current"
    _attr_device_class = NumberDeviceClass.CURRENT
    _attr_native_unit_of_measurement = UnitOfElectricCurrent.AMPERE
    _attr_native_min_value = MAX_AC_CHARGE_MIN_A
    _attr_native_max_value = MAX_AC_CHARGE_MAX_A
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: AnenjiCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_max_ac_charge_current"
        self._attr_device_info = coordinator.device_info

    @property
    def available(self) -> bool:
        # Unavailable on inverter models not verified for writes (see const.py).
        return (
            super().available
            and self.coordinator.data is not None
            and self.coordinator.link.connected
            and self.coordinator.writes_allowed
        )

    @property
    def native_value(self) -> float | None:
        data = self.coordinator.data
        return None if data is None else data.get("max_ac_charge_current")

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_max_ac_charge_current(value)

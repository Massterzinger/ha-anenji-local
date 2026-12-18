"""Writable numeric settings: charge currents and battery voltages.

Every change is checked (range, step, consistency with the other settings as
read just before the write), written with FC16 and read back. See
coordinator.py and protocol.NUMBER_SETTINGS.
"""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import EntityCategory, UnitOfElectricCurrent, UnitOfElectricPotential
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import AnenjiConfigEntry
from .coordinator import AnenjiCoordinator
from .protocol import NUMBER_SETTINGS, SCALE, NumberSetting


@dataclass(frozen=True, kw_only=True)
class AnenjiNumberDescription(NumberEntityDescription):
    setting: NumberSetting


def _describe(setting: NumberSetting) -> AnenjiNumberDescription:
    volts = setting.unit == "V"
    return AnenjiNumberDescription(
        key=setting.key,
        translation_key=setting.key,
        setting=setting,
        device_class=NumberDeviceClass.VOLTAGE if volts else NumberDeviceClass.CURRENT,
        native_unit_of_measurement=(
            UnitOfElectricPotential.VOLT if volts else UnitOfElectricCurrent.AMPERE
        ),
        native_min_value=0 if setting.zero_allowed else setting.minimum,
        native_max_value=setting.maximum,
        native_step=setting.step,
        # A box, not a slider: no accidental drags across battery voltages.
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
    )


DESCRIPTIONS = tuple(_describe(setting) for setting in NUMBER_SETTINGS)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AnenjiConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(AnenjiSettingNumber(coordinator, description) for description in DESCRIPTIONS)


class AnenjiSettingNumber(CoordinatorEntity[AnenjiCoordinator], NumberEntity):
    _attr_has_entity_name = True
    entity_description: AnenjiNumberDescription

    def __init__(self, coordinator: AnenjiCoordinator, description: AnenjiNumberDescription) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        # Same scheme as 0.3.0's max_ac_charge_current, so that entity keeps its id.
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{description.key}"
        self._attr_device_info = coordinator.device_info

    @property
    def available(self) -> bool:
        # Shown on every supported inverter; changing it is refused (with a
        # clear error) on models not verified for writes.
        return (
            super().available
            and self.coordinator.data is not None
            and self.coordinator.link.connected
            and self.entity_description.setting.register in self.coordinator.settings_raw
        )

    @property
    def native_value(self) -> float | None:
        raw = self.coordinator.settings_raw.get(self.entity_description.setting.register)
        return None if raw is None else raw / SCALE

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_number(self.entity_description.setting, value)

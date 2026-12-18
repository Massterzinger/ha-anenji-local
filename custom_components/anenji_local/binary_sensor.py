"""Binary sensors for the Anenji Local integration."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import AnenjiConfigEntry
from .coordinator import AnenjiCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AnenjiConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities([AnenjiConnected(coordinator), AnenjiProblem(coordinator)])


class _Base(CoordinatorEntity[AnenjiCoordinator], BinarySensorEntity):
    _attr_has_entity_name = True
    _key = ""

    def __init__(self, coordinator: AnenjiCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_translation_key = self._key
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{self._key}"
        self._attr_device_info = coordinator.device_info


class AnenjiConnected(_Base):
    """Whether the stick currently holds a connection to Home Assistant."""

    _key = "connected"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return self.coordinator.link.connected


class AnenjiProblem(_Base):
    """On when the inverter reports a fault mode or a fault code."""

    _key = "problem"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data is not None

    @property
    def is_on(self) -> bool | None:
        data = self.coordinator.data
        if data is None:
            return None
        return data.get("operating_mode") == "fault" or bool(data.get("fault_code"))

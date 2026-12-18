"""Writable choice settings: output and charger source priority.

Changes go through the same checked, read-back write as the numbers
(coordinator.py). The option meanings are known for register protocols 1 and
11; elsewhere these entities stay unavailable rather than show a wrong label.
"""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import AnenjiConfigEntry
from .coordinator import AnenjiCoordinator
from .protocol import SELECT_SETTINGS, SelectSetting, raw_to_option


@dataclass(frozen=True, kw_only=True)
class AnenjiSelectDescription(SelectEntityDescription):
    setting: SelectSetting


DESCRIPTIONS = tuple(
    AnenjiSelectDescription(
        key=setting.key,
        translation_key=setting.key,
        setting=setting,
        options=list(setting.options.values()),
        entity_category=EntityCategory.CONFIG,
    )
    for setting in SELECT_SETTINGS
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AnenjiConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(AnenjiSettingSelect(coordinator, description) for description in DESCRIPTIONS)


class AnenjiSettingSelect(CoordinatorEntity[AnenjiCoordinator], SelectEntity):
    _attr_has_entity_name = True
    entity_description: AnenjiSelectDescription

    def __init__(self, coordinator: AnenjiCoordinator, description: AnenjiSelectDescription) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{description.key}"
        self._attr_device_info = coordinator.device_info

    @property
    def available(self) -> bool:
        identity = self.coordinator.identity
        return (
            super().available
            and self.coordinator.data is not None
            and self.coordinator.link.connected
            and identity is not None
            and identity.protocol in self.entity_description.setting.protocols
            and self.entity_description.setting.register in self.coordinator.settings_raw
        )

    @property
    def current_option(self) -> str | None:
        setting = self.entity_description.setting
        return raw_to_option(setting, self.coordinator.settings_raw.get(setting.register))

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_set_option(self.entity_description.setting, option)

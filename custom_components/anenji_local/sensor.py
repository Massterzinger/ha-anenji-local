"""Sensors for the Anenji Local integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfApparentPower,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfFrequency,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import AnenjiConfigEntry
from .coordinator import AnenjiCoordinator
from .protocol import OPERATING_MODES

MEASUREMENT = SensorStateClass.MEASUREMENT
DIAG = EntityCategory.DIAGNOSTIC


def _volt(key: str, precision: int = 1, **kw: Any) -> SensorEntityDescription:
    state_class = kw.pop("state_class", MEASUREMENT)
    return SensorEntityDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.VOLTAGE,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        state_class=state_class,
        suggested_display_precision=precision,
        **kw,
    )


def _amp(key: str, **kw: Any) -> SensorEntityDescription:
    state_class = kw.pop("state_class", MEASUREMENT)
    return SensorEntityDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.CURRENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        state_class=state_class,
        suggested_display_precision=1,
        **kw,
    )


def _watt(key: str, **kw: Any) -> SensorEntityDescription:
    return SensorEntityDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        state_class=MEASUREMENT,
        suggested_display_precision=0,
        **kw,
    )


def _hertz(key: str) -> SensorEntityDescription:
    return SensorEntityDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.FREQUENCY,
        native_unit_of_measurement=UnitOfFrequency.HERTZ,
        state_class=MEASUREMENT,
        suggested_display_precision=2,
    )


def _celsius(key: str) -> SensorEntityDescription:
    return SensorEntityDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=MEASUREMENT,
    )


def _percent(key: str, **kw: Any) -> SensorEntityDescription:
    return SensorEntityDescription(
        key=key,
        translation_key=key,
        native_unit_of_measurement=PERCENTAGE,
        **kw,
    )


def _text(key: str) -> SensorEntityDescription:
    return SensorEntityDescription(key=key, translation_key=key, entity_category=DIAG)


SENSORS: tuple[SensorEntityDescription, ...] = (
    SensorEntityDescription(
        key="operating_mode",
        translation_key="operating_mode",
        device_class=SensorDeviceClass.ENUM,
        options=list(OPERATING_MODES.values()),
    ),
    # Grid
    _volt("grid_voltage"),
    _hertz("grid_frequency"),
    _watt("grid_power"),
    _watt("ac_charging_power"),
    # Output / load
    _volt("output_voltage"),
    _amp("output_current"),
    _hertz("output_frequency"),
    _watt("load_power"),
    SensorEntityDescription(
        key="load_apparent_power",
        translation_key="load_apparent_power",
        device_class=SensorDeviceClass.APPARENT_POWER,
        native_unit_of_measurement=UnitOfApparentPower.VOLT_AMPERE,
        state_class=MEASUREMENT,
    ),
    _percent("load_percent", state_class=MEASUREMENT),
    # Battery
    _volt("battery_voltage", precision=1),
    _amp("battery_current"),
    _amp("battery_net_current"),
    _watt("battery_power"),
    _percent("battery_soc", device_class=SensorDeviceClass.BATTERY, state_class=MEASUREMENT),
    # PV
    _volt("pv_voltage"),
    _amp("pv_current"),
    _watt("pv_power"),
    _watt("pv_charging_power"),
    # Internals
    _volt("bus_voltage", entity_category=DIAG),
    _celsius("dcdc_temperature"),
    _celsius("inverter_temperature"),
    SensorEntityDescription(key="fault_code", translation_key="fault_code", entity_category=DIAG),
    # Settings (read-only, refreshed every 5 minutes)
    _text("output_priority"),
    _text("charger_priority"),
    _text("battery_type"),
    _volt("bulk_charge_voltage", entity_category=DIAG, state_class=None),
    _volt("float_charge_voltage", entity_category=DIAG, state_class=None),
    _volt("back_to_grid_voltage", entity_category=DIAG, state_class=None),
    _volt("back_to_battery_voltage", entity_category=DIAG, state_class=None),
    _volt("low_dc_cutoff_voltage", entity_category=DIAG, state_class=None),
    _amp("max_charge_current", entity_category=DIAG, state_class=None),
    # max_ac_charge_current is a number entity (number.py): it can be changed.
    _percent("soc_back_to_grid", entity_category=DIAG),
    _percent("soc_back_to_battery", entity_category=DIAG),
    _percent("soc_cutoff", entity_category=DIAG),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AnenjiConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(AnenjiSensor(coordinator, description) for description in SENSORS)


class AnenjiSensor(CoordinatorEntity[AnenjiCoordinator], SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator: AnenjiCoordinator, description: SensorEntityDescription) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{description.key}"
        self._attr_device_info = coordinator.device_info

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data is not None

    @property
    def native_value(self) -> Any:
        data = self.coordinator.data
        return None if data is None else data.get(self.entity_description.key)

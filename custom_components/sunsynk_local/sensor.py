"""Read-only sensors with a separate device per inverter."""

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .driver.profiles import SENSORS
from .driver.status import SETTINGS

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(InverterSensor(entry, spec) for spec in SENSORS)


class InverterSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, entry, spec):
        super().__init__(entry.runtime_data)
        self._attr_device_info = self.coordinator.device
        self._attr_unique_id = f"{entry.unique_id}_{spec.key}"
        self.entity_description = SensorEntityDescription(
            key=spec.key,
            translation_key=spec.key,
            entity_category=EntityCategory.DIAGNOSTIC
            if spec in SETTINGS
            or spec.key in ("last_report", "inverter_time", "load_limit")
            else None,
            native_unit_of_measurement=spec.unit,
            device_class=SensorDeviceClass(spec.device_class)
            if spec.device_class
            else None,
            state_class=SensorStateClass(spec.state_class)
            if spec.state_class
            else None,
        )

    @property
    def native_value(self):
        value = self.coordinator.data[self.entity_description.key]
        if self.entity_description.key == "timer" and value:
            return " | ".join(
                f"{slot['start']} {slot['soc']}%"
                + (" grid" if slot["grid_charge"] else "")
                for slot in value
            )
        return value

    @property
    def extra_state_attributes(self):
        if self.entity_description.key == "timer":
            return {"slots": self.coordinator.data["timer"]}
        return None

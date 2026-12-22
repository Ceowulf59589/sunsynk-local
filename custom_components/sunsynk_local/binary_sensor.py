"""Grid connection and observed operating modes."""

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .driver.profiles import BINARY

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(InverterFlag(entry, key) for key in BINARY)


class InverterFlag(CoordinatorEntity, BinarySensorEntity):
    _attr_has_entity_name = True

    def __init__(self, entry, key):
        super().__init__(entry.runtime_data)
        self._attr_device_info = self.coordinator.device
        self._attr_unique_id = f"{entry.unique_id}_{key}"
        self.entity_description = BinarySensorEntityDescription(
            key=key,
            translation_key=key,
            entity_category=None
            if key == "grid_connected"
            else EntityCategory.DIAGNOSTIC,
            device_class=BinarySensorDeviceClass.POWER
            if key == "grid_connected"
            else None,
        )

    @property
    def is_on(self):
        return self.coordinator.data[self.entity_description.key]

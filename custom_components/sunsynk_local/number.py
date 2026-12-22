"""Slot targets and the maximum charge current."""

from homeassistant.components.number import NumberEntity, NumberMode

from .control_entity import ControlEntity, setup_controls

PARALLEL_UPDATES = 1


async def async_setup_entry(hass, entry, async_add_entities):
    setup_controls(hass, entry, async_add_entities, "number", InverterNumber)


class InverterNumber(ControlEntity, NumberEntity):
    _attr_mode = NumberMode.BOX

    def __init__(self, entry, spec):
        super().__init__(entry, spec)
        self._attr_native_unit_of_measurement = spec.unit
        self._attr_native_step = 1

    def _bound(self, index):
        try:
            return self.spec.bounds(self.coordinator.client.registers)[index]
        except (KeyError, ValueError):
            return 0

    @property
    def native_min_value(self):
        return self._bound(0)

    @property
    def native_max_value(self):
        return self._bound(1)

    @property
    def native_value(self):
        return self.current

    async def async_set_native_value(self, value):
        await self.change(value)

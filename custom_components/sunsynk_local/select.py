"""Where slot 1 is allowed to charge from."""

from homeassistant.components.select import SelectEntity

from .control_entity import ControlEntity, setup_controls

PARALLEL_UPDATES = 1


async def async_setup_entry(hass, entry, async_add_entities):
    setup_controls(hass, entry, async_add_entities, "select", InverterSelect)


class InverterSelect(ControlEntity, SelectEntity):
    @property
    def options(self):
        return list(self.spec.options)

    @property
    def current_option(self):
        return self.current

    async def async_select_option(self, option):
        await self.change(option)

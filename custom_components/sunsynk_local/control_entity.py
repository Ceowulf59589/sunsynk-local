"""Shared behaviour of the settings that can be changed."""

from homeassistant.const import EntityCategory
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .driver.api import CannotConnect, WrongInverter
from .driver.const import DOMAIN
from .driver.controls import CONTROLS, Unconfirmed
from .driver.protocol import ProtocolError


def setup_controls(hass, entry, add, platform, cls):
    registry = er.async_get(hass)
    enabled = entry.runtime_data.client.enabled
    entities = []
    for key, spec in CONTROLS.items():
        if spec.platform != platform:
            continue
        if key in enabled:
            entities.append(cls(entry, spec))
        else:
            entity_id = registry.async_get_entity_id(
                platform, DOMAIN, f"{entry.unique_id}_{key}"
            )
            if (
                entity_id
                and registry.async_get(entity_id).config_entry_id == entry.entry_id
            ):
                registry.async_remove(entity_id)
    add(entities)


class ControlEntity(CoordinatorEntity):
    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry, spec):
        super().__init__(entry.runtime_data)
        self.spec = spec
        self._attr_device_info = self.coordinator.device
        self._attr_translation_key = spec.key
        self._attr_unique_id = f"{entry.unique_id}_{spec.key}"

    @property
    def current(self):
        return self.coordinator.client.control_value(self.spec.key)

    @property
    def available(self):
        return (
            super().available
            and not self.coordinator.holding_readings
            and self.current is not None
        )

    async def change(self, value):
        coord = self.coordinator
        entry = coord.config_entry
        if (
            not self.available
            or entry.runtime_data is not coord
            or self.spec.key not in coord.client.enabled
        ):
            raise ServiceValidationError(
                "Control unavailable. Check the inverter and settings"
            )
        try:
            await coord.client.set_control(
                entry.unique_id,
                self.spec.key,
                value,
                self.current,
                ready=lambda: self.available and entry.runtime_data is coord,
            )
        except Unconfirmed as err:
            coord.async_update_listeners()
            await coord.async_request_refresh()
            raise HomeAssistantError(str(err)) from err
        except (
            CannotConnect,
            WrongInverter,
            ProtocolError,
            PermissionError,
            ValueError,
            TimeoutError,
        ) as err:
            await coord.async_request_refresh()
            raise ServiceValidationError(f"No change sent. {err}") from err
        coord.apply_readback()

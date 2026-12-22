"""Set up the dongle's address and choose whether changes are allowed."""

import probatio as vol
from homeassistant.config_entries import ConfigFlow, OptionsFlowWithReload
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .driver.api import CannotConnect, ElinterClient, WrongInverter
from .driver.const import DEFAULT_INTERVAL, DEFAULT_LIVE_INTERVAL, DOMAIN
from .driver.protocol import ProtocolError, normalize_host
from .driver.transport import logger_session


def number(lo, hi):
    return NumberSelector(
        NumberSelectorConfig(min=lo, max=hi, step=1, mode=NumberSelectorMode.BOX)
    )


class LocalFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return LocalOptions()

    async def async_step_user(self, user_input=None):
        return await self._configure(user_input, None)

    async def async_step_reconfigure(self, user_input=None):
        return await self._configure(user_input, self._get_reconfigure_entry())

    async def _configure(self, supplied, entry):
        defaults = dict(entry.data) if entry else {}
        errors = {}
        if supplied is not None:
            defaults.update(supplied)
            try:
                host = normalize_host(defaults["host"])
            except ValueError:
                errors["host"] = "invalid_host"
            else:
                if any(
                    e != entry and e.data["host"] == host
                    for e in self._async_current_entries()
                ):
                    return self.async_abort(reason="already_configured")
                data = {"host": host, "address": int(defaults["address"])}
                if entry and data == entry.data:
                    return self.async_abort(reason="unchanged")
                try:
                    async with logger_session() as session:
                        client = ElinterClient(session, **data)
                        unique_id, _ = await client.snapshot(
                            entry.unique_id if entry else None
                        )
                except (CannotConnect, TimeoutError):
                    errors["base"] = "cannot_connect"
                except ProtocolError:
                    errors["base"] = "invalid_response"
                except WrongInverter:
                    errors["base"] = "wrong_inverter"
                else:
                    if entry:
                        return self.async_update_reload_and_abort(
                            entry, data_updates=data
                        )
                    await self.async_set_unique_id(unique_id)
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(title="Sunsynk Local", data=data)
        return self.async_show_form(
            step_id="reconfigure" if entry else "user",
            data_schema=vol.Schema(
                {
                    vol.Required("host", default=defaults.get("host", "")): str,
                    vol.Required("address", default=defaults.get("address", 1)): number(
                        1, 247
                    ),
                }
            ),
            errors=errors,
        )


class LocalOptions(OptionsFlowWithReload):
    async def async_step_init(self, user_input=None):
        options = self.config_entry.options
        if user_input is not None:
            return self.async_create_entry(
                data={
                    "poll_interval": int(user_input["poll_interval"]),
                    "live_interval": user_input["live_interval"],
                    "allow_changes": user_input["allow_changes"] is True,
                }
            )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        "poll_interval",
                        default=options.get("poll_interval", DEFAULT_INTERVAL),
                    ): number(15, 300),
                    vol.Required(
                        "live_interval",
                        default=options.get("live_interval", DEFAULT_LIVE_INTERVAL),
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=["0", "5", "10"], mode=SelectSelectorMode.DROPDOWN
                        )
                    ),
                    vol.Required(
                        "allow_changes", default=options.get("allow_changes", False)
                    ): bool,
                }
            ),
        )

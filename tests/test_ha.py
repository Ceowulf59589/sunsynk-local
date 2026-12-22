"""Run the integration in a real, temporary Home Assistant with a pretend dongle."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from homeassistant import bootstrap, config_entries, core, loader
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from logger_sim import Logger

from custom_components.sunsynk_local.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.sunsynk_local.driver.api import CannotConnect, ElinterClient
from custom_components.sunsynk_local.driver.const import DOMAIN

HOST = "192.0.2.1"
CONTROL_KINDS = ("number", "select", "switch", "text", "time", "button")


class InHomeAssistant(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.hass = hass = core.HomeAssistant(folder.name)
        self.addAsyncCleanup(hass.async_stop, force=True)
        loader.async_setup(hass)
        hass.config.skip_pip = True
        hass.config_entries = config_entries.ConfigEntries(hass, {})
        await loader.async_get_custom_components(hass)
        await bootstrap.async_load_base_functionality(hass)
        await async_setup_component(hass, "network", {})

        self.log = Logger()
        self.offline = False

        async def exchange(client, frame):
            if self.offline:
                raise CannotConnect("test outage")
            return await self.log.exchange(frame)

        self.enterContext(patch.object(ElinterClient, "_exchange", exchange))
        real_sleep = asyncio.sleep
        self.enterContext(
            patch(
                "custom_components.sunsynk_local.driver.api.asyncio.sleep",
                lambda _: real_sleep(0),
            )
        )

    async def asyncTearDown(self):
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if entry.state is config_entries.ConfigEntryState.LOADED:
                await self.hass.config_entries.async_unload(entry.entry_id)

    async def add(self, host=HOST):
        flow = self.hass.config_entries.flow
        form = await flow.async_init(DOMAIN, context={"source": "user"})
        result = await flow.async_configure(
            form["flow_id"], {"host": host, "address": 1}
        )
        await self.hass.async_block_till_done()
        return result

    async def options(self, entry, **changes):
        flow = self.hass.config_entries.options
        form = await flow.async_init(entry.entry_id)
        values = {"poll_interval": 30, "live_interval": "0", "allow_changes": False}
        result = await flow.async_configure(form["flow_id"], values | changes)
        await self.hass.async_block_till_done()
        self.assertEqual(result["type"], "create_entry", result)

    def controls(self):
        return [s for kind in CONTROL_KINDS for s in self.hass.states.async_all(kind)]

    def state(self, name):
        found = [s for s in self.hass.states.async_all() if s.entity_id.endswith(name)]
        self.assertEqual(len(found), 1, (name, found))
        return found[0]

    async def call(self, kind, action, name, **data):
        await self.hass.services.async_call(
            kind,
            action,
            {"entity_id": self.state(name).entity_id, **data},
            blocking=True,
        )

    async def test_reads_only_when_first_added(self):
        result = await self.add()
        self.assertEqual(result["type"], "create_entry", result)
        entry = result["result"]
        self.assertEqual(entry.state, config_entries.ConfigEntryState.LOADED)
        self.assertEqual(self.state("_battery_soc").state, "65")
        self.assertEqual(self.state("_pv_power").state, "229")
        self.assertEqual(self.state("_grid_export_power").state, "51")
        self.assertEqual(self.state("_rated_power").state, "8000.0")
        slots = self.state("sensor.sunsynk_local_timer").attributes["slots"]
        self.assertEqual([s["soc"] for s in slots], [10, 90, 90, 90, 90, 90])
        self.assertEqual(self.controls(), [])
        self.assertEqual(self.log.writes, [])
        again = await self.add()
        self.assertEqual(again["reason"], "already_configured")

    async def test_every_name_is_translated(self):
        entry = (await self.add())["result"]
        await self.options(entry, allow_changes=True)
        folder = Path(__file__).parents[1] / "custom_components" / DOMAIN
        names = json.loads((folder / "strings.json").read_text())
        self.assertEqual(
            names, json.loads((folder / "translations" / "en.json").read_text())
        )
        from homeassistant.helpers import entity_registry as er

        rows = er.async_entries_for_config_entry(
            er.async_get(self.hass), entry.entry_id
        )
        used = {(r.domain, r.translation_key) for r in rows}
        known = {(kind, key) for kind, keys in names["entity"].items() for key in keys}
        self.assertEqual(used, known)

    async def test_turn_changes_on_use_them_and_turn_them_off(self):
        entry = (await self.add())["result"]
        await self.options(entry, allow_changes=True)
        self.assertEqual(len(self.controls()), 4, self.controls())
        self.assertEqual(self.log.writes, [])
        self.assertEqual(self.state("_slot_1_target").attributes["min"], 10)
        self.assertEqual(self.state("_slot_1_target").attributes["max"], 100)
        await self.call("number", "set_value", "_slot_1_target", value=90)
        await self.call("number", "set_value", "_slot_6_target", value=100)
        await self.call(
            "number", "set_value", "number.sunsynk_local_max_charge_current", value=100
        )
        await self.call(
            "select", "select_option", "_slot_1_charge_source", option="Off"
        )
        self.assertEqual(self.log.writes, [(268, 90), (273, 100), (210, 100), (274, 0)])
        self.assertEqual(self.state("_slot_1_target").state, "90")
        self.assertEqual(self.state("_slot_1_charge_source").state, "Off")
        self.assertFalse(
            self.state("sensor.sunsynk_local_timer").attributes["slots"][0][
                "grid_charge"
            ]
        )
        with self.assertRaises(HomeAssistantError):
            await self.call("number", "set_value", "_slot_1_target", value=5)
        self.assertEqual(len(self.log.writes), 4)
        await self.options(entry)
        self.assertEqual(self.controls(), [])

    async def test_outage_and_recovery(self):
        entry = (await self.add())["result"]
        await self.options(entry, allow_changes=True)
        coordinator = entry.runtime_data
        self.offline = True
        await coordinator.async_refresh()
        self.assertEqual(self.state("_battery_soc").state, "unavailable")
        self.assertEqual(self.state("_slot_1_target").state, "unavailable")
        # Home Assistant skips unavailable controls, so nothing is sent.
        await self.call("number", "set_value", "_slot_1_target", value=90)
        self.assertEqual(self.log.writes, [])
        self.assertEqual(coordinator.update_interval.total_seconds(), 5)
        self.offline = False
        await coordinator.async_refresh()
        self.assertEqual(self.state("_battery_soc").state, "65")
        self.assertEqual(self.state("_slot_1_target").state, "10")
        self.assertEqual(coordinator.update_interval.total_seconds(), 30)

    async def test_unconfirmed_change_is_an_error(self):
        entry = (await self.add())["result"]
        await self.options(entry, allow_changes=True)
        self.log.ignore_writes = True
        with self.assertRaises(HomeAssistantError):
            await self.call("number", "set_value", "_slot_1_target", value=90)
        await self.hass.async_block_till_done()
        self.assertEqual(self.log.writes, [(268, 90)])
        await entry.runtime_data.async_refresh()
        self.assertEqual(self.state("_slot_1_target").state, "10")

    async def test_different_inverter_raises_a_repair(self):
        entry = (await self.add())["result"]
        self.log.registers[3] = 0x4154
        await entry.runtime_data.async_refresh()
        registry = ir.async_get(self.hass)
        issue = f"wrong_inverter_{entry.entry_id}"
        self.assertIsNotNone(registry.async_get_issue(DOMAIN, issue))
        self.assertEqual(self.state("_battery_soc").state, "unavailable")

    async def test_bad_addresses(self):
        for host in ("8.8.8.8", "http://192.0.2.1", "nonsense"):
            result = await self.add(host)
            self.assertEqual(result["errors"], {"host": "invalid_host"}, host)
        self.offline = True
        result = await self.add()
        self.assertEqual(result["errors"], {"base": "cannot_connect"})

    async def test_diagnostics_have_nothing_private(self):
        entry = (await self.add())["result"]
        shown = repr(await async_get_config_entry_diagnostics(self.hass, entry))
        for private in (HOST, entry.unique_id, "TESTABC123"):
            self.assertNotIn(private, shown)

    async def test_unload(self):
        entry = (await self.add())["result"]
        session = entry.runtime_data.client.session
        self.assertTrue(await self.hass.config_entries.async_unload(entry.entry_id))
        self.assertTrue(session.closed)

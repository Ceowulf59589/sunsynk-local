"""Changes: only four settings, checked first, sent once, read back."""

import unittest
from unittest.mock import patch

from logger_sim import PAIR, Logger

from custom_components.sunsynk_local.driver.api import ElinterClient, WrongInverter
from custom_components.sunsynk_local.driver.controls import (
    CONTROLS,
    Control,
    Unconfirmed,
    control_frame,
)
from custom_components.sunsynk_local.driver.protocol import ProtocolError

# setting: (register, value now, new value, word expected in the register)
CHANGES = {
    "slot1_target": (268, 10, 90, 90),
    "slot6_target": (273, 90, 100, 100),
    "slot1_charge_source": (274, "Grid and generator", "Off", 0),
    "max_charge_current": (210, 0, 100, 100),
}


class Controls(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.log = Logger()
        self.client = self.reader(allow_changes=True)
        self.enterContext(patch("asyncio.sleep"))

    def reader(self, **kwargs):
        client = ElinterClient(None, "192.0.2.1", **kwargs)
        client._exchange = self.log.exchange
        return client

    async def test_exactly_these_four(self):
        self.assertEqual(set(CONTROLS), set(CHANGES))

    async def test_each_change_touches_one_register(self):
        await self.client.snapshot(PAIR)
        for key, (register, now, new, word) in CHANGES.items():
            with self.subTest(key):
                before = dict(self.log.registers)
                self.assertEqual(self.client.control_value(key), now)
                self.log.writes.clear()
                self.assertTrue(await self.client.set_control(PAIR, key, new, now))
                self.assertEqual(self.log.writes, [(register, word)])
                self.assertEqual(self.client.control_value(key), new)
                changed = {i for i, v in self.log.registers.items() if v != before[i]}
                self.assertEqual(changed, {register})

    async def test_every_charge_source_keeps_the_other_bits(self):
        self.log.registers[274] = 0b1010111
        await self.client.snapshot(PAIR)
        now = "Grid and generator"
        for bits, option in enumerate(CONTROLS["slot1_charge_source"].options):
            await self.client.set_control(PAIR, "slot1_charge_source", option, now)
            self.assertEqual(self.log.registers[274], 0b1010100 | bits)
            now = option

    async def test_off_by_default(self):
        client = self.reader()
        await client.snapshot(PAIR)
        self.assertFalse(client.enabled)
        with self.assertRaises(PermissionError):
            await client.set_control(PAIR, "slot1_target", 90, 10)
        self.assertFalse(self.log.writes)

    async def test_refuse_bad_values(self):
        await self.client.snapshot(PAIR)
        for key, now, bad in [
            ("max_charge_current", 0, 186),
            ("max_charge_current", 0, -1),
            ("max_charge_current", 0, 50.5),
            ("max_charge_current", 0, True),
            ("max_charge_current", 0, "100"),
            ("max_charge_current", 0, float("nan")),
            ("max_charge_current", 0, float("inf")),
            ("slot1_target", 10, 9),  # below the battery's low level
            ("slot1_target", 10, 101),
            ("slot6_target", 90, 101),
            ("slot1_charge_source", "Grid and generator", "Sell"),
        ]:
            with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                await self.client.set_control(PAIR, key, bad, now)
        self.assertFalse(self.log.writes)

    async def test_refuse_a_bigger_inverter(self):
        for watts, allowed in [(8000, True), (8001, False), (16000, False)]:
            raw = watts * 10
            self.log.registers.update({16: raw & 65535, 17: raw >> 16})
            await self.client.snapshot(PAIR)
            now = self.client.control_value("max_charge_current")
            self.assertEqual(now is not None, allowed)
            if not allowed:
                with self.assertRaises(ValueError):
                    await self.client.set_control(PAIR, "max_charge_current", 100, 0)
        self.assertFalse(self.log.writes)

    async def test_refuse_the_wrong_inverter(self):
        await self.client.snapshot(PAIR)
        self.log.registers[3] = 0x4154
        with self.assertRaises(WrongInverter):
            await self.client.set_control(PAIR, "max_charge_current", 100, 0)
        self.assertFalse(self.log.writes)

    async def test_refuse_if_something_else_changed_it(self):
        await self.client.snapshot(PAIR)
        self.log.registers[210] = 50
        with self.assertRaises(ProtocolError):
            await self.client.set_control(PAIR, "max_charge_current", 100, 0)
        self.assertFalse(self.log.writes)

    async def test_no_write_when_already_right(self):
        await self.client.snapshot(PAIR)
        await self.client.set_control(PAIR, "slot1_target", 10, 10)
        self.assertFalse(self.log.writes)

    async def test_lost_reply_is_checked_but_never_resent(self):
        await self.client.snapshot(PAIR)
        self.log.drop_ack = True
        self.assertFalse(
            await self.client.set_control(PAIR, "max_charge_current", 100, 0)
        )
        self.assertEqual(len(self.log.writes), 1)
        self.assertEqual(self.client.control_value("max_charge_current"), 100)

    async def test_ignored_change_is_reported(self):
        await self.client.snapshot(PAIR)
        self.log.ignore_writes = True
        with self.assertRaises(Unconfirmed):
            await self.client.set_control(PAIR, "max_charge_current", 100, 0)
        self.assertEqual(len(self.log.writes), 1)
        self.assertIsNone(self.client.control_value("max_charge_current"))

    async def test_only_known_controls_can_be_framed(self):
        rogue = Control("grid_mode", "Grid mode", 184, "number")
        with self.assertRaises(ValueError):
            control_frame(1, rogue, 1)

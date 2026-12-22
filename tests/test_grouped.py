"""Grouped reads must preserve identity, control values and full timestamps."""

import unittest
from unittest.mock import Mock, patch

from logger_sim import PAIR, Logger

from custom_components.sunsynk_local.driver.api import ElinterClient, WrongInverter
from custom_components.sunsynk_local.driver.controls import CONTROLS
from custom_components.sunsynk_local.driver.protocol import (
    ProtocolError,
    UnsupportedLength,
    UnsupportedRange,
)


class Grouped(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.log = Logger()
        self.client = self.reader(grouped=True)

    def reader(self, **kwargs):
        client = ElinterClient(None, "192.0.2.1", **kwargs)
        client._exchange = self.log.exchange
        return client

    async def test_full_then_live_then_full(self):
        _, full = await self.client.snapshot(PAIR, live=True)
        self.assertEqual(self.log.reads, 3)
        self.assertEqual(len(full), 64)
        self.log.registers.update({184: 72, 190: 403, 256: 3300})
        _, live = await self.client.snapshot(PAIR, live=True)
        self.assertEqual(self.log.reads, 5)
        self.assertEqual(live["battery_soc"], 72)
        self.assertEqual(live["battery_power"], 403)
        self.assertEqual(live["timer"], full["timer"])
        self.assertEqual(live["last_report"], full["last_report"])
        _, updated = await self.client.snapshot(PAIR)
        self.assertEqual(self.log.reads, 8)
        self.assertGreater(updated["last_report"], full["last_report"])
        self.assertEqual(updated["timer"][0]["power_w"], 3300)

    async def test_parity_with_every_control(self):
        old = self.reader(grouped=False, allow_changes=True)
        new = self.reader(grouped=True, allow_changes=True)
        _, a = await old.snapshot(PAIR)
        _, b = await new.snapshot(PAIR)
        a.pop("last_report")
        b.pop("last_report")
        self.assertEqual(a, b)
        for key in CONTROLS:
            self.assertEqual(new.control_value(key), old.control_value(key), key)
        await new.set_control(PAIR, "slot1_target", 50, 10)
        _, values = await new.snapshot(PAIR, live=True)
        self.assertEqual(values["timer"][0]["soc"], 50)
        self.assertEqual(len(self.log.writes), 1)

    async def test_only_explicit_rejections_switch_to_small_reads(self):
        for error in (UnsupportedRange, UnsupportedLength):
            client = self.reader(grouped=True)

            async def reject(frame, error=error):
                if int.from_bytes(frame[4:6]) > 21:
                    raise error()
                return await self.log.exchange(frame)

            client._exchange = reject
            _, data = await client.snapshot(PAIR)
            self.assertFalse(client.grouped)
            self.assertEqual(data["battery_soc"], 65)
            before = self.log.reads
            await client.snapshot(PAIR, live=True)
            self.assertEqual(self.log.reads - before, 16)

    async def test_busy_restarts_with_complete_data(self):
        await self.client.snapshot(PAIR)
        self.client.on_snapshot_busy = Mock()
        self.log.busy_at = {5}
        self.log.registers[256] = 3700
        with patch("asyncio.sleep"):
            _, data = await self.client.snapshot(PAIR, live=True)
        self.client.on_snapshot_busy.assert_called_once_with()
        self.assertEqual(self.log.reads, 8)
        self.assertEqual(self.client.busy_recoveries, 1)
        self.assertEqual(data["timer"][0]["power_w"], 3700)

    async def test_recheck_controls_after_waiting_for_poll(self):
        client = self.reader(grouped=True, allow_changes=True)
        await client.snapshot(PAIR)
        with self.assertRaises(PermissionError):
            await client.set_control(PAIR, "slot1_target", 50, 10, ready=lambda: False)
        self.assertFalse(self.log.writes)
        self.assertEqual(self.log.reads, 3)

    async def test_reject_invalid_data_and_identity(self):
        await self.client.snapshot(PAIR)
        self.log.registers[184] = 150
        with self.assertRaises(ProtocolError):
            await self.client.snapshot(PAIR, live=True)
        self.assertEqual(self.client.registers[184], 65)
        self.log.registers[3] = 0x4154
        for live in (True, False):
            with self.assertRaises(WrongInverter):
                await self.client.snapshot(PAIR, live=live)
        self.assertEqual(self.log.reads, 7)
        self.assertTrue(self.client.grouped)

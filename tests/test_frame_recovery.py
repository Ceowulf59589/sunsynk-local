"""Recover from damaged reads without retrying commands or trusting partial replies."""

import unittest
from unittest.mock import call, patch

from logger_sim import PAIR, Logger

from custom_components.sunsynk_local.driver.api import ElinterClient, WrongInverter
from custom_components.sunsynk_local.driver.protocol import ProtocolError, crc16


class FrameRecovery(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.logger = Logger()
        self.client = ElinterClient(None, "192.0.2.1", allow_changes=True)
        self.client._exchange = self.exchange
        self.faults = {}
        self.sleep = self.enterContext(patch("asyncio.sleep"))

    async def exchange(self, request):
        reply = await self.logger.exchange(request)
        if request[1] == 3:
            damage = self.faults.get(self.logger.reads)
            if damage:
                return damage(reply)
        return reply

    async def test_retry_short_and_corrupt_responses_in_one_block(self):
        self.faults = {
            2: lambda data: data[:3],
            3: lambda data: data[:-1] + bytes([data[-1] ^ 1]),
        }
        _, snapshot = await self.client.snapshot(PAIR)
        self.assertEqual(snapshot["battery_soc"], 65)
        self.assertEqual(self.logger.reads, 5)
        self.assertEqual(self.sleep.await_args_list, [call(1), call(3)])
        self.assertEqual(self.client.retries, 2)
        self.assertEqual(self.client.damaged_frames, 2)

    async def test_live_retry_preserves_full_report_time(self):
        _, full = await self.client.snapshot(PAIR)
        self.logger.registers[184] = 73
        self.faults = {4: lambda data: b""}
        _, live = await self.client.snapshot(PAIR, live=True)
        self.assertEqual(live["last_report"], full["last_report"])
        self.assertEqual(live["battery_soc"], 73)
        self.assertEqual(self.client.retries, 1)

    async def test_exhausted_retries_never_commit_partial_snapshot(self):
        await self.client.snapshot(PAIR)
        before = self.client.last_full
        self.logger.registers[184] = 73
        self.faults = dict.fromkeys([6, 7, 8], lambda data: data[:-2])
        with self.assertRaises(ProtocolError):
            await self.client.snapshot(PAIR)
        self.assertEqual(self.client.last_full, before)
        self.assertEqual(self.client.registers[184], 65)
        self.assertEqual(self.logger.reads, 8)
        self.assertEqual(self.client.damaged_frames, 3)

    async def test_valid_checksum_wrong_unit_fails_immediately(self):
        def wrong_unit(reply):
            payload = b"\x02" + reply[1:-2]
            return payload + crc16(payload).to_bytes(2, "little")

        self.faults = {1: wrong_unit}
        with self.assertRaisesRegex(ProtocolError, "unit ID"):
            await self.client.snapshot(PAIR)
        self.assertEqual(self.client.retries, 0)

    async def test_identity_still_checked_after_recovery(self):
        self.logger.registers[3] = 0x4154
        self.faults = {1: lambda data: b""}
        with self.assertRaises(WrongInverter):
            await self.client.snapshot(PAIR)
        self.assertEqual(self.logger.reads, 2)

    async def test_damaged_readback_retries_only_the_read(self):
        # Reads 1 to 4: identity, rating, setting, identity. The fifth is the check.
        self.faults = {5: lambda data: data[:2]}
        await self.client.set_control(PAIR, "max_charge_current", 100, 0)
        self.assertEqual(self.logger.writes, [(210, 100)])
        self.assertEqual(self.logger.reads, 6)
        self.assertEqual(self.client.registers[210], 100)

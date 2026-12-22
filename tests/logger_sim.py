"""A pretend dongle and 8 kW inverter. Made-up serial number and readings."""

import struct
from hashlib import sha256

from custom_components.sunsynk_local.driver.api import LoggerBusy
from custom_components.sunsynk_local.driver.protocol import crc16

SERIAL = b"TESTABC123"
PAIR = sha256(SERIAL).hexdigest()


class Logger:
    def __init__(self):
        reg = self.registers = dict.fromkeys(range(326), 0)
        reg.update(
            {
                0: 3,
                16: 80000 & 65535,
                17: 80000 >> 16,
                22: 0x1A0C,
                23: 0x160A,
                24: 0x0002,
                59: 2,
                184: 65,
                182: 1195,
                186: 129,
                187: 100,
                190: 1347,
                172: 65536 - 51,
                194: 1,
                210: 0,
                211: 180,
                217: 5,
                218: 10,
                219: 10,
                230: 100,
                232: 1,
                243: 1,
                244: 2,
                247: 1,
                248: 1,
            }
        )
        reg.update(enumerate(struct.unpack(">5H", SERIAL), 3))
        # Slots 2 to 6 all start at 23:30, as on the real inverter.
        for start, values in [
            (250, [530, 2330, 2330, 2330, 2330, 2330]),
            (256, [8000, 5400, 5400, 5400, 5400, 5400]),
            (268, [10, 90, 90, 90, 90, 90]),
            (274, [3, 1, 1, 1, 1, 1]),
        ]:
            reg.update(enumerate(values, start))
        self.writes = []
        self.reads = 0
        self.busy_at = set()
        self.drop_ack = False
        self.ignore_writes = False

    async def exchange(self, frame):
        assert not crc16(frame)
        address, function, start, count = struct.unpack(">BBHH", frame[:6])
        assert address == 1
        if function == 3:
            self.reads += 1
            if self.reads in self.busy_at:
                raise LoggerBusy
            values = [self.registers[i] for i in range(start, start + count)]
            payload = bytes([1, 3, count * 2]) + struct.pack(f">{count}H", *values)
        else:
            assert function == 16
            assert count == 1
            assert frame[6] == 2
            (word,) = struct.unpack(">H", frame[7:-2])
            self.writes.append((start, word))
            if not self.ignore_writes:
                self.registers[start] = word
            if self.drop_ack:
                raise LoggerBusy
            payload = frame[:6]
        return payload + crc16(payload).to_bytes(2, "little")

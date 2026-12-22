"""The only four settings this integration can change."""

import struct
from dataclasses import dataclass
from math import isfinite

from .const import MAX_RATED_WATTS
from .protocol import ProtocolError, crc16

CHARGE_BITS = 3
BATTERY_LOW = 219


class Unconfirmed(ProtocolError):
    """A change was sent but the inverter didn't confirm it."""


def rating(registers):
    """Rated watts. Refuse anything this wasn't checked against."""
    low, high = registers[16], registers[17]
    watts = (high << 16 | low) / 10
    if low == 65535 or not 1 <= watts <= MAX_RATED_WATTS:
        raise ValueError("Unsupported inverter rating")
    return int(watts)


@dataclass(frozen=True)
class Control:
    key: str
    name: str
    register: int
    platform: str
    unit: str = ""
    maximum: int = 100
    # Register holding the lowest value allowed, if there is one.
    minimum_from: int | None = None
    options: tuple[str, ...] = ()

    @property
    def dependencies(self):
        return () if self.minimum_from is None else (self.minimum_from,)

    def bounds(self, reg):
        lowest = 0 if self.minimum_from is None else reg[self.minimum_from]
        if not 0 <= lowest <= self.maximum:
            raise ValueError("Invalid inverter limits")
        return lowest, self.maximum

    def read(self, reg):
        raw = reg[self.register]
        if raw == 65535:
            raise ValueError("Setting unavailable")
        if self.options:
            return self.options[raw & CHARGE_BITS]
        low, high = self.bounds(reg)
        if not low <= raw <= high:
            raise ValueError("Setting outside supported range")
        return raw

    def encode(self, value, reg):
        """Check a new value and return the register word for it."""
        if self.options:
            if value not in self.options:
                raise ValueError("Unsupported selection")
            # The other bits in this register belong to other settings.
            return (reg[self.register] & ~CHARGE_BITS) | self.options.index(value)
        if type(value) not in (int, float) or not isfinite(value):
            raise ValueError("Expected a number")
        low, high = self.bounds(reg)
        if not low <= value <= high:
            raise ValueError("Outside inverter limits")
        if value != int(value):
            raise ValueError("Use a whole number")
        return int(value)


CONTROLS = {
    c.key: c
    for c in (
        Control(
            "slot1_target",
            "Slot 1 target",
            268,
            "number",
            "%",
            minimum_from=BATTERY_LOW,
        ),
        Control(
            "slot6_target",
            "Slot 6 target",
            273,
            "number",
            "%",
            minimum_from=BATTERY_LOW,
        ),
        Control(
            "slot1_charge_source",
            "Slot 1 charge source",
            274,
            "select",
            options=("Off", "Grid", "Generator", "Grid and generator"),
        ),
        Control(
            "max_charge_current", "Max charge current", 210, "number", "A", maximum=185
        ),
    )
}


def control_frame(address, control, word):
    """Build a write for exactly one register of one known control."""
    if CONTROLS.get(control.key) is not control:
        raise ValueError("Unsupported control")
    payload = struct.pack(">BBHHBH", address, 16, control.register, 1, 2, word)
    return payload + crc16(payload).to_bytes(2, "little")

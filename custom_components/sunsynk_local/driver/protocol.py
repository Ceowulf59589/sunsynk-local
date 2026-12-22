# Adapted from jayburkard/ha-solark-local. See LICENSE-solark.txt.
"""E-Linter register reads and numeric conversions."""

import ipaddress
import struct
from dataclasses import dataclass


def normalize_host(value: str) -> str:
    """Accept an IP address, without a scheme, port, credentials, or URL path."""
    address = ipaddress.ip_address(value.strip())
    if (
        address.is_unspecified
        or address.is_multicast
        or address.is_loopback
        or address.is_link_local
        or not address.is_private
        or address.version != 4
    ):
        raise ValueError("Enter a unicast IP address")
    return str(address)


class ProtocolError(Exception):
    pass


class DamagedFrame(ProtocolError):
    """The register reply was incomplete or failed its checksum."""


class UnsupportedRange(ProtocolError):
    pass


class UnsupportedLength(ProtocolError):
    pass


def crc16(data: bytes) -> int:
    """CRC-16/MODBUS, with a zero residue when the checksum is included."""
    remainder = 0xFFFF
    for octet in data:
        remainder ^= octet
        for _ in range(8):
            remainder, bit = divmod(remainder, 2)
            if bit:
                remainder ^= 0xA001
    return remainder


def read_frame(address: int, start: int, count: int) -> bytes:
    if (
        address not in range(1, 248)
        or count not in range(1, 126)
        or start < 0
        or start + count > 65536
    ):
        raise ValueError("Invalid register read")
    request = bytes([address, 3]) + start.to_bytes(2) + count.to_bytes(2)
    return request + crc16(request).to_bytes(2, "little")


def decode_response(frame: bytes, address: int, count: int) -> list[int]:
    if len(frame) < 5 or crc16(frame):
        raise DamagedFrame("Truncated frame or invalid checksum")
    unit, function, size = frame[:3]
    if unit != address:
        raise ProtocolError("Unexpected unit ID")
    if function == 0x83 and len(frame) == 5:
        if size == 2:
            raise UnsupportedRange("Illegal data address")
        if size == 3:
            raise UnsupportedLength("Illegal read length")
        raise ProtocolError(f"Register read refused ({size})")
    payload = memoryview(frame)[3:-2]
    if function != 3 or len(payload) != size or size != 2 * count:
        raise ProtocolError("Invalid register response")
    return [value for (value,) in struct.iter_unpack(">H", payload)]


@dataclass(frozen=True)
class Sensor:
    key: str
    name: str
    register: int | tuple[int, int] | None
    unit: str | None
    device_class: str | None
    scale: float = 1
    signed: bool = False
    offset: float = 0
    state_class: str | None = "measurement"

    def read(self, registers):
        """Combine low and high words before applying the engineering scale."""
        address = self.register
        if address is None:
            raise ValueError("Calculated field")
        words = address if isinstance(address, tuple) else (address,)
        if self.state_class is None and any(
            registers.get(i, 65535) == 65535 for i in words
        ):
            return None
        raw = sum(registers[i] << (16 * n) for n, i in enumerate(words))
        if self.device_class == "temperature" and raw in (0, 65535):
            return None
        if self.signed and raw >= 32768:
            raw -= 65536
        return round(raw * self.scale + self.offset, 3)

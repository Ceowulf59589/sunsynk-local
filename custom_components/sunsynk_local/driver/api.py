# Adapted from jayburkard/ha-solark-local. See LICENSE-solark.txt.
"""Talk to the inverter through its E-Linter dongle, over the home network."""

import asyncio
import json
import struct
from datetime import UTC, datetime
from hashlib import sha256

import aiohttp

from .controls import CONTROLS, Unconfirmed, control_frame, rating
from .profiles import EXTRAS, RANGES, decode
from .protocol import (
    DamagedFrame,
    ProtocolError,
    UnsupportedLength,
    UnsupportedRange,
    crc16,
    decode_response,
    normalize_host,
    read_frame,
)


class CannotConnect(Exception):
    """The adapter could not be reached."""


class InvalidEnvelope(ProtocolError):
    """No usable HTTP payload from the logger."""


class LoggerBusy(InvalidEnvelope):
    """The logger answered but could not serve a register request yet."""


class WrongInverter(Exception):
    """The configured address now points to a different inverter."""


MAX_RESPONSE = 4096
POLL_TIMEOUT = 40
BUSY_GRACE = 20


async def response_frame(response: aiohttp.ClientResponse) -> bytes:
    if response.status in (502, 503, 504):
        raise CannotConnect(f"Temporary HTTP error {response.status}")
    if response.status != 200:
        raise ProtocolError(f"Logger returned HTTP {response.status}")
    raw = bytearray()
    async for chunk in response.content.iter_chunked(MAX_RESPONSE):
        raw.extend(chunk)
        if len(raw) > MAX_RESPONSE:
            raise ProtocolError("Logger response too large")
    try:
        if raw.strip().lower() == b"busy":
            raise LoggerBusy("Logger busy")
        obj = json.loads(raw)
        if isinstance(obj, dict) and isinstance(obj.get("data"), str):
            if "busy" in obj["data"].casefold():
                raise LoggerBusy("Logger busy")
            return bytes.fromhex(obj["data"])
    except (ValueError, RecursionError):
        pass
    raise InvalidEnvelope("Invalid logger response")


class ElinterClient:
    """Use an injected HA session; serialize complete transactions for this client."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        address=1,
        *,
        port=80,
        delay=0.4,
        grouped=True,
        allow_changes=False,
        timeout=4,
        on_snapshot_busy=None,
    ):
        self.host = normalize_host(host)
        read_frame(address, 3, 5)  # Check the address before any I/O.
        self.enabled = frozenset(CONTROLS) if allow_changes is True else frozenset()
        self.registers = {}
        self.grouped = grouped
        self.last_full = None
        self.requests = 0
        self.address = address
        self.session, self.delay = session, delay
        self.on_snapshot_busy = on_snapshot_busy
        self.timeout = aiohttp.ClientTimeout(total=timeout)
        self.unsupported = set()
        self.retries = 0
        self.damaged_frames = 0
        self.busy_responses = 0
        self.busy_recoveries = 0
        self.url = f"http://{self.host}:{port}/fdbg.cgi"
        self._lock = asyncio.Lock()

    async def _read(self, start: int, count: int) -> list[int]:
        request = read_frame(self.address, start, count)
        reply = await self._exchange(request)
        try:
            return decode_response(reply, self.address, count)
        except DamagedFrame:
            self.damaged_frames += 1
            raise

    async def _exchange(self, request: bytes) -> bytes:
        self.requests += 1
        body = b'{"data":"' + request.hex(" ").upper().encode("ascii") + b'"}'
        try:
            async with self.session.post(
                self.url,
                data=body,
                timeout=self.timeout,
                headers={
                    "Connection": "close",
                    "Content-Type": "application/octet-stream",
                },
                allow_redirects=False,
            ) as response:
                return await response_frame(response)
        except LoggerBusy:
            self.busy_responses += 1
            raise
        except (aiohttp.ClientError, TimeoutError) as error:
            raise CannotConnect(
                f"{type(error).__name__} at register {int.from_bytes(request[2:4], 'big')}"
            ) from error
        finally:
            await asyncio.sleep(self.delay)

    async def _read_block(
        self, start: int, count: int, *, in_snapshot: bool = False
    ) -> list[int]:
        """Retry transient read failures within the shared poll deadline."""
        for pause, busy_pause in ((1, 5), (3, 10)):
            try:
                return await self._read(start, count)
            except (CannotConnect, InvalidEnvelope, DamagedFrame) as err:
                if in_snapshot and isinstance(err, LoggerBusy):
                    raise
                await asyncio.sleep(
                    busy_pause if isinstance(err, LoggerBusy) else pause
                )
                self.retries += 1
        return await self._read(start, count)

    async def snapshot(self, expected_id: str | None = None, *, live=False):
        """Only return complete readings from the paired inverter."""
        async with self._lock, asyncio.timeout(POLL_TIMEOUT) as deadline:
            try:
                if self.grouped:
                    return await self._grouped_snapshot(expected_id, live)
                expected_id = await self._identity(expected_id)
                return await self._read_snapshot(expected_id)
            except LoggerBusy:
                if self.on_snapshot_busy is not None:
                    self.on_snapshot_busy()
                # A late busy period can leave too little time to re-read the whole set.
                deadline.reschedule(deadline.when() + BUSY_GRACE)
                await asyncio.sleep(5)
            if self.grouped:
                result = await self._grouped_snapshot(expected_id, False)
            else:
                identity = await self._identity(expected_id)
                result = await self._read_snapshot(identity)
            self.busy_recoveries += 1
            return result

    async def _identity(self, expected_id: str | None) -> str:
        return self._check_identity(await self._read_block(0, 8), expected_id)

    def _check_identity(self, identity, expected_id):
        if identity[0] not in (3, 0x103):
            raise ProtocolError("Unexpected inverter type")
        serial = struct.pack(">5H", *identity[-5:]).strip(b"\x00 ")
        if not serial.isalnum() or len(serial) < 5 or len(set(serial)) < 2:
            raise ProtocolError("Invalid inverter identity")
        unique_id = sha256(serial).hexdigest()
        if expected_id is not None and unique_id != expected_id:
            raise WrongInverter("The inverter at this address has changed")
        return unique_id

    async def _grouped_snapshot(self, expected_id, live):
        live = bool(live and expected_id and self.last_full and self.registers)
        registers = self.registers.copy() if live else {}
        try:
            first = await self._read_block(0, 8 if live else 113, in_snapshot=True)
            expected_id = self._check_identity(first[:8], expected_id)
            registers.update(enumerate(first))
            power = await self._read_block(150, 45, in_snapshot=True)
            registers.update(enumerate(power, 150))
            if not live:
                settings = await self._read_block(204, 112, in_snapshot=True)
                registers.update(enumerate(settings, 204))
        except (UnsupportedRange, UnsupportedLength):
            self.grouped = False
            identity = await self._identity(expected_id)
            return await self._read_snapshot(identity)

        if live:
            return self._commit_snapshot(expected_id, registers, True)
        return await self._read_snapshot(expected_id, registers)

    async def _read_snapshot(self, unique_id: str, registers=None):
        if registers is None:
            registers = {}
        for start, count in (*RANGES, *EXTRAS):
            if start in self.unsupported or all(
                i in registers for i in range(start, start + count)
            ):
                continue
            try:
                words = await self._read_block(start, count, in_snapshot=True)
            except UnsupportedRange:
                if (start, count) not in EXTRAS:
                    raise
                self.unsupported.add(start)
                continue
            registers.update(enumerate(words, start))
        return self._commit_snapshot(unique_id, registers, False)

    def _commit_snapshot(self, unique_id, registers, live):
        values = decode(registers)
        self.registers = registers
        if not live:
            self.last_full = datetime.now(UTC)
        values["last_report"] = self.last_full
        return unique_id, values

    def control_value(self, key):
        """The setting as last read, or None if it can't be used."""
        try:
            rating(self.registers)
            return CONTROLS[key].read(self.registers)
        except (ValueError, KeyError):
            return None

    async def set_control(self, expected_id, key, value, previous, *, ready=None):
        """Change one setting. Check everything first, send once, then read it back."""
        if key not in self.enabled or not expected_id:
            raise PermissionError("Changes are turned off")
        control = CONTROLS[key]
        async with self._lock:
            if ready is not None and not ready():
                raise PermissionError("Waiting for a fresh inverter reading")
            await self._identity(expected_id)
            reg = dict(enumerate(await self._read_block(16, 2), 16))
            rating(reg)
            for index in (*control.dependencies, control.register):
                (reg[index],) = await self._read_block(index, 1)
            try:
                current = control.read(reg)
            except ValueError as exc:
                raise ProtocolError("Current setting is unavailable") from exc
            if previous is None or current != previous:
                raise ProtocolError("The setting changed. Refresh and check it")
            word = control.encode(value, reg)
            if reg[control.register] == word:
                self.registers.update(reg)
                return True
            return await self._write_verified(expected_id, control, word, reg)

    async def _write_verified(self, expected_id, control, word, reg):
        frame = control_frame(self.address, control, word)
        try:
            try:
                ack = await self._exchange(frame)
                acknowledged = len(ack) == 8 and ack[:6] == frame[:6] and not crc16(ack)
            except (CannotConnect, ProtocolError):
                acknowledged = False
            if not acknowledged:
                await asyncio.sleep(1)
            await self._identity(expected_id)
            (actual,) = await self._read_block(control.register, 1)
            if actual != word:
                raise ProtocolError("The inverter reads back a different value")
        except (CannotConnect, ProtocolError, WrongInverter, TimeoutError) as exc:
            self.registers.clear()
            self.last_full = None
            raise Unconfirmed(
                "The inverter didn't confirm the change. Check it before trying again"
            ) from exc
        reg[control.register] = actual
        self.registers.update(reg)
        return acknowledged

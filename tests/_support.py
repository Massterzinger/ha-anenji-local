"""Load the Home-Assistant-free modules (protocol, link) without importing HA.

The package __init__ imports Home Assistant, so a placeholder package is
registered first and only the two pure modules are imported from it.
"""

from __future__ import annotations

import asyncio
import importlib
import pathlib
import socket
import sys
import types

PACKAGE_DIR = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "anenji_local"


def load():
    if "anenji_local" not in sys.modules:
        package = types.ModuleType("anenji_local")
        package.__path__ = [str(PACKAGE_DIR)]
        sys.modules["anenji_local"] = package
    protocol = importlib.import_module("anenji_local.protocol")
    link = importlib.import_module("anenji_local.link")
    return protocol, link


protocol, link = load()


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def with_crc(pdu: bytes) -> bytes:
    return pdu + protocol.crc16(pdu).to_bytes(2, "little")


class FakeStick:
    """Answers like the real stick: AT lines and bare Modbus RTU, no envelope."""

    def __init__(self, registers: dict[int, int] | None = None) -> None:
        self.registers = dict(registers or {})
        self.at_values = {"DTUPN": "I0000000000000001"}
        self.write_exception: int | None = None
        self.silent = False
        self.writes: list[tuple[int, int]] = []
        self.reader: asyncio.StreamReader | None = None
        self.writer: asyncio.StreamWriter | None = None
        self._task: asyncio.Task | None = None

    async def connect(self, port: int, local_ip: str = "127.0.0.1") -> None:
        self.reader, self.writer = await asyncio.open_connection(
            "127.0.0.1", port, local_addr=(local_ip, 0)
        )
        self._task = asyncio.get_running_loop().create_task(self._serve())

    async def close(self) -> None:
        if self.writer is not None:
            self.writer.close()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, ConnectionError):
                pass

    def send_raw(self, data: bytes) -> None:
        assert self.writer is not None
        self.writer.write(data)

    async def _serve(self) -> None:
        assert self.reader is not None and self.writer is not None
        buf = b""
        while True:
            chunk = await self.reader.read(1024)
            if not chunk:
                return
            buf += chunk
            while buf:
                reply, buf, complete = self._answer(buf)
                if not complete:
                    break
                if reply and not self.silent:
                    self.writer.write(reply)
            await self.writer.drain()

    def _answer(self, buf: bytes) -> tuple[bytes, bytes, bool]:
        if buf.startswith(b"AT+"):
            end = buf.find(b"\r\n")
            if end < 0:
                return b"", buf, False
            command = buf[3:end].rstrip(b"?").decode()
            return f"AT+{command}:{self.at_values.get(command, '')}\r\n".encode(), buf[end + 2 :], True
        if len(buf) < 8:
            return b"", buf, False
        slave, function = buf[0], buf[1]
        if function == 0x03:
            frame, rest = buf[:8], buf[8:]
            address = int.from_bytes(frame[2:4], "big")
            count = int.from_bytes(frame[4:6], "big")
            words = [self.registers.get(address + i, 0) for i in range(count)]
            data = b"".join(w.to_bytes(2, "big") for w in words)
            return with_crc(bytes([slave, 0x03, len(data)]) + data), rest, True
        if function == 0x10:
            if len(buf) < 7 or len(buf) < 9 + buf[6]:
                return b"", buf, False
            length = 9 + buf[6]
            frame, rest = buf[:length], buf[length:]
            address = int.from_bytes(frame[2:4], "big")
            value = int.from_bytes(frame[7:9], "big")
            if self.write_exception is not None:
                return with_crc(bytes([slave, 0x90, self.write_exception])), rest, True
            self.registers[address] = value
            self.writes.append((address, value))
            return with_crc(bytes([slave, 0x10]) + frame[2:6]), rest, True
        raise AssertionError(f"fake stick got an unexpected frame: {buf.hex()}")


async def wait_for(predicate, timeout: float = 3.0) -> bool:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.02)
    return predicate()

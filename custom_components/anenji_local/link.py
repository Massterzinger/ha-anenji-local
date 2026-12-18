"""TCP listener, UDP announce and the single serialized session to the stick.

No Home Assistant imports, so it can be exercised on its own.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import socket
import time
from collections.abc import Callable

from .protocol import (
    KIND_AT,
    KIND_MODBUS,
    ModbusException,
    ProtocolError,
    build_at_query,
    build_read,
    build_write_one,
    parse_at,
    parse_read,
    parse_write_ack,
    take_frame,
)

_LOGGER = logging.getLogger(__name__)

ANNOUNCE_PORT = 58899
ANSWER_TIMEOUT_S = 15.0
REQUEST_PAUSE_S = 0.1
MAX_BUFFER = 4096
# Announce every 10 s for the first two minutes of an outage, then every 60 s.
FAST_ANNOUNCE_S = 10.0
SLOW_ANNOUNCE_S = 60.0
FAST_ANNOUNCES = 12
# Give a stick that just dropped a moment to redial by itself.
REDIAL_GRACE_S = 5.0


class LinkError(Exception):
    """The stick is not connected, did not answer, or answered nonsense."""


class WriteRefused(LinkError):
    """The inverter understood a write and declined it (a real answer)."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


class Session:
    """One accepted connection from the stick. One request at a time."""

    def __init__(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, slave: int
    ) -> None:
        self._reader = reader
        self._writer = writer
        self._slave = slave
        self._buf = b""
        self._pending: tuple[str, asyncio.Future[bytes]] | None = None
        self._lock = asyncio.Lock()
        self.closed = False
        self.close_reason = ""
        # Filled in by whoever identifies the device on this connection.
        self.identity: object | None = None

    # ── receive side ────────────────────────────────────────────────────
    async def run(self) -> None:
        """Read until the connection ends. Any framing problem ends it."""
        reason = "connection closed by the stick"
        try:
            while not self.closed:
                chunk = await self._reader.read(1024)
                if not chunk:
                    break
                self._buf += chunk
                if len(self._buf) > MAX_BUFFER:
                    raise ProtocolError("receive buffer overflow")
                while True:
                    frame, self._buf = take_frame(self._buf, self._slave)
                    if frame is None:
                        break
                    self._dispatch(frame.kind, frame.raw)
        except ProtocolError as err:
            reason = f"protocol error: {err}"
        except (OSError, ConnectionError) as err:
            reason = f"connection error: {err}"
        finally:
            self.close(reason)

    def _dispatch(self, kind: str, raw: bytes) -> None:
        pending = self._pending
        if pending is None or pending[0] != kind or pending[1].done():
            if kind == KIND_AT:
                _LOGGER.debug("ignoring unsolicited AT line from the stick")
                return
            # A Modbus answer nobody asked for: we can no longer tell which
            # answer belongs to which request.
            raise ProtocolError("unexpected Modbus frame (out of step)")
        pending[1].set_result(raw)

    # ── request side ────────────────────────────────────────────────────
    async def _transact(self, kind: str, payload: bytes) -> bytes:
        async with self._lock:
            if self.closed:
                raise LinkError(f"not connected ({self.close_reason})")
            future: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
            self._pending = (kind, future)
            try:
                self._writer.write(payload)
                await self._writer.drain()
                return await asyncio.wait_for(future, ANSWER_TIMEOUT_S)
            except TimeoutError:
                # A late answer would be taken for the next request's answer.
                self.close("no answer in time")
                raise LinkError("timed out waiting for the inverter") from None
            except (OSError, ConnectionError) as err:
                self.close(f"write failed: {err}")
                raise LinkError(f"write failed: {err}") from err
            finally:
                self._pending = None
                await asyncio.sleep(REQUEST_PAUSE_S)

    async def read_registers(self, address: int, count: int) -> list[int]:
        raw = await self._transact(KIND_MODBUS, build_read(self._slave, address, count))
        try:
            return parse_read(raw, count)
        except ProtocolError as err:
            raise LinkError(str(err)) from err

    async def write_register(self, address: int, value: int) -> None:
        """FC16 write of one register. Raises WriteRefused when declined.
        The acknowledgement does not prove the value; read it back."""
        raw = await self._transact(KIND_MODBUS, build_write_one(self._slave, address, value))
        try:
            acked_address, acked_quantity = parse_write_ack(raw)
        except ModbusException as err:
            raise WriteRefused(err.code, str(err)) from err
        except ProtocolError as err:
            raise LinkError(str(err)) from err
        if acked_address != address or acked_quantity != 1:
            raise LinkError(
                f"write acknowledgement is for register {acked_address} x{acked_quantity}, "
                f"expected {address} x1"
            )

    async def at_query(self, command: str) -> str:
        raw = await self._transact(KIND_AT, build_at_query(command))
        try:
            return parse_at(raw, command)
        except ProtocolError as err:
            raise LinkError(str(err)) from err

    def close(self, reason: str) -> None:
        if self.closed:
            return
        self.closed = True
        self.close_reason = reason
        pending = self._pending
        if pending is not None and not pending[1].done():
            pending[1].set_exception(LinkError(f"connection closed: {reason}"))
        with contextlib.suppress(Exception):
            self._writer.close()


class EybondLink:
    """Listens for the stick and asks it to dial in when it is not connected."""

    def __init__(
        self, stick_ip: str, port: int, slave: int = 1, advertised_ip: str | None = None
    ) -> None:
        self.stick_ip = stick_ip
        self.port = port
        self.slave = slave
        # Overrides auto-detection of the address the stick should dial.
        self.advertised_ip = advertised_ip or None
        self.session: Session | None = None
        self.on_change: Callable[[], None] | None = None
        self._server: asyncio.AbstractServer | None = None
        self._udp: socket.socket | None = None
        self._announce_task: asyncio.Task | None = None
        self._refused: set[str] = set()

    @property
    def connected(self) -> bool:
        return self.session is not None and not self.session.closed

    async def start(self) -> None:
        try:
            self._server = await asyncio.start_server(
                self._handle, host="0.0.0.0", port=self.port, reuse_address=True
            )
        except OSError as err:
            raise LinkError(f"cannot listen on TCP port {self.port}: {err}") from err
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp.setblocking(False)
        self._udp = udp
        self._announce_task = asyncio.get_running_loop().create_task(
            self._announce_loop(), name="anenji_local announce"
        )
        _LOGGER.debug("listening on TCP %s for %s", self.port, self.stick_ip)

    async def stop(self) -> None:
        if self._announce_task is not None:
            self._announce_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._announce_task
            self._announce_task = None
        if self.session is not None:
            self.session.close("integration stopped")
        if self._server is not None:
            self._server.close()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self._server.wait_closed(), 5)
            self._server = None
        if self._udp is not None:
            self._udp.close()
            self._udp = None

    def _notify(self) -> None:
        if self.on_change is not None:
            try:
                self.on_change()
            except Exception:  # noqa: BLE001 - a listener must not kill the link
                _LOGGER.exception("change listener failed")

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        peer_ip = peer[0] if peer else "?"
        if peer_ip != self.stick_ip:
            # Only the configured stick may feed readings in.
            if peer_ip not in self._refused:
                self._refused.add(peer_ip)
                _LOGGER.warning(
                    "refused a connection from %s on port %s: not the configured stick",
                    peer_ip,
                    self.port,
                )
            writer.close()
            return
        if self.session is not None:
            self.session.close("replaced by a new connection from the stick")
        session = Session(reader, writer, self.slave)
        self.session = session
        _LOGGER.info("inverter Wi-Fi stick connected from %s", peer_ip)
        self._notify()
        try:
            await session.run()
        finally:
            if self.session is session:
                self.session = None
                _LOGGER.info("inverter Wi-Fi stick disconnected: %s", session.close_reason)
                self._notify()

    def _local_ip(self) -> str:
        """The address of ours that routes to the stick (no packet is sent)."""
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect((self.stick_ip, ANNOUNCE_PORT))
            return probe.getsockname()[0]
        finally:
            probe.close()

    async def _send_announce(self) -> None:
        if self._udp is None:
            return
        try:
            # Re-read every time, so a change of our own address heals itself.
            our_ip = self.advertised_ip or await asyncio.get_running_loop().run_in_executor(
                None, self._local_ip
            )
            message = f"set>server={our_ip}:{self.port};".encode()
            self._udp.sendto(message, (self.stick_ip, ANNOUNCE_PORT))
            _LOGGER.debug("asked the stick to connect: %s", message)
        except OSError as err:
            _LOGGER.warning("could not reach the stick at %s: %s", self.stick_ip, err)

    async def _announce_loop(self) -> None:
        """Announce only while disconnected: a connected stick that hears an
        announce drops its connection and redials."""
        attempts = 0
        next_at = 0.0
        while True:
            try:
                now = time.monotonic()
                if self.connected:
                    attempts = 0
                    next_at = now + REDIAL_GRACE_S
                elif now >= next_at:
                    await self._send_announce()
                    attempts += 1
                    next_at = now + (
                        FAST_ANNOUNCE_S if attempts <= FAST_ANNOUNCES else SLOW_ANNOUNCE_S
                    )
            except Exception:  # noqa: BLE001 - keep announcing whatever happens
                _LOGGER.exception("announce failed")
                next_at = time.monotonic() + SLOW_ANNOUNCE_S
            await asyncio.sleep(1)

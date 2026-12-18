"""Network tests: a fake stick dials the real listener on the loopback interface.

Standard library only. The foreign-address test needs a second loopback
address (127.0.0.2), which Linux provides; it is skipped elsewhere.
"""

from __future__ import annotations

import asyncio
import socket
import unittest

from _support import FakeStick, free_port, wait_for, with_crc
from _support import link as link_mod


def _second_loopback_available() -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.2", 0))
        return True
    except OSError:
        return False


class LinkTestCase(unittest.IsolatedAsyncioTestCase):
    stick_ip = "127.0.0.1"

    async def asyncSetUp(self) -> None:
        self.port = free_port()
        self.link = link_mod.EybondLink(self.stick_ip, self.port, advertised_ip="127.0.0.1")
        await self.link.start()
        self.stick = FakeStick({171: 0x3700, 184: 1, 333: 500, 332: 1200})

    async def asyncTearDown(self) -> None:
        await self.stick.close()
        await self.link.stop()

    async def connect(self, local_ip: str | None = None) -> None:
        await self.stick.connect(self.port, local_ip or self.stick_ip)
        self.assertTrue(await wait_for(lambda: self.link.connected), "stick never registered")


class Reads(LinkTestCase):
    async def test_at_and_register_reads(self):
        await self.connect()
        session = self.link.session
        self.assertEqual(await session.at_query("DTUPN"), "I0000000000000001")
        self.assertEqual(await session.read_registers(171, 1), [0x3700])
        self.assertEqual(await session.read_registers(332, 2), [1200, 500])

    async def test_change_callback(self):
        events: list[bool] = []
        self.link.on_change = lambda: events.append(self.link.connected)
        await self.connect()
        await self.stick.close()
        self.assertTrue(await wait_for(lambda: not self.link.connected))
        self.assertEqual(events, [True, False])


class Writes(LinkTestCase):
    async def test_write_acknowledged_and_applied(self):
        await self.connect()
        await self.link.session.write_register(333, 300)
        self.assertEqual(self.stick.writes, [(333, 300)])
        self.assertEqual(await self.link.session.read_registers(333, 1), [300])

    async def test_write_refused_carries_the_code(self):
        await self.connect()
        self.stick.write_exception = 0x03
        with self.assertRaises(link_mod.WriteRefused) as ctx:
            await self.link.session.write_register(333, 9999)
        self.assertEqual(ctx.exception.code, 0x03)
        self.assertEqual(self.stick.writes, [])
        # A refusal is a real answer: the connection stays usable.
        self.assertFalse(self.link.session.closed)
        self.assertEqual(await self.link.session.read_registers(333, 1), [500])


class Failures(LinkTestCase):
    async def test_silence_times_out_and_drops_the_connection(self):
        original = link_mod.ANSWER_TIMEOUT_S
        link_mod.ANSWER_TIMEOUT_S = 0.3
        try:
            await self.connect()
            session = self.link.session
            self.stick.silent = True
            with self.assertRaises(link_mod.LinkError):
                await session.read_registers(201, 32)
            self.assertTrue(session.closed)
        finally:
            link_mod.ANSWER_TIMEOUT_S = original

    async def test_unsolicited_modbus_frame_drops_the_connection(self):
        await self.connect()
        session = self.link.session
        self.stick.send_raw(with_crc(bytes([1, 3, 2, 0, 1])))
        self.assertTrue(await wait_for(lambda: session.closed))
        self.assertIn("out of step", session.close_reason)

    async def test_corrupt_frame_drops_the_connection(self):
        await self.connect()
        session = self.link.session
        frame = bytearray(with_crc(bytes([1, 3, 2, 0, 1])))
        frame[-1] ^= 0xFF
        self.stick.send_raw(bytes(frame))
        self.assertTrue(await wait_for(lambda: session.closed))

    async def test_requests_after_close_fail_fast(self):
        await self.connect()
        session = self.link.session
        session.close("test")
        with self.assertRaises(link_mod.LinkError):
            await session.read_registers(201, 1)


@unittest.skipUnless(_second_loopback_available(), "needs 127.0.0.2 (Linux)")
class OnlyTheConfiguredStick(LinkTestCase):
    stick_ip = "127.0.0.2"

    async def test_foreign_address_is_refused(self):
        reader, writer = await asyncio.open_connection(
            "127.0.0.1", self.port, local_addr=("127.0.0.1", 0)
        )
        try:
            # The listener closes it at once: the intruder reads end-of-stream.
            self.assertEqual(await asyncio.wait_for(reader.read(1), 2), b"")
            self.assertFalse(self.link.connected)
        finally:
            writer.close()
        await self.connect("127.0.0.2")
        self.assertEqual(await self.link.session.read_registers(184, 1), [1])


if __name__ == "__main__":
    unittest.main()

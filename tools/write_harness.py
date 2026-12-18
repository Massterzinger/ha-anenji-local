"""Verify the FC16 write path by writing register 333 with the value it ALREADY
holds, then reading it back. Changes nothing on the inverter.

Usage: python3 -I -B write_harness.py <dir containing anenji_local> <stick_ip> [port]
"""
import asyncio
import importlib
import sys
import time
import types

pkg_parent, STICK = sys.argv[1], sys.argv[2]
PORT = int(sys.argv[3]) if len(sys.argv) > 3 else 8899
pkg = types.ModuleType("anenji_local")
pkg.__path__ = [f"{pkg_parent}/anenji_local"]
sys.modules["anenji_local"] = pkg
link_mod = importlib.import_module("anenji_local.link")
proto = importlib.import_module("anenji_local.protocol")

# ── offline codec checks ────────────────────────────────────────────────
req = proto.build_write_one(1, 333, 500)
assert req[:9] == bytes([1, 0x10, 0x01, 0x4D, 0x00, 0x01, 0x02, 0x01, 0xF4]), req.hex()
assert proto.crc16(req[:-2]) == int.from_bytes(req[-2:], "little")
ack_pdu = bytes([1, 0x10, 0x01, 0x4D, 0x00, 0x01])
ack = ack_pdu + proto.crc16(ack_pdu).to_bytes(2, "little")
frame, rest = proto.take_frame(ack, 1)
assert frame is not None and rest == b"" and proto.parse_write_ack(frame.raw) == (333, 1)
exc_pdu = bytes([1, 0x90, 0x03])
exc = exc_pdu + proto.crc16(exc_pdu).to_bytes(2, "little")
frame, _ = proto.take_frame(exc, 1)
try:
    proto.parse_write_ack(frame.raw)
    raise SystemExit("exception frame not detected")
except proto.ModbusException as err:
    assert err.code == 3
for bad in (-1, 0x10000):
    try:
        proto.build_write_one(1, 333, bad)
        raise SystemExit("bounds not checked")
    except proto.ProtocolError:
        pass
print("offline codec checks: OK  request", req.hex())


async def main():
    link = link_mod.EybondLink(STICK, PORT)
    await link.start()
    try:
        t0 = time.monotonic()
        while not link.connected and time.monotonic() - t0 < 120:
            await asyncio.sleep(0.5)
        if not link.connected:
            print("stick did not connect")
            return 1
        s = link.session
        await s.at_query("DTUPN")
        before = (await s.read_registers(333, 1))[0]
        print(f"register 333 holds {before} ({before / 10:.1f} A); writing the SAME value")
        await s.write_register(333, before)
        print("write acknowledged (address 333, quantity 1)")
        after = (await s.read_registers(333, 1))[0]
        print(f"read back {after} ({after / 10:.1f} A) ->", "UNCHANGED, OK" if after == before else "MISMATCH")
        tele = await s.read_registers(201, 32)
        print("telemetry still reads after the write:", proto.decode_telemetry(tele)["operating_mode"])
        return 0 if after == before else 2
    finally:
        await link.stop()


sys.exit(asyncio.run(main()))

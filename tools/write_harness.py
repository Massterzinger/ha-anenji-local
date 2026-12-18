"""Verify the FC16 write path on a real inverter WITHOUT changing anything:
each register is written with the value it ALREADY holds, then read back.

Pause the integration first: this script needs the stick (and port 8899).

Usage:
  python3 -I -B write_harness.py <dir containing anenji_local> <stick_ip>
         [--port 8899] [--registers 333,332,...]

By default every writable register (protocol.NUMBER_SETTINGS and
SELECT_SETTINGS) is checked. Exit code 0 only if every register acknowledged
the write and still holds its value.
"""
import argparse
import asyncio
import importlib
import sys
import time
import types

parser = argparse.ArgumentParser()
parser.add_argument("pkg_parent")
parser.add_argument("stick")
parser.add_argument("--port", type=int, default=8899)
parser.add_argument("--registers", default="")
args = parser.parse_args()

pkg = types.ModuleType("anenji_local")
pkg.__path__ = [f"{args.pkg_parent}/anenji_local"]
sys.modules["anenji_local"] = pkg
link_mod = importlib.import_module("anenji_local.link")
proto = importlib.import_module("anenji_local.protocol")

LABELS = {s.register: s.label for s in proto.NUMBER_SETTINGS + proto.SELECT_SETTINGS}
if args.registers:
    REGISTERS = [int(r) for r in args.registers.split(",")]
    unknown = [r for r in REGISTERS if r not in LABELS]
    if unknown:
        raise SystemExit(f"not a writable setting register: {unknown}")
else:
    REGISTERS = sorted(LABELS)

# ── offline codec checks ────────────────────────────────────────────────
req = proto.build_write_one(1, 333, 500)
assert req.hex() == "0110014d00010201f4b95a", req.hex()
ack_pdu = bytes([1, 0x10, 0x01, 0x4D, 0x00, 0x01])
frame, rest = proto.take_frame(ack_pdu + proto.crc16(ack_pdu).to_bytes(2, "little"), 1)
assert frame is not None and rest == b"" and proto.parse_write_ack(frame.raw) == (333, 1)
exc_pdu = bytes([1, 0x90, 0x03])
frame, _ = proto.take_frame(exc_pdu + proto.crc16(exc_pdu).to_bytes(2, "little"), 1)
try:
    proto.parse_write_ack(frame.raw)
    raise SystemExit("exception frame not detected")
except proto.ModbusException as err:
    assert err.code == 3
print("offline codec checks: OK")


async def main() -> int:
    link = link_mod.EybondLink(args.stick, args.port)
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
        device_type = (await s.read_registers(proto.REG_DEVICE_TYPE, 1))[0]
        protocol = (await s.read_registers(proto.REG_PROTOCOL, 1))[0]
        mode = proto.decode_telemetry(await s.read_registers(201, 32))["operating_mode"]
        print(f"device type 0x{device_type:04X}, protocol {protocol}, operating mode {mode}")
        if protocol not in proto.SUPPORTED_PROTOCOLS:
            print("unsupported register protocol; nothing written")
            return 1

        failures = 0
        for register in REGISTERS:
            label = LABELS[register]
            before = (await s.read_registers(register, 1))[0]
            try:
                await s.write_register(register, before)
            except link_mod.WriteRefused as err:
                failures += 1
                print(f"{register} {label}: holds {before}; write REFUSED, code 0x{err.code:02X}: {err}")
                continue
            after = (await s.read_registers(register, 1))[0]
            ok = after == before
            failures += not ok
            print(f"{register} {label}: holds {before}; same-value write acknowledged; "
                  f"read back {after} -> {'OK' if ok else 'MISMATCH'}")
            await asyncio.sleep(1)
        mode = proto.decode_telemetry(await s.read_registers(201, 32))["operating_mode"]
        print(f"telemetry still reads after the writes: {mode}")
        print("RESULT:", "PASS" if not failures else f"{failures} register(s) failed")
        return 0 if not failures else 2
    finally:
        await link.stop()


sys.exit(asyncio.run(main()))

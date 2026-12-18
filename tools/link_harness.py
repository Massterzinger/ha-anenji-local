"""Exercise anenji_local/link.py + protocol.py against the real stick, without HA.

Usage: python3 -I link_harness.py <dir containing anenji_local> <stick_ip> [port]
Read-only: only AT queries and Modbus FC03.
"""
import asyncio
import importlib
import logging
import sys
import time
import types

pkg_parent, STICK = sys.argv[1], sys.argv[2]
PORT = int(sys.argv[3]) if len(sys.argv) > 3 else 8899

# Load link/protocol without running the package __init__ (which needs HA).
pkg = types.ModuleType("anenji_local")
pkg.__path__ = [f"{pkg_parent}/anenji_local"]
sys.modules["anenji_local"] = pkg
link_mod = importlib.import_module("anenji_local.link")
proto = importlib.import_module("anenji_local.protocol")

logging.basicConfig(level=logging.DEBUG, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("harness")


def mask(s: str) -> str:
    return ("*" * max(0, len(s) - 4)) + s[-4:] if s else "(blank)"


async def wait_connected(link, timeout):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if link.connected:
            return time.monotonic() - t0
        await asyncio.sleep(0.5)
    return None


async def poll(session):
    t = proto.decode_telemetry(await session.read_registers(proto.TELEMETRY_START, proto.TELEMETRY_COUNT))
    f = proto.decode_faults(await session.read_registers(proto.FAULT_START, proto.FAULT_COUNT))
    keys = ("operating_mode", "grid_voltage", "output_voltage", "load_power", "battery_voltage",
            "battery_current", "battery_power", "battery_soc", "pv_voltage", "pv_power", "inverter_temperature")
    log.info("poll: %s fault=%s", {k: t[k] for k in keys}, f["fault_code"])


async def main():
    link = link_mod.EybondLink(STICK, PORT)
    changes = []
    link.on_change = lambda: changes.append((round(time.monotonic(), 1), link.connected))
    await link.start()
    try:
        took = await wait_connected(link, 90)
        if took is None:
            log.error("stick did not connect within 90 s")
            return 1
        log.info("connected after %.1f s", took)
        s = link.session
        log.info("DTUPN %s", mask(await s.at_query("DTUPN")))
        log.info("protocol %s", (await s.read_registers(proto.REG_PROTOCOL, 1))[0])
        settings = []
        for start, count in proto.SETTINGS_BLOCKS:
            settings += await s.read_registers(start, count)
        log.info("settings: %s", proto.decode_settings(settings))
        for i in range(3):
            await poll(link.session)
            await asyncio.sleep(10)

        log.info("--- forcing a disconnect to test recovery")
        link.session.close("harness test")
        took = await wait_connected(link, 150)
        if took is None:
            log.error("stick did not come back within 150 s")
            return 1
        log.info("reconnected after %.1f s", took)
        await link.session.at_query("DTUPN")
        await poll(link.session)
        log.info("connection changes seen: %s", changes)
        return 0
    finally:
        await link.stop()


sys.exit(asyncio.run(main()))

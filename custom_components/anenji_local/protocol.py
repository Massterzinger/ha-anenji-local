"""Wire format of the EyBond/SmartESS Wi-Fi stick, and the inverter register map.

Pure functions: no sockets, no Home Assistant imports.

After the stick is told `set>server=<ip>:<port>;` (UDP, port 58899) it dials
that address over TCP. One connection then carries two things:

* AT text lines:   query `AT+CMD?\\r\\n`, answer `AT+CMD:VALUE\\r\\n`
* bare Modbus RTU: no wrapper, no length prefix, no transaction id

Nothing ties an answer to its request, so only one request may be in flight
and any frame that does not fit is treated as a desync (the connection is
dropped and the stick redials).

Protocol behaviour and the register layout were established by the MIT-licensed
Svitgrid integration (github.com/svitgrid/home-assistant-svitgrid, eybond_at)
and the Anenji/Easun local bridge
(github.com/samuelolteanu/Local-Cloud-Bridge-for-Anenji-Easun-MPP-Solar-Inverters), and checked
against this installation's inverter (protocol 1, device type 0x3700).
"""

from __future__ import annotations

from dataclasses import dataclass

AT_PREFIX = b"AT+"
AT_TERMINATOR = b"\r\n"
FC_READ_HOLDING = 0x03
# The only write this inverter family accepts. FC06 gets no answer at all and
# the stick then drops the connection (established by Svitgrid on hardware).
FC_WRITE_MULTIPLE = 0x10
MAX_READ_COUNT = 64
MAX_FRAME = 512

KIND_AT = "at"
KIND_MODBUS = "modbus"

# Exception codes as THIS vendor uses them (they differ from stock Modbus).
EXCEPTION_REASONS = {
    0x01: "the inverter reports this setting as read-only",
    0x03: "the inverter rejected the value as out of range",
    0x07: "the inverter will not change this setting in its current working mode",
}


class ProtocolError(Exception):
    """A frame is malformed, fails its CRC, or does not fit the request."""


class ModbusException(ProtocolError):
    """The inverter parsed the request and answered with an exception code."""

    def __init__(self, code: int) -> None:
        super().__init__(EXCEPTION_REASONS.get(code, f"Modbus exception 0x{code:02X}"))
        self.code = code


@dataclass(frozen=True)
class Frame:
    kind: str
    raw: bytes


def crc16(data: bytes) -> int:
    """Modbus RTU CRC16 (poly 0xA001, seed 0xFFFF), sent little-endian."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def build_read(slave: int, address: int, count: int) -> bytes:
    if not 0 <= slave <= 0xFF:
        raise ProtocolError(f"slave id out of range: {slave}")
    if not 0 <= address <= 0xFFFF:
        raise ProtocolError(f"address out of range: {address}")
    if not 1 <= count <= MAX_READ_COUNT:
        raise ProtocolError(f"count out of range: {count}")
    pdu = bytes([slave, FC_READ_HOLDING]) + address.to_bytes(2, "big") + count.to_bytes(2, "big")
    return pdu + crc16(pdu).to_bytes(2, "little")


def build_write_one(slave: int, address: int, value: int) -> bytes:
    """FC16 write of exactly one register. Bounds are checked, never masked."""
    if not 0 <= slave <= 0xFF:
        raise ProtocolError(f"slave id out of range: {slave}")
    if not 0 <= address <= 0xFFFF:
        raise ProtocolError(f"address out of range: {address}")
    if not 0 <= value <= 0xFFFF:
        raise ProtocolError(f"value out of range: {value}")
    pdu = (
        bytes([slave, FC_WRITE_MULTIPLE])
        + address.to_bytes(2, "big")
        + (1).to_bytes(2, "big")
        + bytes([2])
        + value.to_bytes(2, "big")
    )
    return pdu + crc16(pdu).to_bytes(2, "little")


def parse_write_ack(frame: bytes) -> tuple[int, int]:
    """Return (address, quantity). The ack echoes the QUANTITY, not the value,
    so only a read-back proves what the inverter now holds."""
    if frame[1] & 0x80:
        raise ModbusException(frame[2])
    if frame[1] != FC_WRITE_MULTIPLE or len(frame) != 8:
        raise ProtocolError(f"not a write acknowledgement: {frame.hex()}")
    return int.from_bytes(frame[2:4], "big"), int.from_bytes(frame[4:6], "big")


def build_at_query(command: str) -> bytes:
    if not command.isascii() or not command.isalnum():
        raise ProtocolError(f"bad AT command: {command!r}")
    return AT_PREFIX + command.encode("ascii") + b"?" + AT_TERMINATOR


def take_frame(buf: bytes, slave: int) -> tuple[Frame | None, bytes]:
    """Take one complete answer frame off the front of `buf`.

    Returns (None, buf) while more bytes are needed. Raises ProtocolError when
    the bytes cannot be the start of any answer we expect.
    """
    if not buf:
        return None, buf
    if buf.startswith(AT_PREFIX):
        end = buf.find(AT_TERMINATOR)
        if end < 0:
            if len(buf) > MAX_FRAME:
                raise ProtocolError("AT line too long")
            return None, buf
        cut = end + len(AT_TERMINATOR)
        return Frame(KIND_AT, buf[:cut]), buf[cut:]
    if AT_PREFIX.startswith(buf[: len(AT_PREFIX)]) and len(buf) < len(AT_PREFIX):
        return None, buf  # could still become "AT+"

    if buf[0] != slave:
        raise ProtocolError(f"unexpected first byte 0x{buf[0]:02x} (expected slave {slave})")
    if len(buf) < 2:
        return None, buf
    function = buf[1]
    if function & 0x80:
        length = 5
    elif function == FC_READ_HOLDING:
        if len(buf) < 3:
            return None, buf
        length = 3 + buf[2] + 2
    elif function == FC_WRITE_MULTIPLE:
        length = 8
    else:
        raise ProtocolError(f"unexpected function code 0x{function:02x}")
    if len(buf) < length:
        return None, buf
    frame = buf[:length]
    if crc16(frame[:-2]) != int.from_bytes(frame[-2:], "little"):
        raise ProtocolError("CRC mismatch")
    return Frame(KIND_MODBUS, frame), buf[length:]


def parse_read(frame: bytes, count: int) -> list[int]:
    if frame[1] & 0x80:
        raise ModbusException(frame[2])
    if frame[1] != FC_READ_HOLDING:
        raise ProtocolError(f"not a read answer: {frame.hex()}")
    data = frame[3:-2]
    if len(data) != count * 2:
        raise ProtocolError(f"asked for {count} registers, got {len(data) // 2}")
    return [int.from_bytes(data[i : i + 2], "big") for i in range(0, len(data), 2)]


def parse_at(frame: bytes, command: str) -> str:
    try:
        text = frame[len(AT_PREFIX) : -len(AT_TERMINATOR)].decode("ascii")
    except UnicodeDecodeError as err:
        raise ProtocolError("AT answer is not ASCII") from err
    name, sep, value = text.partition(":")
    if not sep or name != command:
        raise ProtocolError(f"AT answer is for {name!r}, expected {command!r}")
    return value


def words_to_ascii(words: list[int]) -> str:
    raw = b"".join(w.to_bytes(2, "big") for w in words)
    return raw.split(b"\x00", 1)[0].decode("ascii", errors="replace").strip()


def s16(word: int) -> int:
    return word - 0x10000 if word & 0x8000 else word


# ── Register map: SMG II protocols 1, 2 and 11 ──────────────────────────────

REG_DEVICE_TYPE = 171
REG_PROTOCOL = 184
REG_SERIAL = 186
SERIAL_REGISTERS = 12
REG_FIRMWARE = 626
FIRMWARE_REGISTERS = 8

SUPPORTED_PROTOCOLS = (1, 2, 11)

REG_MAX_AC_CHARGE_CURRENT = 333  # 0.1 A units
MAX_AC_CHARGE_MIN_A = 2
MAX_AC_CHARGE_MAX_A = 80

FAULT_START, FAULT_COUNT = 100, 2
TELEMETRY_START, TELEMETRY_COUNT = 201, 32  # 201..232
SETTINGS_BLOCKS = ((300, 22), (322, 22))  # 300..343

OPERATING_MODES = {
    0: "power_on",
    1: "standby",
    2: "line",
    3: "off_grid",
    4: "bypass",
    5: "charging",
    6: "fault",
}
OUTPUT_PRIORITY = {0: "UTI", 1: "SOL", 2: "SBU", 3: "SUB", 4: "SUF"}
CHARGER_PRIORITY = {1: "CSO", 2: "SNU", 3: "OSO"}
BATTERY_TYPE = {0: "AGM", 1: "FLD", 2: "USR", 4: "LI2", 6: "LI4", 8: "LIb"}


def decode_telemetry(words: list[int]) -> dict[str, object]:
    def r(address: int) -> int:
        return words[address - TELEMETRY_START]

    return {
        "operating_mode": OPERATING_MODES.get(r(201)),
        "operating_mode_raw": r(201),
        "grid_voltage": round(r(202) / 10, 1),
        "grid_frequency": round(r(203) / 100, 2),
        "grid_power": s16(r(204)),
        "ac_charging_power": s16(r(209)),
        "output_voltage": round(r(210) / 10, 1),
        "output_current": round(r(211) / 10, 1),
        "output_frequency": round(r(212) / 100, 2),
        "load_power": s16(r(213)),
        "load_apparent_power": r(214),
        "battery_voltage": round(r(215) / 10, 1),
        "battery_current": round(s16(r(216)) / 10, 1),
        "battery_power": s16(r(217)),
        "bus_voltage": round(r(218) / 10, 1),
        "pv_voltage": round(r(219) / 10, 1),
        "pv_current": round(r(220) / 10, 1),
        "pv_power": r(223),
        "pv_charging_power": s16(r(224)),
        "load_percent": r(225),
        "dcdc_temperature": s16(r(226)),
        "inverter_temperature": s16(r(227)),
        "battery_soc": r(229),
        "battery_net_current": round(s16(r(232)) / 10, 1),
    }


def decode_faults(words: list[int]) -> dict[str, object]:
    return {"fault_code": (words[0] << 16) | words[1]}


def decode_settings(words: list[int]) -> dict[str, object]:
    """`words` covers registers 300..343."""

    def r(address: int) -> int:
        return words[address - 300]

    def code(table: dict[int, str], value: int) -> str:
        return table.get(value, f"code {value}")

    return {
        "output_priority": code(OUTPUT_PRIORITY, r(301)),
        "battery_type": code(BATTERY_TYPE, r(322)),
        "bulk_charge_voltage": round(r(324) / 10, 1),
        "float_charge_voltage": round(r(325) / 10, 1),
        "back_to_battery_voltage": round(r(326) / 10, 1),
        "back_to_grid_voltage": round(r(327) / 10, 1),
        "low_dc_cutoff_voltage": round(r(329) / 10, 1),
        "charger_priority": code(CHARGER_PRIORITY, r(331)),
        "max_charge_current": round(r(332) / 10, 1),
        "max_ac_charge_current": round(r(333) / 10, 1),
        "soc_back_to_grid": r(341),
        "soc_back_to_battery": r(342),
        "soc_cutoff": r(343),
    }

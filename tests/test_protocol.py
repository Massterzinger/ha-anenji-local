"""Codec and register-map tests. Standard library only."""

from __future__ import annotations

import unittest

from _support import protocol as p
from _support import with_crc

# Captured from the reference inverter (device type 0x3700, protocol 1), in standby.
TELEMETRY_201_232 = [
    1, 0, 0, 0, 52, 3, 0, 65535, 0, 0, 0, 0, 0, 0, 526, 0,
    0, 4287, 2482, 0, 0, 0, 0, 0, 0, 16, 16, 14, 80, 0, 529, 0,
]
SETTINGS_300_343 = [
    0, 3, 0, 3, 0, 1, 1, 0, 1, 1, 1, 0, 0, 0, 65535, 60927, 0, 0, 0, 0, 2300, 5000,
    2, 630, 564, 548, 0, 460, 0, 420, 0, 2, 1200, 500, 584, 60, 120, 30, 0, 0, 0, 50, 95, 20,
]


class Crc(unittest.TestCase):
    def test_known_vector(self):
        # Classic Modbus example: read 1 holding register at 0 from slave 1.
        self.assertEqual(p.build_read(1, 0, 1).hex(), "010300000001840a")


class Requests(unittest.TestCase):
    def test_read_request(self):
        frame = p.build_read(1, 201, 32)
        self.assertEqual(frame[:6], bytes([1, 3, 0, 201, 0, 32]))
        self.assertEqual(p.crc16(frame[:-2]), int.from_bytes(frame[-2:], "little"))

    def test_read_bounds(self):
        for args in ((256, 1, 1), (1, -1, 1), (1, 0x10000, 1), (1, 0, 0), (1, 0, p.MAX_READ_COUNT + 1)):
            with self.subTest(args=args), self.assertRaises(p.ProtocolError):
                p.build_read(*args)

    def test_write_request_is_fc16_single_register(self):
        frame = p.build_write_one(1, 333, 500)
        self.assertEqual(frame.hex(), "0110014d00010201f4b95a")

    def test_write_bounds(self):
        for value in (-1, 0x10000):
            with self.subTest(value=value), self.assertRaises(p.ProtocolError):
                p.build_write_one(1, 333, value)

    def test_at_query(self):
        self.assertEqual(p.build_at_query("DTUPN"), b"AT+DTUPN?\r\n")
        with self.assertRaises(p.ProtocolError):
            p.build_at_query("X\r\nAT+Y")


class Framing(unittest.TestCase):
    def test_partial_then_complete_read_answer(self):
        answer = with_crc(bytes([1, 3, 4, 0, 1, 0, 2]))
        for cut in range(len(answer)):
            frame, rest = p.take_frame(answer[:cut], 1)
            self.assertIsNone(frame)
            self.assertEqual(rest, answer[:cut])
        frame, rest = p.take_frame(answer + b"\x01", 1)
        self.assertEqual(frame.kind, p.KIND_MODBUS)
        self.assertEqual(rest, b"\x01")
        self.assertEqual(p.parse_read(frame.raw, 2), [1, 2])

    def test_at_line(self):
        frame, rest = p.take_frame(b"AT+DTUPN:I123\r\nAT+", 1)
        self.assertEqual(frame.kind, p.KIND_AT)
        self.assertEqual(p.parse_at(frame.raw, "DTUPN"), "I123")
        self.assertEqual(rest, b"AT+")
        with self.assertRaises(p.ProtocolError):
            p.parse_at(frame.raw, "HTBT")

    def test_bad_crc_is_fatal(self):
        answer = bytearray(with_crc(bytes([1, 3, 2, 0, 7])))
        answer[-1] ^= 0xFF
        with self.assertRaises(p.ProtocolError):
            p.take_frame(bytes(answer), 1)

    def test_wrong_slave_and_function_are_fatal(self):
        with self.assertRaises(p.ProtocolError):
            p.take_frame(with_crc(bytes([2, 3, 2, 0, 7])), 1)
        with self.assertRaises(p.ProtocolError):
            p.take_frame(with_crc(bytes([1, 6, 0, 1, 0, 1])), 1)

    def test_exception_answers(self):
        frame, _ = p.take_frame(with_crc(bytes([1, 0x83, 0x02])), 1)
        with self.assertRaises(p.ModbusException) as ctx:
            p.parse_read(frame.raw, 1)
        self.assertEqual(ctx.exception.code, 2)
        frame, _ = p.take_frame(with_crc(bytes([1, 0x90, 0x07])), 1)
        with self.assertRaises(p.ModbusException) as ctx:
            p.parse_write_ack(frame.raw)
        self.assertEqual(ctx.exception.code, 7)

    def test_write_ack_echoes_quantity_not_value(self):
        frame, rest = p.take_frame(with_crc(bytes([1, 0x10, 0x01, 0x4D, 0x00, 0x01])), 1)
        self.assertEqual(rest, b"")
        self.assertEqual(p.parse_write_ack(frame.raw), (333, 1))

    def test_short_read_answer_rejected(self):
        frame, _ = p.take_frame(with_crc(bytes([1, 3, 2, 0, 7])), 1)
        with self.assertRaises(p.ProtocolError):
            p.parse_read(frame.raw, 2)


class RegisterMap(unittest.TestCase):
    def test_telemetry_reference_capture(self):
        data = p.decode_telemetry(TELEMETRY_201_232)
        self.assertEqual(data["operating_mode"], "standby")
        self.assertEqual(data["battery_voltage"], 52.6)
        self.assertEqual(data["battery_soc"], 80)
        self.assertEqual(data["bus_voltage"], 428.7)
        self.assertEqual(data["pv_voltage"], 248.2)
        self.assertEqual(data["inverter_temperature"], 16)
        self.assertEqual(data["grid_voltage"], 0.0)

    def test_signed_fields(self):
        words = [0] * p.TELEMETRY_COUNT
        words[204 - 201] = 0xFFFF  # grid power -1 W
        words[216 - 201] = 0xFE0C  # battery current -50.0 A
        data = p.decode_telemetry(words)
        self.assertEqual(data["grid_power"], -1)
        self.assertEqual(data["battery_current"], -50.0)

    def test_unknown_mode_is_none(self):
        words = [0] * p.TELEMETRY_COUNT
        words[0] = 99
        self.assertIsNone(p.decode_telemetry(words)["operating_mode"])

    def test_settings_reference_capture(self):
        data = p.decode_settings(SETTINGS_300_343)
        self.assertEqual(data["output_priority"], "SUB")
        self.assertEqual(data["charger_priority"], "SNU")
        self.assertEqual(data["battery_type"], "USR")
        self.assertEqual(data["bulk_charge_voltage"], 56.4)
        self.assertEqual(data["float_charge_voltage"], 54.8)
        self.assertEqual(data["low_dc_cutoff_voltage"], 42.0)
        self.assertEqual(data["max_charge_current"], 120.0)
        self.assertEqual(data["max_ac_charge_current"], 50.0)
        self.assertEqual(
            (data["soc_back_to_grid"], data["soc_back_to_battery"], data["soc_cutoff"]), (50, 95, 20)
        )

    def test_unknown_setting_code_is_labelled(self):
        words = list(SETTINGS_300_343)
        words[301 - 300] = 9
        self.assertEqual(p.decode_settings(words)["output_priority"], "code 9")

    def test_ascii(self):
        words = [0x3730, 0x3030, 0x5F41, 0x0000, 0x4141]
        self.assertEqual(p.words_to_ascii(words), "7000_A")

    def test_fault_code_is_32_bit(self):
        self.assertEqual(p.decode_faults([0x0001, 0x0002])["fault_code"], 0x00010002)


if __name__ == "__main__":
    unittest.main()

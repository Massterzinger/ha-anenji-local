# Changelog

## 0.3.0 (first public release)

- Reads an Anenji SMG II inverter (protocols 1, 2, 11) locally through its EyBond Wi-Fi stick.
- Max grid charge current control (register 333, Modbus FC16, read back), enabled only on
  inverter models verified on hardware (device type `0x3700` so far).
- Reconfigure step: change the stick address, port, poll interval or advertised IP in place.
- Optional advertised IP for Home Assistant in Docker bridge mode.
- Diagnostics download with serial numbers and addresses removed.
- Tests for the protocol and network code (standard library only).

## 0.1.0-0.2.0 (private)

- Read-only first version, then the max grid charge current control, used on one installation.

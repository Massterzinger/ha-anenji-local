# Changelog

## 0.4.0

- New controls: output source priority and charger source priority (selects); max charge
  current, bulk and float charge voltages, back-to-battery, back-to-grid and low battery
  cut-off voltages (numbers). Writing stays limited to verified inverter models.
- Every change re-reads all settings first and is refused if it conflicts with them (for
  example float above bulk, or cut-off at or above back-to-grid). Bulk and float can only
  be changed with battery type USR. Every write is read back.
- The 10-second cooldown now applies per setting instead of to all writes.
- The read-only sensors these controls replace are removed: `output_priority`,
  `charger_priority`, `bulk_charge_voltage`, `float_charge_voltage`, `back_to_grid_voltage`,
  `back_to_battery_voltage`, `low_dc_cutoff_voltage` and `max_charge_current`. Their values
  are now the state of the matching control.
- Setting controls stay visible on unverified models; changing them is refused with an error.
- Diagnostics include the raw settings registers 300-343.
- `tools/write_harness.py` checks every writable register with a same-value write.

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

# Anenji Local (EyBond Wi-Fi)

A Home Assistant integration that reads an **Anenji hybrid inverter through its stock
EyBond / SmartESS Wi-Fi stick, on your local network only**. There is no cloud and no
account, and you don't need to open the inverter or make a cable.

It can change exactly one setting, the **max grid (AC) charge current**, and only on
inverter models where writing has been verified on real hardware.

> Not affiliated with Anenji, EyBond or SmartESS. Use at your own risk.

## How it works

The Wi-Fi stick normally dials out to the vendor cloud. Home Assistant sends it a
`set>server=<HA address>:8899;` message (UDP, port 58899), and the stick connects to
Home Assistant instead. Home Assistant then reads the inverter's Modbus registers over
that connection, one request at a time.

**While the stick is connected to Home Assistant, the SmartESS app receives no data.**

## Supported inverters

The register layout is chosen from the protocol number the inverter reports (register 184).

| Inverter | Device type | Protocol | Readings | Max grid charge current |
|---|---|---|---|---|
| Anenji ANJ-6200 (48 V) | `0x3700` | 1 | tested | tested, read back |
| Other SMG II units reporting protocol 1, 2 or 11 | any | 1, 2, 11 | expected to work, untested here | read-only |
| Protocols 3-6 (e.g. ANJ-11KW) | - | 3-6 | not supported | - |

Your inverter is not listed, or the values look wrong? Please open an issue
(see [Adding your inverter](#adding-your-inverter)). For other EyBond-connected
inverters, [ha-dessmonitor](https://github.com/andreas-glaser/ha-dessmonitor) supports
many more models.

## Requirements

- Home Assistant 2025.2 or newer, tested on 2026.12.
- **Host networking** (Home Assistant OS, Supervised, or a container with
  `network_mode: host`). In Docker bridge mode, set the *advertised IP* option to the
  host's LAN address and publish TCP 8899.
- **Reserve the stick's IP address** in your router's DHCP settings. Only that address
  is accepted.
- Network paths on your LAN: TCP 8899 from the stick to Home Assistant, and UDP 58899
  from Home Assistant to the stick. Never forward these ports from the internet.

## Installation

### HACS

1. HACS > three-dot menu > **Custom repositories**: add
   `https://github.com/Massterzinger/ha-anenji-local` as an **Integration**.
2. Install **Anenji Local (EyBond Wi-Fi)** and restart Home Assistant.

### Manual

Copy `custom_components/anenji_local` into your Home Assistant `config/custom_components/`
folder and restart.

## Configuration

**Settings > Devices & services > Add integration > Anenji Local**

| Field | Meaning |
|---|---|
| Wi-Fi stick IP address | The stick's (reserved) LAN address |
| Local TCP port | Where Home Assistant listens for the stick; default 8899 |
| Poll interval | 5-60 s; default 10 |
| Advertised IP (optional) | Only for Docker bridge mode: the host's LAN address |

You can change these later with **Reconfigure** on the integration's menu.
Only one integration can talk to the stick at a time. If you also run SvitGrid,
ha-dessmonitor's local mode or a local cloud bridge, disable it first.

## Entities

- **Readings:** operating mode; grid voltage, frequency and power; grid charging power;
  output voltage, current, frequency and load; battery voltage, current, power and state
  of charge; PV voltage, current, power and charging power; DC bus voltage; temperatures;
  fault code.
- **Settings, read-only:** output and charger source priority, battery type, bulk and
  float voltages, cut-off and transfer voltages, max charge current, SOC thresholds.
- **Control:** *Max grid charge current* (2-80 A, 1 A steps).
- **Binary sensors:** *Wi-Fi stick connected*, *Problem* (fault mode or fault code).

## The max grid charge current control

- It's only available on inverter models listed as tested above. Elsewhere it shows as
  unavailable.
- It's limited to 2-80 A and never above the inverter's max total charge current.
- If the inverter already holds the value, nothing is written. Otherwise the value is
  written with Modbus function 16 and read back. A write the inverter refuses or doesn't
  apply is reported as an error, never shown as a success.
- At most one change every 10 seconds, because settings are stored in the inverter's
  non-volatile memory. Don't build automations that change it every few seconds.

## Security notes

- Nothing leaves your network. The integration accepts TCP connections only from the
  configured stick address and closes all others.
- The stick still tries to reach the vendor cloud after a power cut until Home Assistant
  calls it back (10-60 s). To make that impossible, block the stick's internet access in
  your router.
- The stick-to-Home-Assistant link is unencrypted, like the vendor's own protocol. Keep it
  on a trusted LAN or IoT VLAN.

## Troubleshooting

- **The stick never connects:** check the stick's IP, the firewall on the Home Assistant
  host (TCP 8899 in), and the advertised IP if you use Docker bridge mode. Make sure no other
  integration or app is listening for the stick.
- **Diagnostics:** device page > **Download diagnostics**. Serial numbers and addresses are
  removed, so the file is safe to attach to an issue.

## Adding your inverter

Open an issue with:

1. the diagnostics download (see above);
2. a photo of the inverter's screen next to the same readings in Home Assistant.

To verify a write for a new model, a same-value write test is in
[`tools/write_harness.py`](tools/write_harness.py). It writes the value the inverter
already holds and reads it back, so nothing changes.

## Development

```
python3 -m unittest discover -s tests -v
```

The protocol and network code (`protocol.py`, `link.py`) don't import Home Assistant.
The tests use only the Python standard library, including a fake stick on the loopback
interface. `tools/` has stand-alone scripts to probe a real stick. Pause the integration
first, because they need port 8899.

## Credits

The protocol behaviour and register layout come from the research in the MIT-licensed
[Svitgrid integration](https://github.com/svitgrid/home-assistant-svitgrid) (`eybond_at`),
the register table of the
[Local Cloud Bridge for Anenji/Easun](https://github.com/samuelolteanu/Local-Cloud-Bridge-for-Anenji-Easun-MPP-Solar-Inverters),
and checks against a real ANJ-6200.

## License

[MIT](LICENSE)

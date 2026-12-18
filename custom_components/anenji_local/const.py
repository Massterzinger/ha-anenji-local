"""Constants for the Anenji Local integration."""

DOMAIN = "anenji_local"

# The address the stick should dial. Empty = detect automatically, which is
# right when Home Assistant uses host networking. Needed in Docker bridge mode.
CONF_ADVERTISED_IP = "advertised_ip"

DEFAULT_PORT = 8899
DEFAULT_SCAN_INTERVAL = 10
MIN_SCAN_INTERVAL = 5
# The stick drops a session that stays silent for roughly 90 s.
MAX_SCAN_INTERVAL = 60

# How often the (slow-changing) settings block is re-read.
SETTINGS_INTERVAL_S = 300

# Inverters (register 171, device type) on which writing settings has been
# verified on real hardware: FC16 write acknowledged AND read back, for each
# writable register (protocol.NUMBER_SETTINGS and SELECT_SETTINGS).
# Everything else is read-only until someone confirms theirs.
#   0x3700  Anenji ANJ-6200, SMG II protocol 1 (firmware 3700_A6250424v1)
VERIFIED_WRITE_DEVICE_TYPES = frozenset({0x3700})

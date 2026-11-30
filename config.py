"""Settings. Change these to match your apartment."""

# Your router's address. On Windows, run 'ipconfig' and look for
# "Default Gateway". It's usually 192.168.1.1 or 192.168.0.1.
ROUTER_IP = "192.168.1.1"

# How often to check, in seconds.
CHECK_EVERY = 60

# How often to scan for devices, in minutes. Scanning pings every address
# on your network, so it doesn't need to run every minute.
SCAN_DEVICES_EVERY = 10

# Your ntfy topic for phone alerts (see alerts.py). Leave blank to just
# print alerts in the terminal.
NTFY_TOPIC = ""

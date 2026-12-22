"""The router address belongs to the local environment."""

import os

ROUTER_IP = os.getenv("ROUTER_IP")

# How often to check, in seconds.
CHECK_EVERY = 60

# How often to scan for devices, in minutes. Scanning pings every address
# on your network, so it doesn't need to run every minute.
SCAN_DEVICES_EVERY = 10

# Your ntfy topic for phone alerts (see alerts.py). Leave blank to just
# print alerts in the terminal.
NTFY_TOPIC = ""

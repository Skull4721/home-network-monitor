"""Configuration is local to the process. Never store subscription details in source."""

import os
import re
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

PRIVATE = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def interval(key: str, default: int, lower: int, upper: int) -> int:
    value = int(os.getenv(key, default))
    if not lower <= value <= upper:
        raise ValueError(f"{key} must be between {lower} and {upper}")
    return value


def network(router: str, cidr: str | None) -> IPv4Network:
    gateway = IPv4Address(router)
    lan = IPv4Network(cidr or f"{gateway}/24", strict=False)
    if (
        not any(lan.subnet_of(block) for block in PRIVATE)
        or gateway not in lan
        or gateway in (lan.network_address, lan.broadcast_address)
    ):
        raise ValueError("Use a private IPv4 network containing the gateway")
    return lan


DB_FILE = Path(__file__).resolve().with_name("network.db")
ROUTER_IP = os.getenv("ROUTER_IP") or None
LAN_CIDR = os.getenv("LAN_CIDR") or None
if ROUTER_IP:
    network(ROUTER_IP, LAN_CIDR)
CHECK_EVERY = interval("CHECK_EVERY", 60, 15, 3600)
SCAN_DEVICES_EVERY = interval("SCAN_DEVICES_EVERY", 10, 1, 1440)
NTFY_TOPIC = os.getenv("NTFY_TOPIC", "")
NTFY_TOKEN = os.getenv("NTFY_TOKEN", "")
if NTFY_TOPIC and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", NTFY_TOPIC):
    raise ValueError("Invalid ntfy topic")
if NTFY_TOKEN and (not NTFY_TOPIC or not re.fullmatch(r"[!-~]{1,256}", NTFY_TOKEN)):
    raise ValueError("Invalid ntfy credentials")

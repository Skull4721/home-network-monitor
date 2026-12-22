"""Bounded connectivity probes and passive observation of local IPv4 neighbours."""

import ipaddress
import math
import os
import platform
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import config

SYSTEM = platform.system()
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _command(name, *args, timeout=5):
    # Avoid resolving programs in writable working directories.
    if SYSTEM == "Windows":
        command = Path(os.environ["SYSTEMROOT"]) / "System32" / (name + ".exe")
    else:
        candidates = (Path(folder) / name for folder in ("/usr/sbin", "/sbin", "/usr/bin", "/bin"))
        command = next((item for item in candidates if item.is_file()), None)
        if command is None:
            raise FileNotFoundError(name)
    return subprocess.run(
        [str(command), *args],
        capture_output=True,
        timeout=timeout,
        text=True,
        errors="replace",
        creationflags=NO_WINDOW,
        env={**os.environ, "LC_ALL": "C"},
    )


def parse_ping(output):
    for line in output.splitlines():
        if re.search(r"\bttl\s*=\s*\d+\b", line, re.IGNORECASE):
            match = re.search(r"\btime\s*[=<]\s*(\d+(?:[.,]\d+)?)\s*ms\b", line, re.IGNORECASE)
            return True, float(match[1].replace(",", ".")) if match else None
    return False, None


def ping(host, timeout_ms=1000):
    target = str(ipaddress.IPv4Address(host))
    if SYSTEM == "Windows":
        args = ["-n", "1", "-w", str(timeout_ms)]
    else:
        wait = timeout_ms if SYSTEM == "Darwin" else max(1, math.ceil(timeout_ms / 1000))
        args = ["-n", "-c", "1", "-W", str(wait)]
    try:
        result = _command("ping", *args, target, timeout=timeout_ms / 1000 + 2)
    except (subprocess.TimeoutExpired, OSError):
        return None, None
    return parse_ping(result.stdout) if result.returncode in (0, 1, 2) else (None, None)


def internet_check(hosts=("1.1.1.1", "8.8.8.8"), port=53, timeout=3):
    for host in hosts:
        start = time.perf_counter()
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True, round((time.perf_counter() - start) * 1000, 1)
        except OSError:
            continue
    return False, None


def dns_check(name="www.google.com"):
    # The system resolver has no portable per-call timeout. Isolate it in a short-lived process.
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                "import socket,sys; socket.gethostbyname(sys.argv[1])",
                name,
            ],
            timeout=4,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=NO_WINDOW,
        )
        return result.returncode == 0
    except subprocess.TimeoutExpired:
        return False
    except OSError:
        return None


def default_routers(system, output):
    """Read default gateways from the local routing table, in metric order."""
    routes = []
    for line in output.splitlines():
        fields = line.split()
        if system == "Windows" and len(fields) == 5 and fields[:2] == ["0.0.0.0", "0.0.0.0"]:
            if fields[4].isascii() and fields[4].isdigit():
                routes.append((int(fields[4]), fields[2]))
        elif system == "Linux" and fields[:2] == ["default", "via"] and len(fields) > 2:
            if "linkdown" in fields or "dead" in fields:
                continue
            metric = re.search(r"\bmetric\s+([0-9]+)\b", line)
            routes.append((int(metric[1]) if metric else 0, fields[2]))
        elif system == "Darwin" and len(fields) == 2 and fields[0] == "gateway:":
            routes.append((0, fields[1]))
    return [ip for _, ip in sorted(routes, key=lambda row: row[0])]


def router_address():
    """Use a local override or a private default gateway. Never guess an address."""
    if config.ROUTER_IP:
        return config.ROUTER_IP
    command = {
        "Windows": ("route", "print", "-4"),
        "Linux": ("ip", "-4", "route", "show", "default"),
        "Darwin": ("route", "-n", "get", "-inet", "default"),
    }.get(SYSTEM)
    if command:
        try:
            result = _command(*command)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if result.returncode == 0:
            for address in default_routers(SYSTEM, result.stdout):
                try:
                    config.network(address, config.LAN_CIDR)
                except ValueError:
                    continue
                return address
    return None


def parse_arp(output, lan):
    """Handle arp and ip-neighbour records, including unpadded macOS addresses."""
    devices = {}
    for line in output.lower().splitlines():
        addr = re.search(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])", line)
        if not addr or re.search(r"\b(failed|incomplete|stale)\b", line):
            continue
        mac = re.search(
            r"(?<![\w:-])(?:[0-9a-f]{1,2}[:-]){5}[0-9a-f]{1,2}(?![\w:-])",
            line[addr.end() :],
        )
        if not mac:
            continue
        try:
            ip = ipaddress.IPv4Address(addr[0])
        except ValueError:
            continue
        if ip not in lan or ip in (lan.network_address, lan.broadcast_address):
            continue
        octets = bytes(int(x, 16) for x in re.split("[:-]", mac[0]))
        if octets[0] & 1 or not any(octets):
            continue
        devices[octets.hex(":")] = str(ip)
    return [(ip, mac) for mac, ip in devices.items()]


def get_devices():
    """Distinguish an unavailable neighbour table from a successful empty read."""
    address = router_address()
    if not address:
        return None
    lan = config.network(address, config.LAN_CIDR)
    if SYSTEM == "Linux":
        try:
            result = _command("ip", "-4", "neigh", "show")
        except FileNotFoundError:
            pass
        else:
            if result.returncode == 0:
                return parse_arp(result.stdout, lan)
    result = _command("arp", "-a" if SYSTEM == "Windows" else "-an")
    if result.returncode:
        raise OSError("Neighbour table unavailable")
    return parse_arp(result.stdout, lan)

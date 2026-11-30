"""Network checks: is the internet up, is the router up, is DNS working,
and which devices are on the network.

Works on Windows, Mac, and Linux. The parts that read command output are
separate functions so they can be tested without a network.
"""

import platform
import re
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

IS_WINDOWS = platform.system() == "Windows"

# Keeps Windows from flashing a console window for every ping.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ---------- Ping ----------

def parse_ping(output):
    """Read ping's output. Returns (reachable, milliseconds or None).

    Windows says 'time=12ms' or 'time<1ms'; Mac/Linux say 'time=12.3 ms'.
    A reply line always includes 'TTL', which 'unreachable' messages don't.
    """
    text = output.lower()
    if "ttl=" not in text:
        return False, None
    match = re.search(r"time[=<]\s*([\d.]+)", text)
    ms = float(match.group(1)) if match else None
    return True, ms


def ping(host, timeout_ms=1000):
    """Ping a host once. Returns (reachable, milliseconds or None)."""
    if IS_WINDOWS:
        command = ["ping", "-n", "1", "-w", str(timeout_ms), host]
    else:
        command = ["ping", "-c", "1", "-W", str(max(1, timeout_ms // 1000)), host]
    try:
        result = subprocess.run(command, capture_output=True, text=True,
                                timeout=timeout_ms / 1000 + 2,
                                creationflags=NO_WINDOW)
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return False, None
    return parse_ping(result.stdout)


# ---------- Internet and DNS ----------

def internet_check(hosts=("1.1.1.1", "8.8.8.8"), port=53, timeout=3):
    """Is the internet up? Tries to connect to Cloudflare's and Google's
    DNS servers. Returns (up, milliseconds or None).

    Connecting (instead of pinging) works even where ping is blocked.
    """
    for host in hosts:
        start = time.perf_counter()
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True, round((time.perf_counter() - start) * 1000, 1)
        except OSError:
            continue
    return False, None


def dns_check(name="www.google.com"):
    """Can we turn a website name into an address? If the internet is up
    but this fails, sites won't load even though the connection works."""
    try:
        socket.gethostbyname(name)
        return True
    except OSError:
        return False


# ---------- Devices ----------

MAC = r"([0-9a-f]{2}[:-]){5}[0-9a-f]{2}"
IP = r"\d{1,3}(?:\.\d{1,3}){3}"


def normalize_mac(mac):
    """'A0-B1-C2-D3-E4-F5' and 'a0:b1:c2:d3:e4:f5' -> 'a0:b1:c2:d3:e4:f5'"""
    return mac.lower().replace("-", ":")


def parse_arp(output):
    """Read 'arp -a' output from Windows, Mac, or Linux.

    Returns a list of (ip, mac). Skips broadcast and multicast entries,
    which aren't real devices.
    """
    devices = []
    for line in output.lower().splitlines():
        ip = re.search(IP, line)
        mac = re.search(MAC, line)
        if not ip or not mac:
            continue
        ip, mac = ip.group(0), normalize_mac(mac.group(0))
        if mac == "ff:ff:ff:ff:ff:ff" or mac.startswith("01:00:5e"):
            continue
        if ip.endswith(".255") or ip.startswith(("224.", "239.")):
            continue
        devices.append((ip, mac))
    return devices


def sweep(subnet_prefix, workers=64):
    """Ping every address 1-254 on the network (e.g. '192.168.1.') at the
    same time, so devices show up in the ARP table. Takes a few seconds."""
    hosts = [f"{subnet_prefix}{n}" for n in range(1, 255)]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(lambda h: ping(h, timeout_ms=500), hosts))


def get_devices(subnet_prefix=None):
    """List devices on the network. Sweeps first if a subnet is given."""
    if subnet_prefix:
        sweep(subnet_prefix)
    try:
        result = subprocess.run(["arp", "-a"], capture_output=True, text=True,
                                timeout=10, creationflags=NO_WINDOW)
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return []
    return parse_arp(result.stdout)

"""The monitor. Runs the checks every minute, saves the results, and sends
alerts. Leave it running in a terminal; press Ctrl+C to stop.

Run it with:     py monitor.py
Test one round:  py monitor.py --once
"""

import sys
import time

import alerts
import config
from analysis import new_device_alert, status_alert
from checks import dns_check, get_devices, internet_check, ping
from storage import connect, now, save_check, save_devices


def run_check(db, state):
    """One round of checks. 'state' remembers things between rounds."""
    when = now()
    internet_up, latency = internet_check()
    router_up, _ = ping(config.ROUTER_IP)
    dns_up = dns_check() if internet_up else False
    save_check(db, internet_up, latency, router_up, dns_up, when)

    status = "UP" if internet_up else "DOWN"
    shown = f"{latency} ms" if latency is not None else "-"
    print(f"{when}  internet {status:4}  {shown:>9}  "
          f"router {'up' if router_up else 'DOWN'}  "
          f"dns {'ok' if dns_up else 'FAIL'}")

    message = status_alert(state.get("was_up"), internet_up,
                           state.get("down_since"), when)
    if message:
        alerts.send(message, config.NTFY_TOPIC)
    if not internet_up and state.get("was_up") is not False:
        state["down_since"] = when
    state["was_up"] = internet_up


def run_scan(db, first_scan):
    prefix = config.ROUTER_IP.rsplit(".", 1)[0] + "."
    devices = get_devices(prefix)
    new = save_devices(db, devices)
    print(f"{now()}  scanned: {len(devices)} devices, {len(new)} new")
    # The first scan finds everything, so don't alert on all of it.
    if not first_scan:
        for ip, mac in new:
            alerts.send(new_device_alert(ip, mac), config.NTFY_TOPIC)


def main():
    if not config.ROUTER_IP:
        sys.exit("Router checks require a local ROUTER_IP setting.")
    db = connect()
    state = {"was_up": None, "down_since": None}
    first_scan = db.execute("SELECT COUNT(*) FROM devices").fetchone()[0] == 0
    last_scan = 0

    print("Home network monitor running. Press Ctrl+C to stop.")
    while True:
        run_check(db, state)
        if time.time() - last_scan >= config.SCAN_DEVICES_EVERY * 60:
            run_scan(db, first_scan)
            first_scan = False
            last_scan = time.time()
        if "--once" in sys.argv:
            break
        time.sleep(config.CHECK_EVERY)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")

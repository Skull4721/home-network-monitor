"""Turns raw check results into answers: uptime %, outages, and when to
send an alert. No network or database code here, so it's easy to test.
"""

from datetime import datetime


def uptime_percent(results):
    """results: list of True/False (internet up). Returns 0-100."""
    if not results:
        return 100.0
    return round(100 * sum(1 for r in results if r) / len(results), 2)


def find_outages(rows):
    """rows: list of (time_string, up) in time order.

    Returns a list of (start, end, minutes). end is None if the outage is
    still going.
    """
    outages = []
    start = None
    for when, up in rows:
        if not up and start is None:
            start = when
        elif up and start is not None:
            minutes = (datetime.fromisoformat(when)
                       - datetime.fromisoformat(start)).total_seconds() / 60
            outages.append((start, when, round(minutes, 1)))
            start = None
    if start is not None:
        outages.append((start, None, None))
    return outages


def status_alert(was_up, is_up, down_since=None, now=None):
    """Decide whether to send an alert when the internet status changes.

    Returns a message, or None if nothing changed.
    """
    if was_up is None or was_up == is_up:
        return None
    if not is_up:
        return "🔴 Internet is DOWN."
    if down_since and now:
        minutes = (datetime.fromisoformat(now)
                   - datetime.fromisoformat(down_since)).total_seconds() / 60
        return f"🟢 Internet is back up after {round(minutes)} min."
    return "🟢 Internet is back up."


def new_device_alert(ip, mac):
    return f"🆕 New device on your Wi-Fi: {ip} ({mac})"

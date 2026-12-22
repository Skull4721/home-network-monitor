"""Connectivity transitions and sample-based availability."""

from datetime import UTC, datetime


def parse_time(value):
    stamp = datetime.fromisoformat(value)
    return stamp.astimezone(UTC)


def uptime_percent(results):
    return round(100 * sum(bool(value) for value in results) / len(results), 2) if results else None


def find_outages(rows, max_gap=None, stale=False):
    """Keep interrupted measurements separate from observed recoveries.

    A missing end with a numeric duration denotes a gap after the last down sample.
    Only a current outage has both end and duration unset.
    """
    outages = []
    start = previous = None
    for when, up in rows:
        if start and max_gap and (parse_time(when) - parse_time(previous)).total_seconds() > max_gap:
            outages.append((start, None, minutes(start, previous)))
            start = None
        if not up and start is None:
            start = when
        elif up and start:
            outages.append((start, when, minutes(start, when)))
            start = None
        previous = when
    if start:
        outages.append((start, None, minutes(start, previous) if stale else None))
    return outages


def minutes(start, end):
    return round(max(0, (parse_time(end) - parse_time(start)).total_seconds()) / 60, 1)


def status_alert(was_up, is_up, down_since=None, now=None):
    if was_up is None and is_up or was_up == is_up:
        return None
    if not is_up:
        return "Internet checks failed."
    if down_since and now:
        return f"Internet reachable again after {minutes(down_since, now):g} min."
    return "Internet reachable again."

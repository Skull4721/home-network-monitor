"""Sends push notifications to your phone with ntfy.sh.

ntfy is a free notification service with no account needed:
1. Install the ntfy app on your phone (App Store or Google Play).
2. Subscribe to a topic name only you know, like 'skull-home-net-8241'.
3. Put that same name in config.py as NTFY_TOPIC.

Anyone who knows your topic name can see your alerts, so make it hard
to guess.
"""

import urllib.request


def send(message, topic, title="Home Network"):
    """Send a push notification. Returns True if it went through."""
    if not topic:
        print(f"[alert] {message}")
        return False
    request = urllib.request.Request(
        f"https://ntfy.sh/{topic}",
        data=message.encode("utf-8"),
        headers={"Title": title},
    )
    try:
        urllib.request.urlopen(request, timeout=10)
        print(f"[alert sent] {message}")
        return True
    except OSError as error:
        print(f"[alert failed: {error}] {message}")
        return False

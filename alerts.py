"""Send minimal event descriptions to a fixed HTTPS endpoint."""

import hashlib
import http.client
import json
import logging
import re
import urllib.error
import urllib.request

import config


def channel():
    return hashlib.sha256(config.NTFY_TOPIC.encode()).hexdigest() if config.NTFY_TOPIC else None


class DirectOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def send(message, topic, token=""):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", topic) or (
        token and not re.fullmatch(r"[!-~]{1,256}", token)
    ):
        return False
    req = urllib.request.Request(
        "https://ntfy.sh/" + topic,
        data=message.encode(),
        headers={"Title": "Home Network", "Content-Type": "text/plain; charset=utf-8"},
    )
    if token:
        req.add_unredirected_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.build_opener(DirectOnly()).open(req, timeout=5) as response:
            raw = response.read(8193)
            if response.status != 200 or len(raw) > 8192:
                return False
            body = json.loads(raw)
            return (
                isinstance(body, dict)
                and body.get("topic") == topic
                and body.get("event") == "message"
                and bool(body.get("id"))
            )
    except urllib.error.HTTPError as exc:
        exc.close()
        logging.warning("Notification service returned HTTP %d", exc.code)
        return False
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        logging.warning("Notification delivery failed. Retaining event.")
        return False

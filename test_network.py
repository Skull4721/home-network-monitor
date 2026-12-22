"""Tests. Run with:  py -m pytest
None of these need a network; they use sample command output."""

from contextlib import closing
from ipaddress import IPv4Network

from analysis import find_outages, status_alert, uptime_percent
from checks import parse_arp, parse_ping
from storage import connect, rename_device, save_check, save_devices

SAMPLE_LAN = IPv4Network("192.0.2.0/24")
WINDOWS_PING_OK = """
Pinging 192.0.2.1 with 32 bytes of data:
Reply from 192.0.2.1: bytes=32 time=3ms TTL=64
"""
WINDOWS_PING_FAST = "Reply from 192.0.2.1: bytes=32 time<1ms TTL=64"
WINDOWS_PING_UNREACHABLE = """
Pinging 192.0.2.50 with 32 bytes of data:
Reply from 192.0.2.20: Destination host unreachable.
"""
LINUX_PING_OK = "64 bytes from 192.0.2.1: icmp_seq=1 ttl=64 time=2.48 ms"

WINDOWS_ARP = """
Interface: 192.0.2.20 --- 0x7
  Internet Address      Physical Address      Type
  192.0.2.1           02-00-00-00-01-01     dynamic
  192.0.2.34          02-00-00-00-01-02     dynamic
  192.0.2.255         ff-ff-ff-ff-ff-ff     static
  224.0.0.22            01-00-5e-00-00-16     static
"""
MAC_ARP = "? (192.0.2.1) at 02:00:00:00:01:01 on en0 ifscope [ethernet]"


def test_ping_windows():
    assert parse_ping(WINDOWS_PING_OK) == (True, 3.0)
    assert parse_ping(WINDOWS_PING_FAST) == (True, 1.0)


def test_ping_unreachable_is_down():
    # Windows says 'Reply from' even when the host is unreachable.
    assert parse_ping(WINDOWS_PING_UNREACHABLE) == (False, None)


def test_ping_linux_mac():
    assert parse_ping(LINUX_PING_OK) == (True, 2.48)


def test_arp_windows_skips_broadcast():
    assert parse_arp(WINDOWS_ARP, SAMPLE_LAN) == [
        ("192.0.2.1", "02:00:00:00:01:01"),
        ("192.0.2.34", "02:00:00:00:01:02"),
    ]


def test_arp_mac():
    assert parse_arp(MAC_ARP, SAMPLE_LAN) == [("192.0.2.1", "02:00:00:00:01:01")]


def test_uptime():
    assert uptime_percent([True, True, True, False]) == 75.0
    assert uptime_percent([]) is None


def test_find_outages():
    rows = [
        ("2026-11-30T10:00:00", True),
        ("2026-11-30T10:01:00", False),
        ("2026-11-30T10:02:00", False),
        ("2026-11-30T10:05:00", True),
        ("2026-11-30T10:06:00", False),
    ]
    assert find_outages(rows) == [
        ("2026-11-30T10:01:00", "2026-11-30T10:05:00", 4.0),
        ("2026-11-30T10:06:00", None, None),
    ]


def test_alerts_only_on_change():
    assert status_alert(None, True) is None  # first check
    assert status_alert(True, True) is None  # no change
    assert "failed" in status_alert(True, False)
    back = status_alert(False, True, "2026-11-30T10:01:00", "2026-11-30T10:13:00")
    assert back == "Internet reachable again after 12 min."


def test_storage_finds_new_devices():
    with closing(connect(":memory:")) as db:
        first = save_devices(db, [("192.0.2.1", "02:00:00:00:01:01")])
        again = save_devices(
            db,
            [("192.0.2.1", "02:00:00:00:01:01"), ("192.0.2.34", "02:00:00:00:01:02")],
        )
        assert len(first) == 1
        assert again == [("192.0.2.34", "02:00:00:00:01:02")]
        rename_device(db, "02:00:00:00:01:01", "Router")
        name = db.execute("SELECT name FROM devices WHERE ip = '192.0.2.1'").fetchone()
        assert name == ("Router",)
        save_check(db, True, 21.5, True, True)
        assert db.execute("SELECT COUNT(*) FROM checks").fetchone() == (1,)

import io
import json
import sqlite3
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from ipaddress import IPv4Network
from unittest.mock import MagicMock

import pytest

import alerts
import checks
import config
import dashboard
import monitor
import storage
from analysis import find_outages

NOW = datetime.now(UTC).replace(microsecond=0)
MAC = "02:00:00:00:00:01"


def at(minutes):
    return (NOW + timedelta(minutes=minutes)).isoformat()


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "NTFY_TOPIC", "test-queue-not-a-subscription")
    with closing(storage.connect(tmp_path / "test.db")) as db:
        yield db


def test_stale_dns_gaps_and_missing_latency(db):
    storage.save_check(db, True, None, None, False, at(-10))
    view = dashboard.snapshot(db, 1, NOW)
    assert view["stale"] and not view["lines"] and view["average"] is None
    storage.save_check(db, False, None, None, None, at(-5))
    storage.save_check(db, True, 8, True, True, at(0))
    assert dashboard.snapshot(db, 1, NOW)["outages"] == [(at(-5), None, 0)]
    assert find_outages([(at(-5), False)], 120, True) == [(at(-5), None, 0)]


def test_left_boundary_and_durable_events(db, monkeypatch):
    storage.save_check(db, True, 18, True, True, at(-62))
    storage.save_check(db, False, None, True, None, at(-61))
    failed = MagicMock(return_value=False)
    monkeypatch.setattr(alerts, "send", failed)
    monitor.flush(db)
    monitor.flush(db)
    assert failed.call_count == 1
    storage.save_check(db, False, None, True, None, at(-60))
    storage.save_check(db, True, 12, True, True, at(-59))
    result = dashboard.snapshot(db, 1, NOW)
    assert result["clipped"] and result["outages"] == [(at(-60), at(-59), 1)]
    delivered = MagicMock(return_value=True)
    monkeypatch.setattr(alerts, "send", delivered)
    monitor.flush(db)
    assert delivered.call_count == 2
    assert "2 min" in delivered.call_args.args[0]
    assert db.execute("SELECT count(*) FROM outbox").fetchone()[0] == 0


def test_legacy_migration(tmp_path):
    path = tmp_path / "database.db"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""CREATE TABLE checks(time TEXT,internet_up INTEGER,latency_ms REAL,router_up INTEGER,dns_up INTEGER);
        CREATE TABLE devices(mac TEXT PRIMARY KEY,ip TEXT,name TEXT,first_seen TEXT,last_seen TEXT);
        INSERT INTO checks VALUES('2026-01-01T11:23:00',0,NULL,1,0);
        INSERT INTO devices VALUES('test','ip','Desk','2025-12-21T00:00:00','2026-01-01T09:22:00');""")
    for _ in range(2):
        with closing(storage.connect(path)) as db:
            assert db.execute("SELECT name FROM devices").fetchone() == ("Desk",)
            row = db.execute("SELECT time,dns_up FROM checks").fetchone()
            assert row[0].endswith("+00:00") and row[1] is None


def test_cross_process_lock(tmp_path):
    path = tmp_path / "test.db"
    with monitor.monitor_lock(path), pytest.raises(RuntimeError), monitor.monitor_lock(path):
        pytest.fail("lock bypassed")
    with monitor.monitor_lock(path):
        pass


def test_baseline_concurrency_and_privacy(tmp_path, monkeypatch):
    path = tmp_path / "test.db"
    monkeypatch.setattr(config, "NTFY_TOPIC", "test-channel")
    with closing(storage.connect(path)) as db:
        storage.save_devices(db, [])
        storage.save_devices(db, [("192.0.2.2", MAC)])
        assert db.execute("SELECT * FROM outbox").fetchall() == []
    barrier = threading.Barrier(2)

    def insert():
        with closing(storage.connect(path)) as conn:
            barrier.wait(timeout=5)
            return storage.save_devices(conn, [("192.0.2.3", "02:00:00:00:00:02")])

    with ThreadPoolExecutor(2) as executor:
        assert sum(len(f.result()) for f in [executor.submit(insert), executor.submit(insert)]) == 1
    with closing(storage.connect(path)) as db:
        events = db.execute("SELECT * FROM outbox").fetchall()
        assert len(events) == 1 and "192.168" not in str(events) and "test-channel" not in str(events)
        monkeypatch.setattr(config, "NTFY_TOPIC", "another")
        monkeypatch.setattr(alerts, "send", lambda *_: pytest.fail("cross-channel delivery"))
        monitor.flush(db)
        assert db.execute("SELECT * FROM outbox").fetchall() == []


def test_notify(monkeypatch):
    response = io.BytesIO(json.dumps({"topic": "abc", "event": "message", "id": "ok"}).encode())
    response.status = 200
    fake = MagicMock()
    fake.open.return_value = response
    monkeypatch.setattr(alerts.urllib.request, "build_opener", lambda *_: fake)
    assert not alerts.send("x", "a/b")
    assert alerts.DirectOnly().redirect_request() is None
    assert alerts.send("x", "abc", "test")
    assert response.closed
    fake.open.side_effect = OSError()
    assert not alerts.send("x", "abc")


def test_scope_and_missing_tools(monkeypatch):
    monkeypatch.setattr(config, "ROUTER_IP", "10.44.0.254")
    monkeypatch.setattr(config, "LAN_CIDR", None)
    assert checks.parse_arp(
        "192.0.2.25 at 2:0:1:2:3:4\n10.0.0.4 at 02:00:00:00:00:01\n192.0.2.7 at 33:33:00:00:00:01",
        IPv4Network("192.0.2.0/24"),
    ) == [("192.0.2.25", "02:00:01:02:03:04")]
    assert checks.parse_ping("ttl=64 time=4,2 ms") == (True, 4.2)
    with pytest.raises(ValueError):
        config.network("8.8.8.8", None)
    with pytest.raises(ValueError):
        checks.ping("-bad")
    monkeypatch.setattr(checks, "_command", MagicMock(side_effect=FileNotFoundError()))
    assert checks.ping("192.0.2.1") == (None, None)
    with pytest.raises(FileNotFoundError):
        checks.get_devices()
    monkeypatch.setattr(checks.subprocess, "run", MagicMock(side_effect=subprocess.TimeoutExpired("dns", 4)))
    assert checks.dns_check() is False


def test_dashboard_access_and_escaping(tmp_path):
    path = tmp_path / "test.db"
    with closing(storage.connect(path)) as db:
        storage.save_devices(db, [("192.0.2.2", MAC)])
        storage.save_check(db, True, None, None, False)
    app = dashboard.create_app(path, "local")
    c = app.test_client()
    assert c.get("/").status_code == 302
    assert c.get("/", headers={"Host": "invalid.example"}).status_code == 400
    assert c.get("/", environ_overrides={"REMOTE_ADDR": "192.0.2.5"}).status_code == 403
    c.get("/login")
    with c.session_transaction() as session:
        csrf = session["csrf"]
    assert c.post("/login", data={"csrf": csrf, "passcode": "other"}).status_code == 401
    assert c.post("/login", data={"csrf": csrf, "passcode": "local"}).status_code == 302
    assert c.post("/rename", data={"csrf": csrf}).status_code == 403
    with c.session_transaction() as session:
        csrf = session["csrf"]
    assert c.post("/rename", data={"csrf": csrf, "mac": MAC, "name": "   "}).status_code == 400
    assert c.post("/rename", data={"csrf": csrf, "mac": MAC, "name": "<Desk>"}).status_code == 303
    r = c.get("/")
    assert b"&lt;Desk&gt;" in r.data and b"DNS lookup failed" in r.data
    assert r.headers["Cache-Control"] == "no-store"
    assert c.post("/logout", data={"csrf": csrf}).status_code == 302
    assert c.get("/").status_code == 302


def test_once_and_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(monitor, "router_address", lambda: "10.44.0.254")
    monkeypatch.setattr(config, "DB_FILE", tmp_path / "once.db")
    monkeypatch.setattr(config, "NTFY_TOPIC", "")
    monkeypatch.setattr(monitor, "internet_check", lambda: (False, None))
    monkeypatch.setattr(monitor, "ping", lambda _: (True, 1))
    monkeypatch.setattr(monitor, "get_devices", MagicMock(side_effect=[OSError(), [], []]))
    assert monitor.main(["--once"]) == 1
    assert monitor.main(["--once"]) == 0
    monkeypatch.setattr(monitor, "internet_check", lambda: (True, 2))
    monkeypatch.setattr(monitor, "dns_check", lambda: True)
    assert monitor.main(["--once"]) == 0
    with closing(storage.connect(config.DB_FILE)) as db:
        assert db.execute("SELECT dns_up FROM checks ORDER BY rowid").fetchall() == [(None,), (None,), (1,)]


@pytest.mark.parametrize(
    ("system", "table"),
    [
        ("Windows", "0.0.0.0 0.0.0.0 10.44.0.7 10.44.0.8 30\n0.0.0.0 0.0.0.0 10.44.0.254 10.44.0.8 5"),
        ("Darwin", "   gateway: 10.44.0.254"),
        ("Linux", "default via 10.44.0.3 dev eth1 linkdown\ndefault via 10.44.0.254 dev eth0 metric 5"),
    ],
)
def test_local_route(monkeypatch, system, table):
    monkeypatch.setattr(config, "ROUTER_IP", None)
    monkeypatch.setattr(config, "LAN_CIDR", None)
    monkeypatch.setattr(checks, "SYSTEM", system)
    command = MagicMock(return_value=subprocess.CompletedProcess([], 0, table))
    monkeypatch.setattr(checks, "_command", command)
    assert checks.router_address() == "10.44.0.254"
    command.return_value.stdout = "10.44.0.9 at 02:00:00:00:00:09"
    monkeypatch.setattr(checks, "SYSTEM", "Linux")
    monkeypatch.setattr(config, "ROUTER_IP", "10.44.0.254")
    assert checks.get_devices() == [("10.44.0.9", "02:00:00:00:00:09")]


def test_no_private_gateway(db, monkeypatch):
    monkeypatch.setattr(config, "ROUTER_IP", None)
    monkeypatch.setattr(config, "LAN_CIDR", None)
    monkeypatch.setattr(checks, "SYSTEM", "Linux")
    command = MagicMock(return_value=subprocess.CompletedProcess([], 0, "default via 192.0.2.1 dev eth0"))
    monkeypatch.setattr(checks, "_command", command)
    assert checks.router_address() is None
    command.side_effect = FileNotFoundError()
    monkeypatch.setattr(monitor, "internet_check", lambda: (True, 9))
    monkeypatch.setattr(monitor, "dns_check", lambda: True)
    probe = MagicMock(side_effect=AssertionError("No gateway to probe"))
    monkeypatch.setattr(monitor, "ping", probe)
    monitor.run_check(db)
    monitor.run_scan(db)
    probe.assert_not_called()
    assert db.execute("SELECT internet_up,router_up FROM checks").fetchone() == (1, None)
    assert not db.execute("SELECT 1 FROM state WHERE key='observed'").fetchone()

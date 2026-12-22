"""SQLite persistence. A measurement and its pending notifications commit together."""

import logging
import os
import sqlite3
import stat
from datetime import UTC, datetime
from pathlib import Path

import alerts
import config
from analysis import parse_time, status_alert

DB_FILE = config.DB_FILE


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def private_file(path):
    path = Path(path)
    for suffix in ("", "-wal", "-shm", "-journal"):
        entry = Path(str(path) + suffix)
        try:
            info = entry.lstat()
        except FileNotFoundError:
            continue
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & 0x400
        ):
            raise ValueError("Expected a private regular file")
        if os.name == "posix" and info.st_uid != os.getuid():
            raise PermissionError("Unexpected database owner")
        if os.name == "posix":
            entry.chmod(0o600)
    if not path.exists():
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            private_file(path)


def connect(path=DB_FILE):
    if str(path) != ":memory:":
        private_file(path)
    db = sqlite3.connect(path, timeout=5)
    try:
        db.execute("PRAGMA journal_mode=WAL")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > 1:
            raise RuntimeError("Unsupported network database version")
        if not version:
            with db:
                db.execute("BEGIN IMMEDIATE")
                if not db.execute("PRAGMA user_version").fetchone()[0]:
                    _upgrade(db)
        return db
    except BaseException:
        db.close()
        raise


def _upgrade(db):
    db.execute("""CREATE TABLE IF NOT EXISTS checks (
        time TEXT, internet_up INTEGER, latency_ms REAL, router_up INTEGER, dns_up INTEGER)""")
    db.execute("""CREATE TABLE IF NOT EXISTS devices (
        mac TEXT PRIMARY KEY, ip TEXT, name TEXT, first_seen TEXT, last_seen TEXT)""")
    db.execute("CREATE TABLE state (key TEXT PRIMARY KEY,value TEXT NOT NULL)")
    db.execute("""CREATE TABLE outbox (
        id INTEGER PRIMARY KEY, channel TEXT NOT NULL, created TEXT NOT NULL,
        message TEXT NOT NULL, attempts INTEGER DEFAULT 0, retry_at REAL DEFAULT 0)""")

    # Original databases contain local wall time. Interpret it once in the host's timezone.
    def utc(s):
        return parse_time(s).isoformat(timespec="seconds")

    db.create_function("utc", 1, utc)
    db.execute("UPDATE checks SET time=utc(time), dns_up=CASE WHEN internet_up THEN dns_up END")
    db.execute("UPDATE devices SET first_seen=utc(first_seen), last_seen=utc(last_seen)")
    db.execute("CREATE INDEX checks_time ON checks(time)")
    db.execute("CREATE INDEX devices_seen ON devices(last_seen)")
    if db.execute("SELECT 1 FROM devices LIMIT 1").fetchone():
        db.execute("INSERT INTO state VALUES('baseline','yes')")
    db.execute("PRAGMA user_version=1")


def _event(db, when, message):
    if not message:
        return
    logging.info("%s %s", when, message)
    key = alerts.channel()
    if key:
        db.execute(
            "INSERT INTO outbox(channel,created,message) VALUES(?,?,?)",
            (key, when, message),
        )
        if db.execute(
            "DELETE FROM outbox WHERE id NOT IN (SELECT id FROM outbox ORDER BY id DESC LIMIT 256)"
        ).rowcount:
            logging.warning("Notification queue full. Oldest event expired.")


def save_check(db, internet_up, latency_ms, router_up, dns_up, when=None):
    stamp = parse_time(when or now()).isoformat(timespec="seconds")
    with db:
        db.execute("BEGIN IMMEDIATE")
        last = db.execute(
            "SELECT time,internet_up,dns_up FROM checks ORDER BY time DESC,rowid DESC LIMIT 1"
        ).fetchone()
        if last and stamp < last[0]:
            raise ValueError("Clock moved backwards")
        if last and (parse_time(stamp) - parse_time(last[0])).total_seconds() > 2 * config.CHECK_EVERY:
            last = None
        was_up = bool(last[1]) if last else None
        start = db.execute("SELECT value FROM state WHERE key='down'").fetchone()
        if not internet_up:
            dns_up = latency_ms = None
        db.execute(
            "INSERT INTO checks(time,internet_up,latency_ms,router_up,dns_up) VALUES(?,?,?,?,?)",
            (stamp, int(internet_up), latency_ms, router_up, dns_up),
        )
        _event(
            db,
            stamp,
            status_alert(was_up, internet_up, start[0] if start else None, stamp),
        )
        if internet_up:
            db.execute("DELETE FROM state WHERE key='down'")
            if was_up is False:
                db.execute("UPDATE outbox SET retry_at=0")
            if dns_up is False and (not last or last[2] != 0):
                _event(db, stamp, "DNS lookup failed while a connectivity check succeeded.")
            elif dns_up and last and last[2] == 0:
                _event(db, stamp, "DNS lookup recovered.")
        elif was_up is not False or not start:
            db.execute("INSERT OR REPLACE INTO state VALUES('down',?)", (stamp,))
    return stamp


def save_devices(db, devices, when=None):
    stamp = parse_time(when or now()).isoformat(timespec="seconds")
    new = []
    with db:
        db.execute("BEGIN IMMEDIATE")
        baseline = db.execute("SELECT 1 FROM state WHERE key='baseline'").fetchone()
        for ip, mac in devices:
            inserted = db.execute(
                "INSERT OR IGNORE INTO devices(mac,ip,name,first_seen,last_seen) VALUES (?,?,?,?,?)",
                (mac, ip, "", stamp, stamp),
            )
            if inserted.rowcount:
                new.append((ip, mac))
            else:
                db.execute(
                    "UPDATE devices SET ip=?,last_seen=? WHERE mac=? AND last_seen<=?",
                    (ip, stamp, mac, stamp),
                )
        if new and not baseline:
            db.execute("INSERT INTO state VALUES('baseline','yes')")
        elif new:
            _event(
                db,
                stamp,
                f"New local devices observed: {len(new)}. Details are on the dashboard.",
            )
        db.execute("INSERT OR REPLACE INTO state VALUES('observed',?)", (stamp,))
    return new


def rename_device(db, mac, name):
    name = name.strip()
    if not name or len(name) > 64 or not name.isprintable():
        raise ValueError("Invalid name")
    with db:
        return bool(db.execute("UPDATE devices SET name=? WHERE mac=?", (name, mac)).rowcount)

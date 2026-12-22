"""Saves check results and devices to a small database file (network.db).

SQLite is a database that lives in one file. Python has it built in, so
there's nothing to install.
"""

import sqlite3
from datetime import datetime

DB_FILE = "network.db"


def connect(path=DB_FILE):
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE IF NOT EXISTS checks (
        time TEXT, internet_up INTEGER, latency_ms REAL,
        router_up INTEGER, dns_up INTEGER)""")
    db.execute("""CREATE TABLE IF NOT EXISTS devices (
        mac TEXT PRIMARY KEY, ip TEXT, name TEXT,
        first_seen TEXT, last_seen TEXT)""")
    return db


def now():
    return datetime.now().isoformat(timespec="seconds")


def save_check(db, internet_up, latency_ms, router_up, dns_up, when=None):
    db.execute("INSERT INTO checks VALUES (?, ?, ?, ?, ?)",
               (when or now(), int(internet_up), latency_ms,
                int(router_up), int(dns_up)))
    db.commit()


def save_devices(db, devices, when=None):
    """Record devices seen. Returns the ones never seen before."""
    when = when or now()
    new = []
    for ip, mac in devices:
        row = db.execute("SELECT mac FROM devices WHERE mac = ?", (mac,)).fetchone()
        if row is None:
            db.execute("INSERT INTO devices VALUES (?, ?, ?, ?, ?)",
                       (mac, ip, "", when, when))
            new.append((ip, mac))
        else:
            db.execute("UPDATE devices SET ip = ?, last_seen = ? WHERE mac = ?",
                       (ip, when, mac))
    db.commit()
    return new


def rename_device(db, mac, name):
    db.execute("UPDATE devices SET name = ? WHERE mac = ?", (name, mac))
    db.commit()

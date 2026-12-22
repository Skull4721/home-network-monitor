"""Periodic measurements with independent notification and inventory workers."""

import argparse
import logging
import os
import sqlite3
import subprocess
import threading
import time
from contextlib import closing, contextmanager
from datetime import timedelta
from pathlib import Path

import alerts
import config
from analysis import parse_time
from checks import dns_check, get_devices, internet_check, ping, router_address
from storage import connect, now, private_file, save_check, save_devices


@contextmanager
def monitor_lock(path):
    lock = Path(str(path) + ".lock")
    private_file(lock)
    with lock.open("r+b") as file:
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("A monitor already holds this database lock") from exc
        yield


def run_check(db):
    up, latency = internet_check()
    address = router_address()
    router, _ = ping(address) if address else (None, None)
    dns = dns_check() if up else None
    stamp = save_check(db, up, latency, router, dns)
    logging.info(
        "%s connectivity=%s latency_ms=%s router=%s dns=%s",
        stamp,
        up,
        latency,
        router,
        dns,
    )


def run_scan(db):
    devices = get_devices()
    if devices is None:
        logging.info("No private router available. Device check skipped.")
        return
    new = save_devices(db, devices)
    logging.info("Local neighbours=%d new=%d", len(devices), len(new))


def flush(db):
    """One ordered consumer. A crash after remote acknowledgement may repeat an event."""
    key = alerts.channel()
    if not key:
        return
    cutoff = (parse_time(now()) - timedelta(days=1)).isoformat(timespec="seconds")
    with db:
        if db.execute("DELETE FROM outbox WHERE created<? OR channel!=?", (cutoff, key)).rowcount:
            logging.warning("Expired notifications older than a day or for a previous subscription")
    for _ in range(8):
        row = db.execute(
            "SELECT id,created,message,attempts,retry_at FROM outbox WHERE channel=? ORDER BY id LIMIT 1",
            (key,),
        ).fetchone()
        if not row or row[4] > time.time():
            return
        ident, stamp, message, attempts, _ = row
        delivered = alerts.send(f"{stamp} {message}", config.NTFY_TOPIC, config.NTFY_TOKEN)
        with db:
            if delivered:
                db.execute("DELETE FROM outbox WHERE id=?", (ident,))
            else:
                delay = min(900, 15 * 2 ** min(attempts, 6))
                db.execute(
                    "UPDATE outbox SET attempts=attempts+1,retry_at=? WHERE id=?",
                    (time.time() + delay, ident),
                )
                logging.warning("Notification pending. Next attempt in %d seconds", delay)
                return


def run_job(job, path):
    try:
        with closing(connect(path)) as db:
            job(db)
    except (
        OSError,
        subprocess.TimeoutExpired,
        sqlite3.Error,
        ValueError,
        RuntimeError,
    ) as exc:
        logging.error("%s unavailable (%s)", job.__name__, type(exc).__name__)
        return False
    return True


def periodic(job, path, interval, stop):
    deadline = time.monotonic()
    while not stop.is_set():
        run_job(job, path)
        deadline += interval
        remaining = deadline - time.monotonic()
        if remaining < 0:
            deadline = time.monotonic() + interval
            remaining = interval
        stop.wait(remaining)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    path = config.DB_FILE
    with monitor_lock(path):
        with closing(connect(path)):
            pass
        if args.once:
            return int(not all([run_job(job, path) for job in (run_check, run_scan, flush)]))
        stop = threading.Event()
        workers = []
        for job, interval in ((run_scan, config.SCAN_DEVICES_EVERY * 60), (flush, 15)):
            if job is flush and not config.NTFY_TOPIC:
                continue
            worker = threading.Thread(target=periodic, args=(job, path, interval, stop), daemon=True)
            worker.start()
            workers.append(worker)
        try:
            periodic(run_check, path, config.CHECK_EVERY, stop)
        except KeyboardInterrupt:
            logging.info("Stopping monitor")
        finally:
            stop.set()
            for worker in workers:
                worker.join(12)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

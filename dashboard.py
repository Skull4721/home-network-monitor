"""Local, authenticated dashboard with server-rendered charts."""

import logging
import secrets
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from hmac import compare_digest

from flask import Flask, abort, redirect, render_template, request, session, url_for
from waitress import serve

import config
import storage
from analysis import find_outages, parse_time, uptime_percent


def snapshot(db, hours, instant):
    since = (instant - timedelta(hours=hours)).isoformat(timespec="seconds")
    until = instant.isoformat(timespec="seconds")
    db.row_factory = sqlite3.Row
    db.execute("BEGIN")
    rows = db.execute(
        "SELECT * FROM checks WHERE time BETWEEN ? AND ? ORDER BY time,rowid", (since, until)
    ).fetchall()
    prior = db.execute(
        "SELECT time,internet_up FROM checks WHERE time<? ORDER BY time DESC,rowid DESC LIMIT 1", (since,)
    ).fetchone()
    devices = db.execute("SELECT * FROM devices ORDER BY last_seen DESC,mac LIMIT 250").fetchall()
    pending = db.execute("SELECT count(*) FROM outbox").fetchone()[0]
    last_scan = db.execute("SELECT value FROM state WHERE key='observed'").fetchone()
    db.rollback()
    gap = 2 * config.CHECK_EVERY
    stale = not rows or (instant - parse_time(rows[-1]["time"])).total_seconds() > gap
    samples = [(row["time"], row["internet_up"]) for row in rows]
    clipped = bool(
        rows
        and prior
        and not prior["internet_up"]
        and (parse_time(rows[0]["time"]) - parse_time(prior["time"])).total_seconds() <= gap
    )
    if clipped:
        samples.insert(0, (since, 0))
    outages = find_outages(samples, gap, stale)
    values = [row["latency_ms"] for row in rows if row["latency_ms"] is not None]
    peak = max([1, *values])
    lines = []
    previous = None
    for row in rows:
        at = parse_time(row["time"])
        delay = row["latency_ms"]
        if delay is not None:
            if previous is None or (at - previous).total_seconds() > gap:
                lines.append([])
            x = 1000 * (1 - (instant - at).total_seconds() / (3600 * hours))
            lines[-1].append(f"{x:.2f},{109 - delay * 100 / peak:.2f}")
        previous = at if delay is not None else None
    lines = [" ".join(line if len(line) > 1 else line * 2) for line in lines]
    uptime = uptime_percent([r["internet_up"] for r in rows])
    return dict(
        latest=rows[-1] if rows else None,
        uptime=uptime,
        measurements=len(rows),
        devices=devices,
        stale=stale,
        outages=outages,
        clipped=clipped,
        since=since,
        until=until,
        lines=lines,
        peak=peak,
        average=round(sum(values) / len(values), 1) if values else None,
        pending=pending,
        last_scan=last_scan[0] if last_scan else None,
        hours=hours,
    )


def create_app(path, passcode):
    if not passcode:
        raise ValueError("Dashboard access requires a passcode")
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=secrets.token_hex(32),
        SESSION_COOKIE_SAMESITE="Strict",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_NAME="home_monitor",
        MAX_CONTENT_LENGTH=4096,
        TRUSTED_HOSTS=["localhost", "127.0.0.1"],
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
    )

    @app.before_request
    def protect():
        if request.routing_exception is not None:
            return None
        if request.remote_addr != "127.0.0.1":
            abort(403)
        if request.endpoint == "static":
            return None
        session.setdefault("csrf", secrets.token_urlsafe(32))
        if request.method == "POST":
            if not compare_digest(request.form.get("csrf", "").encode(), session["csrf"].encode()):
                abort(403)
        if request.endpoint != "login" and not session.get("authenticated"):
            return redirect(url_for("login"))
        return None

    @app.after_request
    def headers(response):
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; style-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
            }
        )
        return response

    @app.errorhandler(sqlite3.Error)
    def unavailable(_):
        logging.getLogger(__name__).warning("Database temporarily unavailable")
        return "Network history is temporarily unavailable.", 503

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            if not compare_digest(request.form.get("passcode", "").encode(), passcode.encode()):
                return render_template("login.html", failed=True), 401
            session.clear()
            session.update(authenticated=True, csrf=secrets.token_urlsafe(32))
            return redirect("/")
        return render_template("login.html")

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect("/login")

    @app.get("/")
    def overview():
        hours = request.args.get("hours", 24, type=int)
        if hours not in (1, 24, 168):
            abort(400)
        with closing(storage.connect(path)) as db:
            data = snapshot(db, hours, datetime.now(UTC).replace(microsecond=0))
        return render_template("overview.html", **data)

    @app.post("/rename")
    def rename():
        try:
            with closing(storage.connect(path)) as db:
                found = storage.rename_device(db, request.form.get("mac", ""), request.form.get("name", ""))
        except ValueError:
            abort(400)
        if not found:
            abort(404)
        return redirect(url_for("overview", hours=request.form.get("hours", 24, type=int)), 303)

    return app


if __name__ == "__main__":
    key = secrets.token_urlsafe(18)
    print("Local dashboard at http://127.0.0.1:8501/", flush=True)
    print("Session password:", key, flush=True)
    serve(
        create_app(config.DB_FILE, key),
        host="127.0.0.1",
        port=8501,
        max_request_body_size=4096,
        max_request_header_size=16384,
    )

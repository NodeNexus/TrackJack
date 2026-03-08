"""TrackJack: watches a ride and tells an operator when something looks wrong."""
import csv
import io
import json
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path

import click
from flask import (Blueprint, Flask, Response, abort, current_app, flash, g, jsonify,
                   redirect, render_template, request, session, url_for)
from flask.cli import with_appcontext
from werkzeug.security import check_password_hash, generate_password_hash

import fleet
import risk

INDIA = timezone(timedelta(hours=5, minutes=30))
ROLES = ("passenger", "operator", "admin")
HOME = {"passenger": "site.ride", "operator": "site.operations", "admin": "site.operations"}
STILL_M = 30             # moving less than this counts as standing still
LOST_AFTER_S = 120       # no position for this long means the phone went quiet
MAX_ROUTE_POINTS = 2000
LOGIN_TRIES, LOGIN_WINDOW = 5, 600
DEMO_USERS = [("priya", "passenger", "passenger123"), ("operator1", "operator", "operator123"), ("admin", "admin", "admin123")]

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE, password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'passenger', phone TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS contacts (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, name TEXT NOT NULL, phone TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rides (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    destination TEXT NOT NULL, plate TEXT NOT NULL DEFAULT '', route TEXT NOT NULL,
    started_at REAL NOT NULL, ended_at REAL, lat REAL NOT NULL, lon REAL NOT NULL, updated_at REAL NOT NULL,
    still_lat REAL NOT NULL, still_lon REAL NOT NULL, still_since REAL NOT NULL,
    level TEXT NOT NULL DEFAULT 'safe', score REAL NOT NULL DEFAULT 0, reasons TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY, source TEXT NOT NULL UNIQUE, ride TEXT NOT NULL, rider TEXT NOT NULL, phone TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL, level TEXT NOT NULL, detail TEXT NOT NULL, lat REAL NOT NULL, lon REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'open', volunteer_id INTEGER REFERENCES volunteers(id) ON DELETE SET NULL,
    created_at REAL NOT NULL, updated_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS volunteers (id INTEGER PRIMARY KEY, name TEXT NOT NULL, area TEXT NOT NULL, phone TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS zones (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, lat REAL NOT NULL, lon REAL NOT NULL, radius_m REAL NOT NULL);
"""
# Sample values so the map is not empty. They are not based on crime statistics.
SAMPLE_ZONES = [("Example A", "risk", 21.0976, 78.9772, 1500), ("Example B", "caution", 21.1060, 79.0610, 900), ("Example C", "caution", 21.0950, 79.1200, 900)]
SAMPLE_VOLUNTEERS = [("Pooja", "Sitabuldi"), ("Arjun", "Dharampeth"), ("Rahul", "Sadar")]


def create_app(config=None):
    app = Flask(__name__)
    folder = Path(app.instance_path)
    app.config.update(DATABASE=os.environ.get("TRACKJACK_DB", str(folder / "trackjack.db")), DEMO=os.environ.get("TRACKJACK_DEMO") == "1",
                      MAX_CONTENT_LENGTH=1024 * 1024, SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE") == "1")
    app.config.update(config or {})
    app.config["SECRET_KEY"] = app.config.get("SECRET_KEY") or os.environ.get("SECRET_KEY") or saved_secret(folder)
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    app.extensions["failed_logins"] = {}
    app.teardown_appcontext(close_database)
    app.before_request(check_form_token)
    app.context_processor(lambda: {"user": current_user(), "form_token": form_token, "demo": current_app.config["DEMO"]})
    app.template_filter("when")(lambda moment: datetime.fromtimestamp(moment, INDIA).strftime("%d %b, %H:%M"))
    app.register_blueprint(site)
    app.cli.add_command(create_admin)
    with app.app_context():
        prepare_database()
    return app


def saved_secret(folder):
    path = folder / "secret_key"
    if not path.exists():
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_hex(32))
    return path.read_text().strip()


# --- Database ---------------------------------------------------------------

def db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"], timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_database(_error=None):
    connection = g.pop("db", None)
    if connection:
        connection.close()


def one(sql, *values):
    return db().execute(sql, values).fetchone()


def every(sql, *values):
    return [dict(row) for row in db().execute(sql, values)]


def save(sql, *values):
    cursor = db().execute(sql, values)
    db().commit()
    return cursor


def prepare_database():
    db().executescript(SCHEMA)
    if not one("SELECT 1 FROM zones"):
        db().executemany("INSERT INTO zones (name, kind, lat, lon, radius_m) VALUES (?, ?, ?, ?, ?)", SAMPLE_ZONES)
    if not one("SELECT 1 FROM volunteers"):
        db().executemany("INSERT INTO volunteers (name, area) VALUES (?, ?)", SAMPLE_VOLUNTEERS)
    if current_app.config["DEMO"]:
        for name, role, password in DEMO_USERS:
            if not one("SELECT 1 FROM users WHERE username = ?", name):
                db().execute("INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)", (name, generate_password_hash(password), role))
    db().commit()


@click.command("create-admin")
@click.argument("username")
@click.password_option()
@with_appcontext
def create_admin(username, password):
    """Create an administrator, or make an existing user one."""
    if len(password) < 8:
        raise click.ClickException("Use at least 8 characters.")
    save("INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'admin') "
         "ON CONFLICT (username) DO UPDATE SET password_hash = excluded.password_hash, role = 'admin'", username, generate_password_hash(password))
    click.echo(f"{username} is an administrator.")


# --- Signing in -------------------------------------------------------------

def current_user():
    if "user" not in g:
        g.user = one("SELECT * FROM users WHERE id = ?", session.get("user_id"))
    return g.user


def form_token():
    return session.setdefault("form_token", secrets.token_urlsafe(24))


def check_form_token():
    if request.method == "POST":
        sent = request.headers.get("X-Form-Token") or request.form.get("form_token", "")
        if not sent or not secrets.compare_digest(sent.encode(), session.get("form_token", "").encode()):
            if request.is_json:
                return jsonify(error="This page has expired. Reload it."), 400
            flash("That page had expired. Try again.")
            return redirect(url_for("site.home"))


def allow(*roles):
    def decorate(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = current_user()
            if user and user["role"] in roles:
                return view(*args, **kwargs)
            if request.path.startswith("/api/"):
                return jsonify(error="Sign in with an account that may do this."), 403 if user else 401
            if user:
                abort(403)
            return redirect(url_for("site.login"))
        return wrapped
    return decorate


site = Blueprint("site", __name__)


@site.get("/")
def home():
    return render_template("home.html")


@site.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html", demo_users=DEMO_USERS)
    name = request.form.get("username", "").strip()
    failures = current_app.extensions["failed_logins"]
    failures[name.lower()] = recent = [moment for moment in failures.get(name.lower(), []) if time.time() - moment < LOGIN_WINDOW]
    if len(recent) >= LOGIN_TRIES:
        flash("Too many wrong tries. Wait ten minutes.")
        return render_template("login.html", demo_users=DEMO_USERS), 429
    user = one("SELECT * FROM users WHERE username = ?", name)
    if user and check_password_hash(user["password_hash"], request.form.get("password", "")):
        failures.pop(name.lower(), None)
        session.clear()
        session["user_id"] = user["id"]
        return redirect(url_for(HOME[user["role"]]))
    recent.append(time.time())
    flash("That username and password do not match.")
    return render_template("login.html", demo_users=DEMO_USERS), 401


@site.route("/register", methods=["GET", "POST"])
def register():
    """New accounts are always passengers. An administrator can give someone another role."""
    if request.method == "GET":
        return render_template("register.html")
    name, password, phone = (request.form.get(key, "").strip() for key in ("username", "password", "phone"))
    if not re.fullmatch(r"[\w.-]{3,30}", name) or len(password) < 8 or not re.fullmatch(r"[+\d][\d ]{6,18}|", phone):
        flash("Use a username of 3 to 30 letters or digits, a password of at least 8 characters, and a valid phone number or none.")
        return render_template("register.html"), 400
    try:
        user_id = save("INSERT INTO users (username, password_hash, phone) VALUES (?, ?, ?)", name, generate_password_hash(password), phone).lastrowid
    except sqlite3.IntegrityError:
        flash("That username is taken.")
        return render_template("register.html"), 400
    session.clear()
    session["user_id"] = user_id
    return redirect(url_for("site.ride"))


@site.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("site.home"))


# --- Passenger --------------------------------------------------------------

def active_ride():
    return one("SELECT * FROM rides WHERE user_id = ? AND ended_at IS NULL ORDER BY id DESC", current_user()["id"])


@site.get("/ride")
@allow(*ROLES)
def ride():
    user_id = current_user()["id"]
    return render_template("ride.html", contacts=every("SELECT * FROM contacts WHERE user_id = ?", user_id),
                           trips=every("SELECT * FROM rides WHERE user_id = ? AND ended_at IS NOT NULL ORDER BY id DESC LIMIT 10", user_id))


@site.post("/contacts")
@allow(*ROLES)
def add_contact():
    name, phone = request.form.get("name", "").strip()[:60], request.form.get("phone", "").strip()
    if name and re.fullmatch(r"[+\d][\d ]{6,18}", phone):
        save("INSERT INTO contacts (user_id, name, phone) VALUES (?, ?, ?)", current_user()["id"], name, phone)
    else:
        flash("Enter a name and a phone number.")
    return redirect(url_for("site.ride"))


@site.post("/contacts/<int:contact_id>/delete")
@allow(*ROLES)
def delete_contact(contact_id):
    save("DELETE FROM contacts WHERE id = ? AND user_id = ?", contact_id, current_user()["id"])
    return redirect(url_for("site.ride"))


def read_point(data):
    """A (latitude, longitude) pair from a request, or a 400 error."""
    try:
        lat, lon = float(data["lat"]), float(data["lon"])
    except (KeyError, TypeError, ValueError):
        abort(400)
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):  # also refuses NaN
        abort(400)
    return lat, lon


def ride_status(row):
    """What a passenger may know about their own ride, including what the operator did."""
    if not row:
        return {"ride": None}
    incident = one("SELECT incidents.*, volunteers.name AS volunteer FROM incidents LEFT JOIN volunteers ON volunteer_id = volunteers.id "
                   "WHERE ride = ? ORDER BY incidents.id DESC", str(row["id"]))
    return {"ride": {"id": row["id"], "destination": row["destination"], "route": json.loads(row["route"]), "lat": row["lat"], "lon": row["lon"],
                     "level": row["level"], "reasons": json.loads(row["reasons"])},
            "incident": incident and {key: incident[key] for key in ("kind", "status", "volunteer")}}


@site.get("/api/ride")
@allow(*ROLES)
def get_ride():
    return jsonify(ride_status(active_ride()))


@site.post("/api/ride")
@allow(*ROLES)
def start_ride():
    data = request.get_json(silent=True) or {}
    lat, lon = read_point(data)
    route = data.get("route")
    if not isinstance(route, list) or not 2 <= len(route) <= MAX_ROUTE_POINTS:
        abort(400)
    route = [read_point({"lat": point[0], "lon": point[1]} if isinstance(point, list) and len(point) == 2 else {}) for point in route]
    if active_ride():
        return jsonify(error="End your current ride first."), 409
    now = time.time()
    save("INSERT INTO rides (user_id, destination, plate, route, started_at, lat, lon, updated_at, still_lat, still_lon, still_since) "
         "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", current_user()["id"], str(data.get("destination", ""))[:80] or "Pinned place",
         str(data.get("plate", ""))[:20], json.dumps(route), now, lat, lon, now, lat, lon, now)
    return jsonify(ride_status(active_ride())), 201


@site.post("/api/ride/position")
@allow(*ROLES)
def update_position():
    lat, lon = read_point(request.get_json(silent=True) or {})
    row, now = active_ride(), time.time()
    if not row:
        return jsonify(error="No ride is running."), 409
    moved = risk.distance_m((lat, lon), (row["still_lat"], row["still_lon"])) > STILL_M
    still = (lat, lon, now) if moved else (row["still_lat"], row["still_lon"], row["still_since"])
    result = assess_at((lat, lon), json.loads(row["route"]), now - still[2], now)
    save("UPDATE rides SET lat = ?, lon = ?, updated_at = ?, still_lat = ?, still_lon = ?, still_since = ?, level = ?, score = ?, reasons = ? WHERE id = ?",
         lat, lon, now, *still, result.level, result.score, json.dumps(result.reasons), row["id"])
    if result.level in risk.ALARM_LEVELS:
        open_incident(f"ride-{row['id']}", str(row["id"]), current_user()["username"], current_user()["phone"], "Ride looks wrong", result.level, "; ".join(result.reasons), lat, lon)
    return jsonify(ride_status(active_ride()))


@site.post("/api/ride/panic")
@allow(*ROLES)
def panic():
    """Tell the operators in this app. TrackJack cannot reach the police: the page offers a 112 call for that."""
    data, row = request.get_json(silent=True) or {}, active_ride()
    lat, lon = read_point(data if "lat" in data or not row else dict(row))
    source = f"panic-{current_user()['id']}-{int(time.time() // 60)}"
    open_incident(source, str(row["id"]) if row else "none", current_user()["username"], current_user()["phone"], "Panic button", "critical", "The passenger pressed the panic button.", lat, lon)
    return jsonify(ok=True), 201


@site.post("/api/ride/end")
@allow(*ROLES)
def end_ride():
    save("UPDATE rides SET ended_at = ? WHERE user_id = ? AND ended_at IS NULL", time.time(), current_user()["id"])
    return jsonify(ride=None)


# --- Risk and incidents -----------------------------------------------------

def assess_at(point, route, stopped_s, now):
    zone = risk.zone_at(point, every("SELECT * FROM zones"))
    return risk.assess(risk.distance_from_route_m(point, route), stopped_s, datetime.fromtimestamp(now, INDIA).hour, zone)


def open_incident(source, ride_id, rider, phone, kind, level, detail, lat, lon):
    """One incident per cause. While it is open, later reports update it instead of adding more."""
    now = time.time()
    save("INSERT INTO incidents (source, ride, rider, phone, kind, level, detail, lat, lon, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
         "ON CONFLICT (source) DO UPDATE SET level = excluded.level, detail = excluded.detail, lat = excluded.lat, lon = excluded.lon, updated_at = excluded.updated_at "
         "WHERE status != 'resolved'", source, ride_id, rider, phone, kind, level, detail, lat, lon, now, now)


def simulated_rides(now):
    for simulated in fleet.RIDES:
        place = fleet.position(simulated, now)
        point = (place["lat"], place["lon"])
        result = assess_at(point, simulated.route, place["stopped_s"], now)
        if result.level in risk.ALARM_LEVELS:
            open_incident(f"{simulated.id}-{place['lap']}", simulated.id, simulated.rider, "", "Ride looks wrong", result.level, "; ".join(result.reasons), *point)
        yield {"id": simulated.id, "rider": simulated.rider, "plate": simulated.plate, "destination": simulated.destination, "route": simulated.route,
               "lat": point[0], "lon": point[1], "level": result.level, "reasons": result.reasons, "seen_s": 0, "simulated": True}


@site.get("/operations")
@allow("operator", "admin")
def operations():
    return render_template("operations.html")


@site.get("/api/operations")
@allow("operator", "admin")
def operations_data():
    now = time.time()
    rides = [{"id": str(row["id"]), "rider": row["username"], "plate": row["plate"], "destination": row["destination"], "route": json.loads(row["route"]),
              "lat": row["lat"], "lon": row["lon"], "level": row["level"], "reasons": json.loads(row["reasons"]), "seen_s": round(now - row["updated_at"]), "simulated": False}
             for row in every("SELECT rides.*, username FROM rides JOIN users ON users.id = user_id WHERE ended_at IS NULL AND updated_at > ?", now - 6 * 3600)]
    for row in rides:
        if row["seen_s"] > LOST_AFTER_S:
            open_incident(f"quiet-{row['id']}", row["id"], row["rider"], "", "No signal", "high", "The phone stopped sending its position.", row["lat"], row["lon"])
    if current_app.config["DEMO"]:
        rides += simulated_rides(now)
        save("DELETE FROM incidents WHERE source LIKE 'SIM-%' AND created_at < ?", now - 2 * 3600)
    return jsonify(rides=rides, zones=every("SELECT * FROM zones"), volunteers=every("SELECT * FROM volunteers ORDER BY name"),
                   incidents=every("SELECT * FROM incidents WHERE status != 'resolved' ORDER BY level = 'critical' DESC, created_at DESC LIMIT 100"))


@site.post("/api/incidents/<int:incident_id>")
@allow("operator", "admin")
def change_incident(incident_id):
    data = request.get_json(silent=True) or {}
    if data.get("resolve") is True:
        changed = save("UPDATE incidents SET status = 'resolved', updated_at = ? WHERE id = ?", time.time(), incident_id).rowcount
    elif one("SELECT 1 FROM volunteers WHERE id = ?", data.get("volunteer_id")):
        changed = save("UPDATE incidents SET status = 'assigned', volunteer_id = ?, updated_at = ? WHERE id = ? AND status != 'resolved'",
                       data["volunteer_id"], time.time(), incident_id).rowcount
    else:
        abort(400)
    return (jsonify(ok=True), 200) if changed else (jsonify(error="That incident is closed."), 404)


# --- Administration ---------------------------------------------------------

@site.get("/admin")
@allow("admin")
def admin():
    return render_template("admin.html", users=every("SELECT id, username, role, phone FROM users ORDER BY username"), roles=ROLES,
                           zones=every("SELECT * FROM zones ORDER BY name"), volunteers=every("SELECT * FROM volunteers ORDER BY name"),
                           incidents=every("SELECT incidents.*, volunteers.name AS volunteer FROM incidents LEFT JOIN volunteers ON volunteer_id = volunteers.id ORDER BY incidents.id DESC LIMIT 50"))


@site.post("/admin/<action>")
@allow("admin")
def admin_action(action):
    form = request.form
    if action == "role" and form.get("role") in ROLES and form.get("id") != str(current_user()["id"]):
        save("UPDATE users SET role = ? WHERE id = ?", form["role"], form.get("id"))
    elif action == "zone" and form.get("kind") in risk.ZONE_STRENGTH and form.get("name", "").strip():
        lat, lon = read_point(form)
        radius = form.get("radius_m", type=float) or 0
        if not 50 <= radius <= 20000:
            abort(400)
        save("INSERT INTO zones (name, kind, lat, lon, radius_m) VALUES (?, ?, ?, ?, ?)", form["name"].strip()[:60], form["kind"], lat, lon, radius)
    elif action == "volunteer" and form.get("name", "").strip():
        save("INSERT INTO volunteers (name, area) VALUES (?, ?)", form["name"].strip()[:60], form.get("area", "").strip()[:60])
    elif action in ("delete-zone", "delete-volunteer"):
        save(f"DELETE FROM {'zones' if action == 'delete-zone' else 'volunteers'} WHERE id = ?", form.get("id"))
    else:
        flash("That change was not possible.")
    return redirect(url_for("site.admin"))


@site.get("/admin/incidents.csv")
@allow("admin")
def incidents_csv():
    rows = every("SELECT incidents.id, ride, rider, kind, level, detail, lat, lon, status, volunteers.name AS volunteer, created_at FROM incidents LEFT JOIN volunteers ON volunteer_id = volunteers.id ORDER BY incidents.id")
    text = io.StringIO()
    writer = csv.writer(text)
    writer.writerow(["id", "ride", "rider", "kind", "level", "detail", "lat", "lon", "status", "volunteer", "time"])
    for row in rows:
        values = [*list(row.values())[:-1], datetime.fromtimestamp(row["created_at"], INDIA).isoformat(timespec="seconds")]
        writer.writerow(["'" + value if isinstance(value, str) and value[:1] in "=+-@" else value for value in values])  # no spreadsheet formulas
    return Response(text.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=incidents.csv"})


if __name__ == "__main__":
    create_app().run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 5000)))

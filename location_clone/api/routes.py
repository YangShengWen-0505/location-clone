import json
import math
import re

from flask import Blueprint, current_app, jsonify, redirect, render_template, request, session, url_for

from location_clone import config, logger
from location_clone.api.middleware import require_api_key, secret_equals
from location_clone.api.ratelimit import RateLimiter
from location_clone.engine import CloneEngine, EngineError
from location_clone.geo import parse_coord

api_bp = Blueprint("api", __name__)
login_limiter = RateLimiter()

_SPLIT_WAYPOINTS = re.compile(r"[|\n]+")


def _engine() -> CloneEngine:
    return current_app.extensions["clone_engine"]


def _request_values() -> dict:
    """Read a JSON object, a form, or a plain-text body of key=value lines.

    MacroDroid sends text/plain key=value lines because a place name containing a
    quote would break hand-assembled JSON.
    """
    data = request.get_json(silent=True)
    if isinstance(data, dict):
        return data
    values: dict = dict(request.args.items())
    values.update(request.form.items())
    text = request.get_data(as_text=True) or ""
    if text and not request.form:
        for line in text.splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip()
    return values


def _optional_float(value) -> float | None:
    """Parse a number, ignoring blanks and unexpanded MacroDroid magic text."""
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _error(message: str, status: int = 400):
    return jsonify({"error": message}), status


@api_bp.route("/")
def index():
    return redirect(url_for("api.show_map"))


@api_bp.route("/login", methods=["GET", "POST"])
def login():
    address = request.remote_addr or "unknown"
    if request.method == "POST":
        retry = login_limiter.retry_after(address)
        if retry:
            logger.log_security(f"Dashboard login failed (throttled) from {address}")
            return render_template("login.html", error="Too many attempts. Try again later."), 429, {
                "Retry-After": str(retry),
            }
        key = request.form.get("api_key", "")
        if key and secret_equals(key, config.API_SECRET_KEY):
            login_limiter.clear(address)
            session["authenticated"] = True
            logger.log_security(f"Dashboard login succeeded from {address}", "info")
            return redirect(url_for("api.show_map"))
        logger.log_security(f"Dashboard login failed from {address}")
        if login_limiter.record_failure(address):
            return render_template("login.html", error="Too many attempts. Try again later."), 429
        return render_template("login.html", error="Invalid API key."), 401
    return render_template("login.html", error="")


@api_bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("api.login"))


@api_bp.route("/map")
def show_map():
    if not session.get("authenticated"):
        return redirect(url_for("api.login"))
    return render_template("map.html")


@api_bp.route("/api/source", methods=["POST"])
@require_api_key(allow_session=False)
def ingest_source():
    """Phone A reports its location here."""
    values = _request_values()
    coord = None
    if "loc" in values:
        coord = parse_coord(values.get("loc", ""))
    elif "lat" in values and "lng" in values:
        lat, lng = _optional_float(values.get("lat")), _optional_float(values.get("lng"))
        if lat is not None and lng is not None:
            coord = parse_coord(f"{lat},{lng}")
    if coord is None:
        return _error("Send loc=lat,lng (or lat and lng)")
    try:
        result = _engine().ingest_source(
            coord[0], coord[1],
            accuracy=_optional_float(values.get("accuracy")),
            speed=_optional_float(values.get("speed_mps")),
        )
    except ValueError as exc:
        return _error(str(exc))
    return jsonify(result), 200 if result["accepted"] else 202


@api_bp.route("/api/state")
@require_api_key()
def state():
    include_trails = request.args.get("trails", "1") != "0"
    data = _engine().snapshot(include_trails=include_trails)
    data["phone"] = current_app.extensions["phone_sender"].snapshot()
    return jsonify(data)


@api_bp.route("/api/control/<action>", methods=["POST"])
@require_api_key()
def control(action: str):
    engine = _engine()
    values = _request_values()
    try:
        if action == "start":
            engine.start()
        elif action == "stop":
            engine.stop()
        elif action == "follow":
            engine.follow()
        elif action == "hold":
            engine.hold()
        elif action == "rejoin":
            engine.rejoin()
        elif action == "snap":
            engine.snap()
        elif action == "detour":
            waypoints = values.get("waypoints")
            if waypoints is None:
                text = str(values.get("waypoints_text", ""))
                waypoints = [part.strip() for part in _SPLIT_WAYPOINTS.split(text) if part.strip()]
            if isinstance(waypoints, str):
                waypoints = [waypoints]
            if not isinstance(waypoints, list):
                return _error("waypoints must be a list")
            engine.detour(
                waypoints,
                preset=values.get("preset") or values.get("speed") or None,
                speed_mps=values.get("speed_mps"),
                dwell_s=values.get("dwell_s"),
                after=values.get("after") or "rejoin",
            )
        else:
            return _error(f"Unknown action: {action}", 404)
    except EngineError as exc:
        return _error(str(exc), 409)
    except ValueError as exc:
        return _error(str(exc))
    snapshot = engine.snapshot(include_trails=False)
    return jsonify({"ok": True, "mode": snapshot["mode"], "planning": snapshot["planning"]})


@api_bp.route("/api/settings", methods=["GET", "POST"])
@require_api_key()
def settings():
    engine = _engine()
    if request.method == "POST":
        values = request.get_json(silent=True)
        if not isinstance(values, dict):
            return _error("Send a JSON object")
        try:
            engine.update_settings(values)
        except ValueError as exc:
            return _error(str(exc))
        save_settings(engine)
    return jsonify(engine.settings.as_dict())


def save_settings(engine: CloneEngine) -> None:
    path = current_app.config.get("SETTINGS_PATH")
    if not path:
        return
    import os

    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(engine.settings.as_dict(), handle, indent=2)
    os.replace(tmp, path)

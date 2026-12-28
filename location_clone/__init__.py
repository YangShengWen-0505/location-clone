import hashlib
import json
import os
import threading
import time

from flask import Flask, request

from location_clone import config, logger
from location_clone.engine import CloneEngine, Settings
from location_clone.phone import PhoneSender
from location_clone.router import build_router

NOISY_GET_PATHS = {"/api/state", "/health", "/favicon.ico"}
QUIET_POST_PATHS = {"/api/source"}


def load_settings(path: str) -> Settings:
    settings = Settings()
    try:
        with open(path, encoding="utf-8") as handle:
            values = json.load(handle)
        if isinstance(values, dict):
            known = set(settings.as_dict())
            settings.update({key: value for key, value in values.items() if key in known})
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as exc:
        logger.log(f"Ignoring unreadable {path}: {exc}", "warning")
    return settings


def create_app(
    engine: CloneEngine | None = None,
    sender: PhoneSender | None = None,
    settings_path: str | None = config.SETTINGS_PATH,
) -> Flask:
    logger.init_logs()
    config.validate_runtime_config()
    if config.TIMEZONE_WARNING:
        logger.log(config.TIMEZONE_WARNING, "warning")
    if engine is None:
        router = build_router(config.GOOGLE_MAPS_API_KEY)
        if router.name == "straight":
            logger.log("GOOGLE_MAPS_API_KEY not set: detours use straight lines and need lat,lng waypoints",
                       "warning")
        engine = CloneEngine(router, settings=load_settings(settings_path) if settings_path else None)
    if sender is None:
        sender = PhoneSender(config.phone_url())
        if not config.phone_url():
            logger.log("CLONE_PHONE_TAILSCALE_IP not set: positions are computed but not sent", "warning")

    app = Flask(__name__)
    app.secret_key = hashlib.sha256(config.FLASK_SESSION_SECRET.encode("utf-8")).hexdigest()
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Strict",
        # Plain HTTP over Tailscale: a Secure cookie would never come back.
        SESSION_COOKIE_SECURE=False,
        MAX_CONTENT_LENGTH=64 * 1024,
        SETTINGS_PATH=settings_path,
    )
    app.extensions["clone_engine"] = engine
    app.extensions["phone_sender"] = sender

    @app.before_request
    def log_request_info():
        if request.path.startswith("/static/") or request.path in QUIET_POST_PATHS:
            return
        if request.method == "GET" and request.path in NOISY_GET_PATHS:
            return
        logger.log(f"Request: {request.method} {request.path} from {request.remote_addr}")

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        # OSM's tile servers need the origin as Referer; never the full path.
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if not request.path.startswith("/static/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    from location_clone.api.routes import api_bp

    app.register_blueprint(api_bp)

    @app.get("/health")
    def health():
        ok = sender.alive() or sender.status == "standby"
        return {"status": "ok" if ok else "degraded", "mode": engine.mode, "phone": sender.status}, 200

    return app


def run_ticks(
    engine: CloneEngine,
    sender: PhoneSender,
    stop: threading.Event,
    interval: float = 1.0,
    log_track: bool = True,
) -> None:
    """Advance the engine once per interval and push B's position to phone B."""
    sender.start()
    while not stop.is_set():
        started = time.monotonic()
        try:
            position = engine.tick()
            if position is not None:
                sender.send(*position)
                if log_track:
                    snap = engine.snapshot(include_trails=False)
                    source = snap["source"] or {}
                    logger.write_track({
                        "Mode": snap["mode"],
                        "SourceLat": source.get("lat", ""),
                        "SourceLng": source.get("lng", ""),
                        "SourceAgeSeconds": source.get("age_s", ""),
                        "CloneLat": f"{position[0]:.7f}",
                        "CloneLng": f"{position[1]:.7f}",
                        "DistanceMeters": snap["distance_m"] if snap["distance_m"] is not None else "",
                        "PhoneStatus": sender.status,
                    })
        except Exception as exc:  # keep ticking; one bad tick must not stop the clone
            logger.log(f"Tick failed: {exc}", "error")
        stop.wait(max(0.0, interval - (time.monotonic() - started)))


def ensure_dirs() -> None:
    os.makedirs(config.DATA_DIR, exist_ok=True)
    os.makedirs(config.LOG_DIR, exist_ok=True)

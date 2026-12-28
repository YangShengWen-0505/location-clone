"""Application log plus a daily CSV track of source (A) and clone (B)."""

import csv
import logging
import os
import threading
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler

from location_clone import config

_logger = logging.getLogger("location_clone")
_init_lock = threading.Lock()
_track_lock = threading.Lock()
_initialised = False

TRACK_HEADER = [
    "TimestampUTC", "Mode", "SourceLat", "SourceLng", "SourceAgeSeconds",
    "CloneLat", "CloneLng", "DistanceMeters", "PhoneStatus",
]


def init_logs(log_dir: str | None = None) -> None:
    global _initialised
    with _init_lock:
        if _initialised:
            return
        directory = log_dir or config.LOG_DIR
        os.makedirs(directory, exist_ok=True)
        _logger.setLevel(logging.INFO)
        formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
        # On Windows an IANA TZ value confuses the C runtime's localtime(), so
        # format timestamps with the configured zone explicitly.
        formatter.converter = lambda ts: datetime.fromtimestamp(ts, config.TIMEZONE).timetuple()
        file_handler = RotatingFileHandler(
            os.path.join(directory, "app.log"), maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
        )
        file_handler.setFormatter(formatter)
        console = logging.StreamHandler()
        console.setFormatter(formatter)
        _logger.addHandler(file_handler)
        _logger.addHandler(console)
        _initialised = True


def log(message: str, level: str = "info") -> None:
    getattr(_logger, level, _logger.info)(message)


def log_security(message: str, level: str = "warning") -> None:
    log(f"[SECURITY] {message}", level)


def write_track(row: dict, log_dir: str | None = None) -> None:
    """Append one row to logs/track-YYYY-MM-DD.csv (UTC date)."""
    now = datetime.now(timezone.utc)
    directory = log_dir or config.LOG_DIR
    path = os.path.join(directory, f"track-{now:%Y-%m-%d}.csv")
    values = [now.isoformat(timespec="milliseconds")] + [row.get(key, "") for key in TRACK_HEADER[1:]]
    with _track_lock:
        os.makedirs(directory, exist_ok=True)
        is_new = not os.path.exists(path)
        with open(path, "a", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            if is_new:
                writer.writerow(TRACK_HEADER)
            writer.writerow(values)

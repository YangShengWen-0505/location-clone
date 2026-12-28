import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Explicit process environment wins over the developer's local .env.
load_dotenv(os.path.join(BASE_DIR, ".env"), override=False)

if hasattr(time, "tzset") and "TZ" in os.environ:
    time.tzset()


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip().strip('"')


GOOGLE_MAPS_API_KEY = _env("GOOGLE_MAPS_API_KEY")
CLONE_PHONE_TAILSCALE_IP = _env("CLONE_PHONE_TAILSCALE_IP")
CLONE_PHONE_PORT = int(_env("CLONE_PHONE_PORT", "8080") or "8080")
API_SECRET_KEY = _env("API_SECRET_KEY")
API_ACCESS_KEY = _env("API_ACCESS_KEY", API_SECRET_KEY) or API_SECRET_KEY
FLASK_SESSION_SECRET = _env("FLASK_SESSION_SECRET", API_SECRET_KEY) or API_SECRET_KEY

DATA_DIR = os.path.join(BASE_DIR, "data")
LOG_DIR = os.path.join(BASE_DIR, "logs")
SETTINGS_PATH = os.path.join(DATA_DIR, "settings.json")


def phone_url() -> str:
    if not CLONE_PHONE_TAILSCALE_IP:
        return ""
    return f"http://{CLONE_PHONE_TAILSCALE_IP}:{CLONE_PHONE_PORT}/gps"


def validate_runtime_config() -> None:
    secrets = {
        "API_SECRET_KEY": API_SECRET_KEY,
        "API_ACCESS_KEY": API_ACCESS_KEY,
        "FLASK_SESSION_SECRET": FLASK_SESSION_SECRET,
    }
    missing = [name for name, value in secrets.items() if not value]
    if missing:
        raise RuntimeError(f"Missing required secret(s): {', '.join(missing)}")


def listen_spec(bind_host: str, port: int) -> list[str]:
    """Keep loopback alongside any shared interface (see README, Tailscale)."""
    host = (bind_host or "").strip().strip('"') or "127.0.0.1"
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    if host in {"0.0.0.0", "[::]"}:
        return [f"{host}:{port}"]
    if host in {"127.0.0.1", "localhost", "[::1]"}:
        return [f"127.0.0.1:{port}"]
    return [f"127.0.0.1:{port}", f"{host}:{port}"]


_TZ_NAME = _env("TZ", "Asia/Taipei") or "Asia/Taipei"
TIMEZONE_WARNING = ""
try:
    TIMEZONE = ZoneInfo(_TZ_NAME)
except Exception:
    TIMEZONE_WARNING = f"TZ='{_TZ_NAME}' is not a valid IANA timezone; falling back to Asia/Taipei"
    TIMEZONE = ZoneInfo("Asia/Taipei")


def local_now() -> datetime:
    return datetime.now(TIMEZONE)

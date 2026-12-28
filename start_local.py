"""Single-process launcher for Location Clone.

The dashboard/API runs in a background thread and the clone tick loop owns the
main thread. Ctrl+C (or VS Code's stop button) stops both.
"""

import os
import signal
import sys
import threading
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
os.chdir(BASE_DIR)
sys.path.insert(0, str(BASE_DIR))

_LOCK_PATH = BASE_DIR / "data" / "instance.lock"
_lock_handle = None


def _fail(message: str) -> None:
    print(f"[SYSTEM] {message}", file=sys.stderr, flush=True)
    raise SystemExit(1)


def acquire_instance_lock() -> bool:
    """OS-level lock held for the process lifetime; released even if the process is killed."""
    global _lock_handle
    _LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    handle = _LOCK_PATH.open("a+b")
    handle.seek(0)
    try:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return False
    _lock_handle = handle
    return True


def banner(host: str, port: int) -> str:
    lines = [
        "=====================================================",
        "[SYSTEM] Location Clone starting (web + clone engine)",
        f"[SYSTEM] Dashboard : http://127.0.0.1:{port}/map",
    ]
    if host in {"127.0.0.1", "localhost", "::1"}:
        lines.append("[SYSTEM] Network   : local only (set BIND_HOST to this PC's Tailscale IP for the phones)")
    elif host == "0.0.0.0":
        lines.append(f"[SYSTEM] Network   : all interfaces on port {port} -- exposed to the whole LAN")
    else:
        lines.append(f"[SYSTEM] Network   : http://{host}:{port}  (phones use this address)")
    lines.append("[SYSTEM] Stop      : press Ctrl+C, or use the stop button in VS Code")
    lines.append("=====================================================")
    return "\n".join(lines)


def main() -> int:
    try:
        from waitress import create_server
    except ModuleNotFoundError:
        _fail(
            "Dependencies are not installed. Run once:\n"
            "  py -3.12 -m venv .venv\n"
            "  .venv\\Scripts\\python -m pip install -r requirements.txt"
        )

    if not acquire_instance_lock():
        _fail(f"Location Clone is already running in {BASE_DIR}.")

    from location_clone import config, create_app, ensure_dirs, run_ticks

    ensure_dirs()
    host = os.getenv("BIND_HOST", "127.0.0.1").strip().strip('"') or "127.0.0.1"
    port = int(os.getenv("FLASK_PORT", "5080"))
    try:
        app = create_app()
    except RuntimeError as exc:
        _fail(f"{exc}. Copy .env.example to .env and fill it in.")
    listen = config.listen_spec(host, port)
    try:
        server = create_server(app, listen=" ".join(listen), threads=8)
    except OSError as exc:
        _fail(
            f"Cannot bind {', '.join(listen)} ({exc}).\n"
            "         Check that BIND_HOST is an address this PC owns (Tailscale connected) "
            "and that FLASK_PORT is free."
        )

    stop = threading.Event()

    def request_stop(_signum=None, _frame=None) -> None:
        stop.set()

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)

    threading.Thread(target=server.run, name="web", daemon=True).start()
    print(banner(host, port), flush=True)
    engine = app.extensions["clone_engine"]
    sender = app.extensions["phone_sender"]
    try:
        run_ticks(engine, sender, stop)
    finally:
        sender.close()
        server.close()
        print("[SYSTEM] Location Clone stopped.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

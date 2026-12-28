"""Delivers B's coordinate to phone B's MacroDroid /gps endpoint.

A single background thread sends the newest coordinate only: if phone B is slow,
stale positions are dropped instead of queueing up behind each other.
"""

import queue
import threading
import time

import requests

from location_clone import logger


class PhoneSender:
    def __init__(self, url: str, timeout: float = 1.0) -> None:
        self.url = url
        self.timeout = timeout
        self._queue: queue.Queue[tuple[float, float] | None] = queue.Queue(maxsize=1)
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.status = "standby" if not url else "waiting"
        self.last_success = ""
        self.last_error = ""
        self.heartbeat = 0.0

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._loop, name="phone-sender", daemon=True)
            self._thread.start()

    def close(self) -> None:
        self._put(None)

    def send(self, lat: float, lng: float) -> None:
        self.start()
        self._put((lat, lng))

    def _put(self, item) -> None:
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                pass
            try:
                self._queue.put_nowait(item)
            except queue.Full:
                pass

    def alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and time.monotonic() - self.heartbeat < 35)

    def _set_status(self, status: str, error: str = "") -> None:
        if status == "unreachable" and self.status != "unreachable":
            logger.log(f"Phone B unreachable: {error}", "warning")
        elif status == "ok" and self.status == "unreachable":
            logger.log("Phone B reachable again")
        self.status = status
        if status == "ok":
            self.last_success = time.strftime("%Y-%m-%dT%H:%M:%S")
        if error:
            self.last_error = error

    def _loop(self) -> None:
        with requests.Session() as session:
            while True:
                self.heartbeat = time.monotonic()
                try:
                    item = self._queue.get(timeout=1)
                except queue.Empty:
                    continue
                if item is None:
                    return
                if not self.url:
                    self._set_status("standby")
                    continue
                lat, lng = item
                try:
                    response = session.get(
                        self.url, params={"lat": f"{lat:.7f}", "lng": f"{lng:.7f}"}, timeout=self.timeout
                    )
                    response.raise_for_status()
                    self._set_status("ok")
                except requests.RequestException as exc:
                    self._set_status("unreachable", str(exc))

    def snapshot(self) -> dict:
        return {
            "status": self.status,
            "target": self.url or "(CLONE_PHONE_TAILSCALE_IP not set)",
            "last_success": self.last_success,
            "last_error": self.last_error,
        }

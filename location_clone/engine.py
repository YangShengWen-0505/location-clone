"""The clone engine: decides where phone B should be on every tick.

Modes
-----
idle    not running; nothing is sent to phone B.
follow  B tracks A's latest position (optionally delayed or offset). B never
        teleports: it chases A at a speed derived from A's own speed.
detour  B walks a planned path through user waypoints, ignoring A.
rejoin  B travels back to A (which may still be moving) and switches to
        follow once it is within rejoin_threshold_m.
hold    B stays where it is and keeps reporting that position.
"""

import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timezone
from typing import Any

from location_clone import logger
from location_clone.geo import LatLng, PathWalker, distance_m, interpolate, move_toward, offset, valid_coord
from location_clone.router import RouteError, Router, Waypoint, normalise_waypoint

MODES = ("idle", "follow", "detour", "rejoin", "hold")

# name -> (metres per second, Google travel mode)
SPEED_PRESETS: dict[str, tuple[float, str]] = {
    "walk": (1.4, "walking"),
    "jog": (2.8, "walking"),
    "bike": (5.0, "bicycling"),
    "scooter": (9.0, "driving"),
    "drive": (13.0, "driving"),
}
# Labels the MacroDroid dialogs send; kept next to the presets they map to.
PRESET_ALIASES = {
    "走路": "walk", "慢跑": "jog", "騎腳踏車": "bike", "騎機車": "scooter", "開車": "drive",
}
AFTER_ALIASES = {"回到A": "rejoin", "回到 A": "rejoin", "停在終點": "hold"}

MAX_WAYPOINTS = 20
REPLAN_DRIFT_M = 60.0
REPLAN_INTERVAL_S = 20.0
ROUTE_REJOIN_MIN_M = 150.0
SOURCE_JUMP_MPS = 120.0
TRAIL_SOURCE = 500
TRAIL_CLONE = 900


@dataclass
class Settings:
    follow_delay_s: float = 0.0
    offset_north_m: float = 0.0
    offset_east_m: float = 0.0
    catchup_seconds: float = 2.0
    max_speed_mps: float = 35.0
    detour_speed_mps: float = 1.4
    rejoin_speed_mps: float = 2.5
    rejoin_threshold_m: float = 15.0
    dwell_s: float = 0.0
    source_stale_s: float = 45.0
    max_accuracy_m: float = 150.0

    BOUNDS = {
        "follow_delay_s": (0, 600),
        "offset_north_m": (-500, 500),
        "offset_east_m": (-500, 500),
        "catchup_seconds": (1, 60),
        "max_speed_mps": (1, 80),
        "detour_speed_mps": (0.3, 40),
        "rejoin_speed_mps": (0.3, 40),
        "rejoin_threshold_m": (2, 300),
        "dwell_s": (0, 3600),
        "source_stale_s": (5, 900),
        "max_accuracy_m": (5, 5000),
    }

    def update(self, values: dict[str, Any]) -> list[str]:
        """Apply known keys; return the list of changed keys. Raises ValueError."""
        known = {field.name for field in fields(self)}
        unknown = set(values) - known
        if unknown:
            raise ValueError(f"Unknown setting(s): {', '.join(sorted(unknown))}")
        parsed: dict[str, float] = {}
        for key, raw in values.items():
            try:
                number = float(raw)
            except (TypeError, ValueError):
                raise ValueError(f"{key} must be a number") from None
            low, high = self.BOUNDS[key]
            if not low <= number <= high:
                raise ValueError(f"{key} must be between {low} and {high}")
            parsed[key] = number
        changed = [key for key, value in parsed.items() if getattr(self, key) != value]
        for key, value in parsed.items():
            setattr(self, key, value)
        return changed

    def as_dict(self) -> dict[str, float]:
        return asdict(self)


@dataclass
class Fix:
    lat: float
    lng: float
    t: float  # engine clock (monotonic seconds)
    received_at: str
    accuracy: float | None = None
    speed: float | None = None

    @property
    def point(self) -> LatLng:
        return (self.lat, self.lng)


@dataclass
class Detour:
    waypoints: list[LatLng]
    walker: PathWalker
    marks: list[float]  # travelled distance at which each waypoint is reached
    speed_mps: float
    dwell_s: float
    after: str
    progress: float = 0.0
    next_index: int = 0
    dwell_until: float | None = None


@dataclass
class Rejoin:
    walker: PathWalker | None = None
    progress: float = 0.0
    planned_at: float = -1e9


class EngineError(Exception):
    """A command that cannot run in the current state (HTTP 409)."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def resolve_speed(preset: str | None, speed_mps: Any, default: float) -> tuple[float, str]:
    """Return (speed, google travel mode) from a preset name/label or a number."""
    key = PRESET_ALIASES.get(str(preset or "").strip(), str(preset or "").strip().lower())
    if key:
        if key not in SPEED_PRESETS:
            raise ValueError(f"Unknown speed preset: {preset}")
        return SPEED_PRESETS[key]
    if speed_mps in (None, ""):
        return default, "walking" if default < 4 else "driving"
    try:
        value = float(speed_mps)
    except (TypeError, ValueError):
        raise ValueError("speed_mps must be a number") from None
    if not 0.3 <= value <= 40:
        raise ValueError("speed_mps must be between 0.3 and 40")
    mode = "walking" if value < 4 else "bicycling" if value < 7 else "driving"
    return value, mode


class CloneEngine:
    def __init__(
        self,
        router: Router,
        *,
        clock: Callable[[], float] = time.monotonic,
        settings: Settings | None = None,
        async_planning: bool = True,
    ) -> None:
        self.router = router
        self.clock = clock
        self.settings = settings or Settings()
        self.async_planning = async_planning
        self._lock = threading.RLock()
        self._fixes: deque[Fix] = deque(maxlen=900)
        self._source_trail: deque[LatLng] = deque(maxlen=TRAIL_SOURCE)
        self._clone_trail: deque[LatLng] = deque(maxlen=TRAIL_CLONE)
        self._events: deque[dict] = deque(maxlen=60)
        self._rejected_in_row = 0
        self.mode = "idle"
        self.clone: LatLng | None = None
        self.detour_state: Detour | None = None
        self.rejoin_state: Rejoin | None = None
        self.planning: str = ""
        self.last_error = ""
        self._plan_token = 0
        self._last_tick: float | None = None

    # ------------------------------------------------------------------ events
    def _event(self, message: str, level: str = "info") -> None:
        self._events.append({"at": _utc_now(), "level": level, "message": message})
        logger.log(message, level)

    # ------------------------------------------------------------------ source
    def ingest_source(
        self, lat: float, lng: float, *, accuracy: float | None = None, speed: float | None = None
    ) -> dict:
        if not valid_coord(lat, lng):
            raise ValueError("Invalid coordinate")
        now = self.clock()
        with self._lock:
            if accuracy is not None and accuracy > self.settings.max_accuracy_m:
                return {"accepted": False, "reason": f"accuracy {accuracy:.0f} m is worse than the limit"}
            if self._fixes:
                last = self._fixes[-1]
                dt = max(0.001, now - last.t)
                jump = distance_m(last.point, (lat, lng))
                if dt < 60 and jump / dt > SOURCE_JUMP_MPS and self._rejected_in_row < 3:
                    self._rejected_in_row += 1
                    return {"accepted": False, "reason": f"jump of {jump:.0f} m in {dt:.1f} s looks like a glitch"}
            self._rejected_in_row = 0
            first = not self._fixes
            self._fixes.append(Fix(lat, lng, now, _utc_now(), accuracy, speed))
            self._source_trail.append((lat, lng))
            if first:
                self._event("First location received from phone A")
            return {"accepted": True}

    def _latest(self) -> Fix | None:
        return self._fixes[-1] if self._fixes else None

    def source_stale(self, now: float) -> bool:
        latest = self._latest()
        return latest is None or now - latest.t > self.settings.source_stale_s

    def source_speed(self, now: float) -> float:
        """A's recent ground speed, from its fixes, falling back to the reported speed."""
        latest = self._latest()
        if latest is None or now - latest.t > self.settings.source_stale_s:
            return 0.0
        older = None
        for fix in reversed(self._fixes):
            if latest.t - fix.t >= 2.0:
                older = fix
                if latest.t - fix.t >= 10.0:
                    break
        if older is not None:
            return distance_m(older.point, latest.point) / (latest.t - older.t)
        return float(latest.speed or 0.0)

    def source_target(self, now: float) -> LatLng | None:
        """Where B should be when following: A's position, delayed and offset."""
        latest = self._latest()
        if latest is None:
            return None
        point = latest.point
        delay = self.settings.follow_delay_s
        if delay > 0:
            wanted = now - delay
            fixes = list(self._fixes)
            if wanted <= fixes[0].t:
                point = fixes[0].point
            else:
                for before, after in zip(fixes, fixes[1:]):
                    if before.t <= wanted <= after.t:
                        span = after.t - before.t
                        fraction = 0.0 if span <= 0 else (wanted - before.t) / span
                        point = interpolate(before.point, after.point, fraction)
                        break
        return offset(point, self.settings.offset_north_m, self.settings.offset_east_m)

    # ---------------------------------------------------------------- commands
    def start(self) -> None:
        """Start cloning: B appears exactly on A and follows from there."""
        with self._lock:
            now = self.clock()
            target = self.source_target(now)
            if target is None:
                raise EngineError("No location from phone A yet")
            self._cancel_plans()
            self.clone = target
            self._clone_trail.append(target)
            self.mode = "follow"
            self._last_tick = now
            self._event("Started: B is following A")

    def stop(self) -> None:
        with self._lock:
            self._cancel_plans()
            self.mode = "idle"
            self._event("Stopped: nothing is sent to phone B")

    def hold(self) -> None:
        with self._lock:
            self._require_running()
            self._cancel_plans()
            self.mode = "hold"
            self._event("Holding B at its current position")

    def snap(self) -> None:
        """Teleport B onto A immediately."""
        with self._lock:
            now = self.clock()
            target = self.source_target(now)
            if target is None:
                raise EngineError("No location from phone A yet")
            if self.mode == "idle":
                self._last_tick = now
            self._cancel_plans()
            self.clone = target
            self._clone_trail.append(target)
            self.mode = "follow"
            self._event("Snapped B onto A")

    def follow(self) -> None:
        """Go back to following; travels there smoothly if B is far away."""
        with self._lock:
            if self.mode == "idle" or self.clone is None:
                self.start()
                return
            now = self.clock()
            target = self.source_target(now)
            if target is None:
                raise EngineError("No location from phone A yet")
            if distance_m(self.clone, target) <= self.settings.rejoin_threshold_m:
                self._cancel_plans()
                self.mode = "follow"
                self._event("Following A")
            else:
                self.rejoin()

    def rejoin(self) -> None:
        with self._lock:
            self._require_running()
            if self._latest() is None:
                raise EngineError("No location from phone A yet")
            self._cancel_plans()
            self.mode = "rejoin"
            self.rejoin_state = Rejoin()
            self._event("Rejoining A")
            self._maybe_plan_rejoin(self.clock(), force=True)

    def detour(
        self,
        waypoints: list,
        *,
        preset: str | None = None,
        speed_mps: Any = None,
        dwell_s: Any = None,
        after: str = "rejoin",
    ) -> None:
        """Plan a path through waypoints, then walk it. Planning may run in the background."""
        if not waypoints:
            raise ValueError("At least one waypoint is required")
        if len(waypoints) > MAX_WAYPOINTS:
            raise ValueError(f"At most {MAX_WAYPOINTS} waypoints are allowed")
        stops = [normalise_waypoint(value) for value in waypoints]
        speed, travel_mode = resolve_speed(preset, speed_mps, self.settings.detour_speed_mps)
        after = AFTER_ALIASES.get(str(after or "").strip(), str(after or "rejoin").strip().lower())
        if after not in {"rejoin", "hold"}:
            raise ValueError("after must be rejoin or hold")
        if dwell_s in (None, ""):
            dwell = self.settings.dwell_s
        else:
            try:
                dwell = float(dwell_s)
            except (TypeError, ValueError):
                raise ValueError("dwell_s must be a number") from None
            if not 0 <= dwell <= 3600:
                raise ValueError("dwell_s must be between 0 and 3600")
        with self._lock:
            self._require_running()
            origin = self.clone
            self._cancel_plans()
            self._plan_token += 1
            token = self._plan_token
            self.planning = "detour"
            self.last_error = ""
            self._event(f"Planning detour through {len(stops)} waypoint(s)")

        def plan() -> None:
            try:
                path, marks, resolved = self._plan_path(origin, stops, travel_mode)
            except RouteError as exc:
                with self._lock:
                    if token == self._plan_token:
                        self.planning = ""
                        self.last_error = str(exc)
                        self._event(f"Detour planning failed: {exc}", "warning")
                return
            with self._lock:
                if token != self._plan_token:
                    return
                self.planning = ""
                walker = PathWalker(path)
                # PathWalker drops duplicate points, so recompute marks on its length scale.
                scale = walker.total / marks[-1] if marks[-1] > 0 else 0.0
                self.detour_state = Detour(
                    waypoints=resolved,
                    walker=walker,
                    marks=[mark * scale for mark in marks],
                    speed_mps=speed,
                    dwell_s=dwell,
                    after=after,
                )
                self.mode = "detour"
                self._event(
                    f"Detour started: {walker.total:.0f} m at {speed:.1f} m/s, then {after}"
                )

        self._run(plan)

    def _plan_path(
        self, origin: LatLng, stops: list[Waypoint], travel_mode: str
    ) -> tuple[list[LatLng], list[float], list[LatLng]]:
        path: list[LatLng] = [origin]
        marks: list[float] = []
        resolved: list[LatLng] = []
        travelled = 0.0
        current = origin
        for stop in stops:
            leg = self.router.route(current, stop, travel_mode)
            for previous, point in zip([path[-1], *leg], leg):
                travelled += distance_m(previous, point)
            path.extend(leg)
            current = leg[-1]
            marks.append(travelled)
            resolved.append(current)
        return path, marks, resolved

    def _maybe_plan_rejoin(self, now: float, force: bool = False) -> None:
        state = self.rejoin_state
        target = self.source_target(now)
        if state is None or target is None or self.clone is None or self.planning:
            return
        if self.router.name == "straight":
            return
        if distance_m(self.clone, target) < ROUTE_REJOIN_MIN_M:
            return
        if not force and now - state.planned_at < REPLAN_INTERVAL_S:
            return
        state.planned_at = now
        self._plan_token += 1
        token = self._plan_token
        self.planning = "rejoin"
        origin = self.clone
        speed = self._rejoin_speed(now)
        travel_mode = "walking" if speed < 4 else "driving"

        def plan() -> None:
            try:
                points = self.router.route(origin, target, travel_mode)
                walker = PathWalker(points)
            except (RouteError, ValueError) as exc:
                with self._lock:
                    if token == self._plan_token:
                        self.planning = ""
                        self._event(f"Rejoin routing failed, going straight: {exc}", "warning")
                return
            with self._lock:
                if token != self._plan_token or self.rejoin_state is not state:
                    return
                self.planning = ""
                # B kept moving while Google answered; start from its nearest progress.
                state.walker = walker
                state.progress = 0.0
                if self.clone is not None:
                    state.walker = PathWalker([self.clone, *walker.points[1:]])

        self._run(plan)

    def _run(self, job: Callable[[], None]) -> None:
        if self.async_planning:
            threading.Thread(target=job, name="planner", daemon=True).start()
        else:
            job()

    def _cancel_plans(self) -> None:
        self._plan_token += 1
        self.planning = ""
        self.detour_state = None
        self.rejoin_state = None

    def _require_running(self) -> None:
        if self.mode == "idle" or self.clone is None:
            raise EngineError("Clone is not running; start it first")

    def update_settings(self, values: dict[str, Any]) -> list[str]:
        with self._lock:
            changed = self.settings.update(values)
            if changed:
                self._event(f"Settings changed: {', '.join(changed)}")
            return changed

    # -------------------------------------------------------------------- tick
    def _rejoin_speed(self, now: float) -> float:
        speed = max(self.settings.rejoin_speed_mps, self.source_speed(now) * 1.5)
        return min(speed, self.settings.max_speed_mps)

    def tick(self) -> LatLng | None:
        """Advance B by the time since the previous tick; return B's position, or None when idle."""
        with self._lock:
            now = self.clock()
            dt = 0.0 if self._last_tick is None else max(0.0, min(now - self._last_tick, 10.0))
            self._last_tick = now
            if self.mode == "idle" or self.clone is None:
                return None
            if self.mode == "follow":
                self._tick_follow(now, dt)
            elif self.mode == "detour":
                self._tick_detour(now, dt)
            elif self.mode == "rejoin":
                self._tick_rejoin(now, dt)
            self._clone_trail.append(self.clone)
            return self.clone

    def _tick_follow(self, now: float, dt: float) -> None:
        if self.source_stale(now):
            return  # keep B still until A reports again
        target = self.source_target(now)
        if target is None:
            return
        gap = distance_m(self.clone, target)
        if gap < 0.5:
            self.clone = target
            return
        speed = max(self.source_speed(now) * 1.15, gap / self.settings.catchup_seconds, 0.5)
        speed = min(speed, self.settings.max_speed_mps)
        self.clone = move_toward(self.clone, target, speed * dt)

    def _tick_detour(self, now: float, dt: float) -> None:
        detour = self.detour_state
        if detour is None:
            self.mode = "hold"
            return
        if detour.dwell_until is not None:
            if now < detour.dwell_until:
                return
            detour.dwell_until = None
        if detour.next_index >= len(detour.marks):
            self._finish_detour()
            return
        next_mark = detour.marks[detour.next_index]
        detour.progress = min(detour.progress + detour.speed_mps * dt, next_mark)
        self.clone = detour.walker.position_at(detour.progress)
        if detour.progress >= next_mark - 1e-6:
            detour.next_index += 1
            self._event(f"Reached detour waypoint {detour.next_index}/{len(detour.marks)}")
            if detour.dwell_s > 0:
                detour.dwell_until = now + detour.dwell_s
            elif detour.next_index >= len(detour.marks):
                self._finish_detour()

    def _finish_detour(self) -> None:
        after = self.detour_state.after if self.detour_state else "hold"
        self.detour_state = None
        if after == "rejoin" and self._latest() is not None:
            self.mode = "rejoin"
            self.rejoin_state = Rejoin()
            self._event("Detour finished, rejoining A")
            self._maybe_plan_rejoin(self.clock(), force=True)
        else:
            self.mode = "hold"
            self._event("Detour finished, holding at the last waypoint")

    def _tick_rejoin(self, now: float, dt: float) -> None:
        target = self.source_target(now)
        state = self.rejoin_state
        if target is None or state is None:
            self.mode = "hold"
            return
        step = self._rejoin_speed(now) * dt
        if state.walker is not None and state.progress < state.walker.total:
            state.progress = min(state.progress + step, state.walker.total)
            self.clone = state.walker.position_at(state.progress)
            if distance_m(state.walker.end, target) > REPLAN_DRIFT_M:
                self._maybe_plan_rejoin(now)
        else:
            self.clone = move_toward(self.clone, target, step)
            self._maybe_plan_rejoin(now)
        if distance_m(self.clone, target) <= self.settings.rejoin_threshold_m:
            self._cancel_plans()
            self.mode = "follow"
            self._event("Rejoined A, following again")

    # ---------------------------------------------------------------- snapshot
    def snapshot(self, include_trails: bool = True) -> dict:
        with self._lock:
            now = self.clock()
            latest = self._latest()
            target = self.source_target(now)
            source = None
            if latest is not None:
                source = {
                    "lat": latest.lat,
                    "lng": latest.lng,
                    "received_at": latest.received_at,
                    "age_s": round(now - latest.t, 1),
                    "accuracy_m": latest.accuracy,
                    "speed_mps": round(self.source_speed(now), 2),
                    "stale": self.source_stale(now),
                }
            data: dict[str, Any] = {
                "mode": self.mode,
                "planning": self.planning,
                "last_error": self.last_error,
                "router": self.router.name,
                "source": source,
                "target": list(target) if target else None,
                "clone": list(self.clone) if self.clone else None,
                "distance_m": round(distance_m(self.clone, target), 1) if self.clone and target else None,
                "settings": self.settings.as_dict(),
                "detour": None,
                "rejoin_path": None,
                "events": list(self._events)[-20:],
            }
            if self.detour_state is not None:
                detour = self.detour_state
                data["detour"] = {
                    "waypoints": [list(point) for point in detour.waypoints],
                    "remaining_path": [list(p) for p in detour.walker.remaining_points(detour.progress)],
                    "progress_m": round(detour.progress, 1),
                    "total_m": round(detour.walker.total, 1),
                    "next_index": detour.next_index,
                    "dwell_remaining_s": (
                        round(max(0.0, detour.dwell_until - now), 1) if detour.dwell_until else 0
                    ),
                    "speed_mps": detour.speed_mps,
                    "after": detour.after,
                }
            state = self.rejoin_state
            if state is not None and state.walker is not None and state.progress < state.walker.total:
                data["rejoin_path"] = [list(p) for p in state.walker.remaining_points(state.progress)]
            if include_trails:
                data["source_trail"] = [list(point) for point in self._source_trail]
                data["clone_trail"] = [list(point) for point in self._clone_trail]
            return data

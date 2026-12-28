import pytest
from conftest import ORIGIN, east, north

from location_clone.engine import CloneEngine, EngineError, Settings, resolve_speed
from location_clone.geo import distance_m


def feed(engine, clock, point, seconds=0.0, **kwargs):
    clock.advance(seconds)
    return engine.ingest_source(point[0], point[1], **kwargs)


def run(engine, clock, seconds, step=1.0):
    position = None
    for _ in range(int(seconds / step)):
        clock.advance(step)
        position = engine.tick()
    return position


def test_start_requires_a_source(engine):
    with pytest.raises(EngineError):
        engine.start()
    assert engine.tick() is None


def test_start_places_b_on_a_and_follows(engine, clock):
    feed(engine, clock, ORIGIN)
    engine.start()
    assert engine.mode == "follow"
    assert engine.clone == ORIGIN
    # A walks east at ~1.4 m/s, reporting every 5 s.
    for i in range(1, 7):
        feed(engine, clock, east(7 * i))
        run(engine, clock, 5)
    target = east(42)
    assert distance_m(engine.clone, target) < 3
    assert engine.mode == "follow"


def test_follow_moves_smoothly_instead_of_teleporting(engine, clock):
    feed(engine, clock, ORIGIN)
    engine.start()
    # A suddenly reports 200 m away after 10 s (e.g. GPS caught up); B must not jump.
    feed(engine, clock, east(200), seconds=10)
    engine.tick()
    first = distance_m(ORIGIN, engine.clone)
    assert 0 < first <= engine.settings.max_speed_mps * 10 + 0.5
    assert first < 200
    clock.advance(1)
    before = engine.clone
    engine.tick()
    assert distance_m(before, engine.clone) <= engine.settings.max_speed_mps + 0.5


def test_follow_holds_still_when_source_goes_stale(engine, clock):
    feed(engine, clock, ORIGIN)
    engine.start()
    feed(engine, clock, east(30), seconds=1)
    clock.advance(engine.settings.source_stale_s + 1)
    engine.tick()
    frozen = engine.clone
    run(engine, clock, 10)
    assert engine.clone == frozen
    assert engine.snapshot()["source"]["stale"] is True


def test_follow_delay_replays_a_trail(engine, clock):
    engine.update_settings({"follow_delay_s": 20})
    feed(engine, clock, ORIGIN)
    for i in range(1, 9):
        feed(engine, clock, east(10 * i), seconds=5)
    # Now t=40 s after the first fix; 20 s ago A was at 40 m.
    target = engine.source_target(clock())
    assert distance_m(target, east(40)) < 0.5


def test_offset_shifts_the_target(engine, clock):
    engine.update_settings({"offset_north_m": 30})
    feed(engine, clock, ORIGIN)
    engine.start()
    assert distance_m(engine.clone, north(30)) < 0.2


def test_glitch_jumps_are_rejected_then_accepted_after_repeats(engine, clock):
    feed(engine, clock, ORIGIN)
    far = east(5000)
    results = [feed(engine, clock, far, seconds=1)["accepted"] for _ in range(4)]
    assert results == [False, False, False, True]


def test_poor_accuracy_is_rejected(engine, clock):
    result = feed(engine, clock, ORIGIN, accuracy=900)
    assert result["accepted"] is False
    assert engine.snapshot()["source"] is None


def test_detour_walks_waypoints_then_rejoins(engine, clock):
    feed(engine, clock, ORIGIN)
    engine.start()
    wp = north(100)
    engine.detour([f"{wp[0]},{wp[1]}"], speed_mps=5, after="rejoin")
    assert engine.mode == "detour"
    run(engine, clock, 10)
    assert distance_m(engine.clone, north(50)) < 1
    run(engine, clock, 11)
    assert engine.mode == "rejoin"
    # A stood still at ORIGIN; B travels back and switches to follow.
    for _ in range(12):
        feed(engine, clock, ORIGIN)
        run(engine, clock, 5)
    assert engine.mode == "follow"
    assert distance_m(engine.clone, ORIGIN) < engine.settings.rejoin_threshold_m


def test_rejoin_catches_a_moving_source(engine, clock):
    feed(engine, clock, ORIGIN)
    engine.start()
    engine.detour([list(north(200))], speed_mps=10, after="hold")
    run(engine, clock, 25)
    assert engine.mode == "hold"
    engine.rejoin()
    a_pos = ORIGIN
    for i in range(60):
        a_pos = east(1.4 * 5 * (i + 1))
        feed(engine, clock, a_pos)
        run(engine, clock, 5)
        if engine.mode == "follow":
            break
    assert engine.mode == "follow"


def test_detour_dwells_at_each_waypoint(engine, clock):
    feed(engine, clock, ORIGIN)
    engine.start()
    engine.detour([list(north(10)), list(north(20))], speed_mps=10, dwell_s=5, after="hold")
    run(engine, clock, 1)
    assert distance_m(engine.clone, north(10)) < 0.5
    run(engine, clock, 4)
    assert distance_m(engine.clone, north(10)) < 0.5  # still dwelling
    run(engine, clock, 3)
    assert distance_m(engine.clone, north(20)) < 0.5
    run(engine, clock, 6)
    assert engine.mode == "hold"


def test_detour_with_place_name_needs_google(engine, clock):
    feed(engine, clock, ORIGIN)
    engine.start()
    engine.detour(["台北101"])
    assert engine.mode == "follow"
    assert "GOOGLE_MAPS_API_KEY" in engine.last_error


def test_detour_requires_running(engine, clock):
    feed(engine, clock, ORIGIN)
    with pytest.raises(EngineError):
        engine.detour([list(north(10))])


def test_hold_freezes_b(engine, clock):
    feed(engine, clock, ORIGIN)
    engine.start()
    engine.hold()
    feed(engine, clock, east(30), seconds=1)
    run(engine, clock, 10)
    assert engine.clone == ORIGIN


def test_follow_from_far_away_rejoins_smoothly(engine, clock):
    feed(engine, clock, ORIGIN)
    engine.start()
    engine.detour([list(north(300))], speed_mps=20, after="hold")
    run(engine, clock, 20)
    engine.follow()
    assert engine.mode == "rejoin"


def test_snap_and_stop(engine, clock):
    feed(engine, clock, ORIGIN)
    engine.start()
    engine.hold()
    feed(engine, clock, east(80), seconds=1)
    engine.snap()
    assert engine.clone == east(80)
    engine.stop()
    assert engine.tick() is None


class FakeGoogle:
    name = "google"

    def __init__(self):
        self.calls = []

    def route(self, origin, destination, travel_mode="walking"):
        self.calls.append((origin, destination, travel_mode))
        if isinstance(destination, str):
            destination = north(100, ORIGIN)
        corner = (origin[0], destination[1])  # an L-shaped "street" path
        return [origin, corner, destination]


def test_google_router_paths_are_used_for_detour_and_rejoin(clock):
    router = FakeGoogle()
    engine = CloneEngine(router, clock=clock, async_planning=False)
    feed(engine, clock, ORIGIN)
    engine.start()
    engine.detour(["Somewhere"], preset="走路", after="rejoin")
    assert router.calls[0][2] == "walking"
    assert engine.detour_state.walker.total == pytest.approx(100, abs=0.5)
    # Walk the whole detour, then the rejoin is routed because B is > 150 m away.
    feed(engine, clock, east(400))
    for _ in range(100):
        feed(engine, clock, east(400))
        run(engine, clock, 5)
        if engine.mode != "detour":
            break
    assert engine.mode in {"rejoin", "follow"}
    assert len(router.calls) >= 2


def test_settings_validation():
    settings = Settings()
    with pytest.raises(ValueError):
        settings.update({"max_speed_mps": 999})
    with pytest.raises(ValueError):
        settings.update({"nope": 1})
    assert settings.update({"dwell_s": "30"}) == ["dwell_s"]


def test_resolve_speed_presets_and_aliases():
    assert resolve_speed("走路", None, 1.4) == (1.4, "walking")
    assert resolve_speed("drive", None, 1.4) == (13.0, "driving")
    assert resolve_speed(None, "6", 1.4) == (6.0, "bicycling")
    with pytest.raises(ValueError):
        resolve_speed("teleport", None, 1.4)

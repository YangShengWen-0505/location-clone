import json

import pytest
from conftest import ORIGIN, north

from location_clone import create_app
from location_clone.api.middleware import api_limiter
from location_clone.api.routes import login_limiter
from location_clone.phone import PhoneSender

KEY = {"API-ACCESS-KEY": "test-api-access-secret"}


@pytest.fixture
def app(engine, tmp_path):
    api_limiter.reset()
    login_limiter.reset()
    return create_app(engine=engine, sender=PhoneSender(""), settings_path=str(tmp_path / "settings.json"))


@pytest.fixture
def client(app):
    return app.test_client()


def test_source_requires_key(client):
    assert client.post("/api/source", json={"loc": "25,121"}).status_code == 401


def test_source_accepts_json_and_macrodroid_text(client, engine):
    response = client.post("/api/source", json={"lat": ORIGIN[0], "lng": ORIGIN[1]}, headers=KEY)
    assert response.status_code == 200
    body = f"loc={ORIGIN[0]},{ORIGIN[1]}\naccuracy=[last_loc_accuracy]"
    response = client.post("/api/source", data=body, headers={**KEY, "Content-Type": "text/plain"})
    assert response.status_code == 200
    assert engine.snapshot()["source"]["lat"] == ORIGIN[0]


def test_source_rejects_garbage(client):
    response = client.post("/api/source", data="loc=[last_loc_latlong]",
                           headers={**KEY, "Content-Type": "text/plain"})
    assert response.status_code == 400


def test_control_flow_and_state(client, engine):
    assert client.post("/api/control/start", headers=KEY).status_code == 409
    client.post("/api/source", json={"loc": f"{ORIGIN[0]},{ORIGIN[1]}"}, headers=KEY)
    assert client.post("/api/control/start", headers=KEY).get_json()["mode"] == "follow"
    wp = north(80)
    body = f"waypoints_text={wp[0]},{wp[1]}\nspeed=慢跑\nafter=停在終點"
    response = client.post("/api/control/detour", data=body.encode("utf-8"),
                           headers={**KEY, "Content-Type": "text/plain; charset=utf-8"})
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["mode"] == "detour"
    assert engine.detour_state.speed_mps == 2.8 and engine.detour_state.after == "hold"
    state = client.get("/api/state", headers=KEY).get_json()
    assert state["mode"] == "detour" and state["detour"]["total_m"] > 0
    assert state["phone"]["status"] == "standby"
    assert client.post("/api/control/nope", headers=KEY).status_code == 404


def test_detour_validation_errors(client):
    client.post("/api/source", json={"loc": f"{ORIGIN[0]},{ORIGIN[1]}"}, headers=KEY)
    client.post("/api/control/start", headers=KEY)
    response = client.post("/api/control/detour", json={"waypoints": []}, headers=KEY)
    assert response.status_code == 400
    response = client.post("/api/control/detour", json={"waypoints": ["25,121"], "preset": "rocket"}, headers=KEY)
    assert response.status_code == 400


def test_settings_roundtrip_persists(client, app):
    response = client.post("/api/settings", json={"rejoin_speed_mps": 3.5}, headers=KEY)
    assert response.status_code == 200
    with open(app.config["SETTINGS_PATH"], encoding="utf-8") as handle:
        assert json.load(handle)["rejoin_speed_mps"] == 3.5
    assert client.post("/api/settings", json={"rejoin_speed_mps": -1}, headers=KEY).status_code == 400


def test_dashboard_login(client):
    assert client.get("/map").status_code == 302
    assert client.post("/login", data={"api_key": "wrong"}).status_code == 401
    response = client.post("/login", data={"api_key": "test-dashboard-secret"})
    assert response.status_code == 302
    assert client.get("/map").status_code == 200
    # A session works for monitoring and control, but not for the phone-A source endpoint.
    assert client.get("/api/state").status_code == 200
    assert client.post("/api/source", json={"loc": "25,121"}).status_code == 401


def test_wrong_keys_are_throttled(client):
    bad = {"API-ACCESS-KEY": "nope"}
    codes = [client.get("/api/state", headers=bad).status_code for _ in range(6)]
    assert codes[-1] == 429

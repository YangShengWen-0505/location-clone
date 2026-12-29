import polyline
import pytest

from location_clone.router import ROUTES_URL, GoogleRouter, RouteError


class FakeResponse:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, json, headers, timeout):
        self.calls.append({"url": url, "json": json, "headers": headers})
        return self.responses.pop(0)


def encoded(points):
    return {"routes": [{"polyline": {"encodedPolyline": polyline.encode(points)}}]}


def test_routes_api_request_and_decode():
    session = FakeSession(FakeResponse(200, encoded([(25.0, 121.0), (25.001, 121.001)])))
    router = GoogleRouter("k", session=session)
    points = router.route((25.0, 121.0), (25.0012, 121.0012), "bicycling")

    call = session.calls[0]
    assert call["url"] == ROUTES_URL
    assert call["headers"]["X-Goog-Api-Key"] == "k"
    assert call["headers"]["X-Goog-FieldMask"] == "routes.polyline.encodedPolyline"
    assert call["json"]["travelMode"] == "BICYCLE"
    assert call["json"]["destination"] == {"location": {"latLng": {"latitude": 25.0012, "longitude": 121.0012}}}
    assert points[0] == (25.0, 121.0)
    assert points[-1] == (25.0012, 121.0012)
    assert len(points) == 4


def test_place_name_uses_address_and_falls_back_to_walking():
    session = FakeSession(FakeResponse(200, {}), FakeResponse(200, encoded([(25.0, 121.0), (25.01, 121.0)])))
    router = GoogleRouter("k", session=session)
    points = router.route((25.0, 121.0), "台北車站", "driving")

    assert session.calls[0]["json"]["destination"] == {"address": "台北車站"}
    assert session.calls[0]["json"]["travelMode"] == "DRIVE"
    assert session.calls[1]["json"]["travelMode"] == "WALK"
    assert points[-1] == pytest.approx((25.01, 121.0))


def test_http_error_for_place_name_is_route_error():
    session = FakeSession(FakeResponse(403, {"error": {"message": "API key not valid"}}))
    with pytest.raises(RouteError, match="API key not valid"):
        GoogleRouter("k", session=session).route((25.0, 121.0), "somewhere")


def test_http_error_for_coordinate_falls_back_to_straight_line():
    session = FakeSession(FakeResponse(500, {}))
    points = GoogleRouter("k", session=session).route((25.0, 121.0), (25.1, 121.1))
    assert points == [(25.0, 121.0), (25.1, 121.1)]

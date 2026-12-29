"""Path planning for detours and rejoins.

GoogleRouter follows real streets with the Routes API. StraightRouter needs
no key and walks a straight line between coordinates; it cannot resolve place
names.
"""

from typing import Protocol

import polyline

from location_clone.geo import LatLng, parse_coord

# How each speed preset is routed on Google. Bicycling is not available in
# every country, so planning falls back to walking when it returns nothing.
TRAVEL_MODES = ("walking", "bicycling", "driving")


class RouteError(ValueError):
    """A waypoint that cannot be routed; the API reports it as a 400."""


Waypoint = LatLng | str


class Router(Protocol):
    name: str

    def route(self, origin: LatLng, destination: Waypoint, travel_mode: str = "walking") -> list[LatLng]:
        ...


def normalise_waypoint(value: str | list | tuple) -> Waypoint:
    """Accept "lat,lng", [lat, lng] or a place name."""
    if isinstance(value, (list, tuple)) and len(value) == 2:
        coord = parse_coord(f"{value[0]},{value[1]}")
        if coord is None:
            raise RouteError(f"Invalid coordinate: {value!r}")
        return coord
    text = str(value or "").strip()
    if not text:
        raise RouteError("Empty waypoint")
    if len(text) > 200:
        raise RouteError("Waypoint text is too long")
    return parse_coord(text) or text


class StraightRouter:
    name = "straight"

    def route(self, origin: LatLng, destination: Waypoint, travel_mode: str = "walking") -> list[LatLng]:
        if isinstance(destination, str):
            raise RouteError(
                f"'{destination}' is a place name; set GOOGLE_MAPS_API_KEY or use a lat,lng coordinate"
            )
        return [origin, destination]


ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
ROUTES_MODES = {"walking": "WALK", "bicycling": "BICYCLE", "driving": "DRIVE"}


class GoogleRouter:
    """Street routing with the Routes API (computeRoutes).

    New Google Cloud projects can no longer enable the legacy Directions API,
    so this talks to the Routes API over plain HTTPS.
    """

    name = "google"

    def __init__(self, api_key: str, session=None, timeout: float = 15.0) -> None:
        import requests

        self._key = api_key
        self._session = session or requests.Session()
        self._timeout = timeout

    @staticmethod
    def _waypoint(value: Waypoint) -> dict:
        if isinstance(value, str):
            return {"address": value}
        return {"location": {"latLng": {"latitude": value[0], "longitude": value[1]}}}

    def _directions(self, origin: LatLng, destination: Waypoint, mode: str) -> list[LatLng]:
        body = {
            "origin": self._waypoint(origin),
            "destination": self._waypoint(destination),
            "travelMode": ROUTES_MODES[mode],
            "languageCode": "zh-TW",
            "polylineEncoding": "ENCODED_POLYLINE",
        }
        headers = {
            "X-Goog-Api-Key": self._key,
            "X-Goog-FieldMask": "routes.polyline.encodedPolyline",
        }
        response = self._session.post(ROUTES_URL, json=body, headers=headers, timeout=self._timeout)
        if response.status_code != 200:
            try:
                message = response.json().get("error", {}).get("message", "")
            except ValueError:
                message = ""
            raise RuntimeError(f"HTTP {response.status_code} {message}".strip())
        routes = response.json().get("routes") or []
        if not routes:
            return []
        encoded = routes[0].get("polyline", {}).get("encodedPolyline", "")
        points: list[LatLng] = [origin]
        points.extend((lat, lng) for lat, lng in polyline.decode(encoded))
        # Google snaps to the street; finish on the exact requested coordinate.
        if not isinstance(destination, str):
            points.append(destination)
        return points

    def route(self, origin: LatLng, destination: Waypoint, travel_mode: str = "walking") -> list[LatLng]:
        mode = travel_mode if travel_mode in TRAVEL_MODES else "walking"
        try:
            points = self._directions(origin, destination, mode)
            if not points and mode != "walking":
                points = self._directions(origin, destination, "walking")
        except Exception as exc:  # network errors, HTTP errors, bad JSON
            if isinstance(destination, str):
                raise RouteError(f"Google Routes failed: {exc}") from exc
            return [origin, destination]
        if len(points) < 2:
            if isinstance(destination, str):
                raise RouteError(f"Google found no route to '{destination}'")
            return [origin, destination]
        return points


def build_router(api_key: str) -> Router:
    if not api_key:
        return StraightRouter()
    return GoogleRouter(api_key)

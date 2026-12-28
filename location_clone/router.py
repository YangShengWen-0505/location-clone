"""Path planning for detours and rejoins.

GoogleRouter follows real streets with the Directions API. StraightRouter needs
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


class GoogleRouter:
    name = "google"

    def __init__(self, client) -> None:
        self._client = client

    def _directions(self, origin: LatLng, destination: Waypoint, mode: str) -> list[LatLng]:
        dest = destination if isinstance(destination, str) else f"{destination[0]},{destination[1]}"
        routes = self._client.directions(f"{origin[0]},{origin[1]}", dest, mode=mode, language="zh-TW")
        if not routes:
            return []
        points: list[LatLng] = [origin]
        for leg in routes[0].get("legs", []):
            for step in leg.get("steps", []):
                encoded = step.get("polyline", {}).get("points", "")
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
        except Exception as exc:  # googlemaps raises several unrelated types
            if isinstance(destination, str):
                raise RouteError(f"Google Directions failed: {exc}") from exc
            return [origin, destination]
        if len(points) < 2:
            if isinstance(destination, str):
                raise RouteError(f"Google found no route to '{destination}'")
            return [origin, destination]
        return points


def build_router(api_key: str) -> Router:
    if not api_key:
        return StraightRouter()
    try:
        import googlemaps

        client = googlemaps.Client(key=api_key, connect_timeout=5, read_timeout=15, retry_timeout=20)
    except Exception:
        return StraightRouter()
    return GoogleRouter(client)

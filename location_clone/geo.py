"""Small spherical-geometry helpers shared by the engine and the router.

Distances below a few kilometres are all this project deals with, so the
haversine formula and a local flat-earth offset are accurate enough.
"""

import math
import re
from bisect import bisect_right

EARTH_RADIUS_M = 6371000.0

_COORD_RE = re.compile(r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)\s*$")

LatLng = tuple[float, float]


def distance_m(a: LatLng, b: LatLng) -> float:
    lat1, lng1 = map(math.radians, a)
    lat2, lng2 = map(math.radians, b)
    dlat = lat2 - lat1
    dlng = lng2 - lng1
    value = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlng / 2) ** 2
    return EARTH_RADIUS_M * 2 * math.atan2(math.sqrt(value), math.sqrt(1 - value))


def interpolate(a: LatLng, b: LatLng, fraction: float) -> LatLng:
    """Linear interpolation; fine for the short segments of a walking path."""
    fraction = min(1.0, max(0.0, fraction))
    return (a[0] + (b[0] - a[0]) * fraction, a[1] + (b[1] - a[1]) * fraction)


def move_toward(current: LatLng, target: LatLng, meters: float) -> LatLng:
    total = distance_m(current, target)
    if total <= 1e-9 or meters >= total:
        return target
    return interpolate(current, target, meters / total)


def offset(point: LatLng, north_m: float, east_m: float) -> LatLng:
    if not north_m and not east_m:
        return point
    lat, lng = point
    dlat = north_m / EARTH_RADIUS_M
    dlng = east_m / (EARTH_RADIUS_M * math.cos(math.radians(lat)))
    return (lat + math.degrees(dlat), lng + math.degrees(dlng))


def valid_coord(lat: float, lng: float) -> bool:
    return (
        math.isfinite(lat) and math.isfinite(lng)
        and -90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0
        and not (lat == 0.0 and lng == 0.0)
    )


def parse_coord(text: str) -> LatLng | None:
    """Return (lat, lng) for "lat,lng" text, or None when it is not a coordinate."""
    match = _COORD_RE.match(str(text or ""))
    if not match:
        return None
    lat, lng = float(match.group(1)), float(match.group(2))
    return (lat, lng) if valid_coord(lat, lng) else None


class PathWalker:
    """Position along a polyline by travelled distance."""

    def __init__(self, points: list[LatLng]) -> None:
        cleaned: list[LatLng] = []
        for point in points:
            point = (float(point[0]), float(point[1]))
            if not cleaned or distance_m(cleaned[-1], point) > 0.01:
                cleaned.append(point)
        if not cleaned:
            raise ValueError("path needs at least one point")
        self.points = cleaned
        self.cumulative = [0.0]
        for previous, current in zip(cleaned, cleaned[1:]):
            self.cumulative.append(self.cumulative[-1] + distance_m(previous, current))

    @property
    def total(self) -> float:
        return self.cumulative[-1]

    @property
    def end(self) -> LatLng:
        return self.points[-1]

    def position_at(self, travelled: float) -> LatLng:
        if travelled <= 0 or len(self.points) == 1:
            return self.points[0]
        if travelled >= self.total:
            return self.points[-1]
        index = bisect_right(self.cumulative, travelled) - 1
        start, end = self.cumulative[index], self.cumulative[index + 1]
        span = end - start
        fraction = 0.0 if span <= 0 else (travelled - start) / span
        return interpolate(self.points[index], self.points[index + 1], fraction)

    def remaining_points(self, travelled: float) -> list[LatLng]:
        """The not-yet-walked part of the path, starting at the current position."""
        if travelled >= self.total:
            return [self.points[-1]]
        index = bisect_right(self.cumulative, travelled)
        return [self.position_at(travelled), *self.points[index:]]

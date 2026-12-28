import pytest
from conftest import ORIGIN, east

from location_clone.geo import PathWalker, distance_m, move_toward, offset, parse_coord


def test_offset_and_distance_agree():
    assert distance_m(ORIGIN, offset(ORIGIN, 100, 0)) == pytest.approx(100, abs=0.1)
    assert distance_m(ORIGIN, offset(ORIGIN, 0, -250)) == pytest.approx(250, abs=0.2)


def test_move_toward_never_overshoots():
    target = east(10)
    assert distance_m(move_toward(ORIGIN, target, 4), target) == pytest.approx(6, abs=0.05)
    assert move_toward(ORIGIN, target, 50) == target


@pytest.mark.parametrize("text,expected", [
    ("25.0478,121.517", (25.0478, 121.517)),
    (" 25.0478 , 121.517 ", (25.0478, 121.517)),
    ("台北101", None),
    ("95,121", None),
    ("0,0", None),
    ("", None),
])
def test_parse_coord(text, expected):
    assert parse_coord(text) == expected


def test_path_walker_positions():
    walker = PathWalker([ORIGIN, east(100), east(100), east(300)])
    assert walker.total == pytest.approx(300, abs=0.5)
    assert distance_m(walker.position_at(150), east(150)) < 0.5
    assert walker.position_at(-5) == ORIGIN
    assert walker.position_at(999) == walker.end
    remaining = walker.remaining_points(150)
    assert distance_m(remaining[0], east(150)) < 0.5
    assert remaining[-1] == walker.end

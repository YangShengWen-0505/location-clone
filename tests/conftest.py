import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Set before location_clone.config is imported; explicit env wins over .env.
os.environ.setdefault("API_SECRET_KEY", "test-dashboard-secret")
os.environ.setdefault("API_ACCESS_KEY", "test-api-access-secret")
os.environ.setdefault("FLASK_SESSION_SECRET", "test-session-secret")
os.environ["GOOGLE_MAPS_API_KEY"] = ""
os.environ["CLONE_PHONE_TAILSCALE_IP"] = ""

import pytest  # noqa: E402

from location_clone.engine import CloneEngine  # noqa: E402
from location_clone.geo import offset  # noqa: E402
from location_clone.router import StraightRouter  # noqa: E402

ORIGIN = (25.0478, 121.5170)


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def engine(clock) -> CloneEngine:
    return CloneEngine(StraightRouter(), clock=clock, async_planning=False)


def east(meters: float, start=ORIGIN):
    return offset(start, 0, meters)


def north(meters: float, start=ORIGIN):
    return offset(start, meters, 0)

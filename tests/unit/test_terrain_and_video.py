from datetime import UTC, datetime, timedelta

from ofn_center.terrain import DEMO_ROUTES, SyntheticTerrain, Waypoint, evaluate
from ofn_center.video import correlate


def test_synthetic_hill_and_unknown_cell():
    dem = SyntheticTerrain()
    patrol = evaluate(dem, DEMO_ROUTES["patrol"])
    assert patrol["state"] == "CONFLICT"
    assert patrol["contains_nodata"]
    assert evaluate(dem, DEMO_ROUTES["return_candidate"])["state"] == "CLEARANCE_MET"
    route = [Waypoint(x_m=x, y_m=500, altitude_m=160) for x in (700, 900)]
    assert evaluate(dem, route)["state"] == "UNKNOWN"


def test_video_clock_mismatch_and_staleness():
    now = datetime(2026, 12, 9, tzinfo=UTC)
    assert correlate(now, now - timedelta(seconds=2), now)["state"] == "MISALIGNED"
    assert correlate(now, now, now)["state"] == "ALIGNED"
    assert correlate(now - timedelta(seconds=8), now, now)["state"] == "STALE"

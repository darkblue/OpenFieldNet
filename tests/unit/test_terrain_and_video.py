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


def test_file_dem_preserves_datum_and_no_data(tmp_path):
    import json

    from ofn_center.terrain import DemFileProvider

    grid = tmp_path / "fixture-dem.json"
    grid.write_text(
        json.dumps(
            {
                "source": "experiment-grid",
                "version": "2026-12",
                "horizontal_crs": "local",
                "vertical_datum": "synthetic-local-zero",
                "resolution_m": 10,
                "elevations_m": [[42, None], [11, 13]],
            }
        )
    )
    dem = DemFileProvider(grid)
    assert dem.metadata.vertical_datum == "synthetic-local-zero"
    assert dem.elevation(0, 0) == 42
    assert dem.elevation(10, 0) is None
    assert dem.elevation(-0.1, 0) is None

"""Suite ownership at collection time, independent of the CI event."""

import pytest


def pytest_collection_modifyitems(items):
    for item in items:
        if item.path.stem.startswith("test_edge_") or item.path.stem in {
            "test_collector_contract",
            "test_sitl_stations",
            "test_station_membership",
        }:
            item.add_marker(pytest.mark.edge)

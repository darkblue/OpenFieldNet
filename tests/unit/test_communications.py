from datetime import UTC, datetime, timedelta

from ofn_center.communications import network_view


def test_live_times_are_center_observations_and_unsynced_latency_is_unknown():
    now = datetime(2026, 1, 1, tzinfo=UTC)

    class History:
        def history(self, device_id=None):
            assert device_id == "sim-01"
            return [
                {
                    "received_at": (now - timedelta(seconds=3)).isoformat(),
                    "captured_at": (now - timedelta(seconds=5)).isoformat(),
                    "clock_quality": "simulated",
                },
                {
                    "received_at": (now - timedelta(seconds=10)).isoformat(),
                    "captured_at": (now + timedelta(seconds=10)).isoformat(),
                    "clock_quality": "unknown",
                },
            ]

    view = network_view(History(), "sim-01", now)
    assert view["time_since_reception_s"] == 3
    assert view["capture_age_estimate_s"] == 5
    assert view["capture_clock_verified"] is False
    assert view["one_way_delay_ms"] is None
    assert view["rtt_ms"] is None
    assert sum(row["stored_message_rate_hz"] for row in view["windows"]) == 0.4

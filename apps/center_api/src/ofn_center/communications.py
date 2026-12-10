"""Live communication statistics with explicit measurement provenance."""

from datetime import UTC, datetime
from math import floor
from typing import Protocol


class History(Protocol):
    def history(self, device_id: str | None = None) -> list[dict]: ...


def network_view(store: History, device_id: str, now: datetime) -> dict:
    events = store.history(device_id)
    totals: dict[int, int] = {}
    latest: datetime | None = None
    first_receive = None
    newest_capture = None
    for envelope in events:
        parsed = datetime.fromisoformat(envelope["received_at"])
        received = parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        if received > now:
            continue
        window = floor(received.timestamp() / 5) * 5
        totals[window] = totals.get(window, 0) + 1
        latest = max(latest or received, received)
        first_receive = min(first_receive or received, received)
        sent = envelope.get("captured_at")
        if envelope.get("clock_quality") == "simulated" and sent:
            captured = datetime.fromisoformat(sent)
            if captured <= received:
                newest_capture = max(newest_capture or captured, captured)
    observed_age = None if latest is None else round((now - latest).total_seconds(), 3)
    bounds = {
        "first_received_at": first_receive,
        "last_received_at": latest,
        "stored_events": len(events),
    }
    # Arrival timestamps are center-local wall-clock observations. Incomplete buckets are labeled.
    windows = [
        {
            "start_at": datetime.fromtimestamp(tick, UTC),
            "stored_message_rate_hz": count / 5,
            "complete": bool(
                first_receive
                and latest
                and first_receive.timestamp() <= tick
                and latest.timestamp() >= tick + 5
            ),
        }
        for tick, count in sorted(totals.items())
    ]
    return {
        "device_id": device_id,
        "scope": "SIMULATION",
        "provenance": "center_persisted_unique_events",
        "measurement_window": bounds,
        "time_since_reception_s": observed_age,
        "capture_age_estimate_s": None
        if newest_capture is None
        else round((now - newest_capture).total_seconds(), 3),
        "capture_clock_verified": False,
        "rtt_ms": None,
        "one_way_delay_ms": None,
        "packet_loss": None,
        "windows": windows,
    }

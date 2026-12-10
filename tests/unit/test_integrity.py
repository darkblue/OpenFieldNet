from datetime import UTC, datetime, timedelta
from uuid import uuid4

from ofn_center.integrity import assess
from ofn_simulator.__main__ import sample

NOW = datetime(2026, 12, 9, tzinfo=UTC)
SESSION = uuid4()


def event(seq=2, **changes):
    instant = NOW - timedelta(seconds=2 - seq)
    return (
        sample(0, seq, 1, SESSION, instant).model_dump(mode="json")
        | {"received_at": instant.isoformat()}
        | changes
    )


def test_passive_uses_observations_and_explains_uncertainty():
    normal, previous = event(), event(1)
    assert assess(normal, previous, NOW, True)["state"] == "NORMAL"
    assert assess(normal, None, NOW, True)["state"] == "UNKNOWN"
    assert assess(normal, previous, NOW + timedelta(seconds=6), True)["state"] == "UNKNOWN"
    assert assess(normal, previous, NOW, False)["findings"][0]["category"] == "communication"
    assert assess(event(position=None), previous, NOW, True)["state"] == "UNKNOWN"
    assert assess(event(clock_quality="unknown"), previous, NOW, True)["state"] == "UNKNOWN"
    assert (
        assess(event(position=normal["position"] | {"accuracy_m": 30}), previous, NOW, True)[
            "state"
        ]
        == "DEGRADED"
    )
    jump = event(position=normal["position"] | {"longitude_deg": 0.055})
    assert assess(jump, previous, NOW, True)["state"] == "UNTRUSTED"
    assert "displacement_inconsistent" in {
        x["code"] for x in assess(jump, previous, NOW, True)["findings"]
    }

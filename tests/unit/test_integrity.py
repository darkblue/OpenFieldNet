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


def test_late_risk_evidence_cannot_rollback_persisted_risk_state(tmp_path):
    from ofn_center.risk_events import history
    from ofn_center.store import Store, metadata
    from ofn_protocol import Telemetry

    store = Store("sqlite:///" + str(tmp_path / "evidence.db"))
    metadata.create_all(store.engine)

    def save(seq, **changes):
        reading = event(seq, **changes)
        reading.pop("received_at")
        return store.save(Telemetry.model_validate(reading), NOW)

    assert save(2)
    assert save(1, position=None, position_valid=False)
    assert len(history(store, None)) == 1
    assert save(3, position=None, position_valid=False)
    assert history(store, None)[0]["assessment"]["findings"][0]["code"] == "position_missing"
    assert not save(3, position=None, position_valid=False)
    assert len(history(store, None)) == 2

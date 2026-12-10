import sqlite3
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from ofn_center.store import Store, metadata
from ofn_protocol import STATIONS, decoder
from ofn_simulator.__main__ import next_generation, sample
from ofn_simulator.station import observation, record
from ofn_transport import Frame, ReplayTransport
from pydantic import ValidationError

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def test_projection_and_restart(tmp_path):
    url = "sqlite:///" + str(tmp_path / "center.db")
    store = Store(url)
    metadata.create_all(store.engine)
    old, new = uuid4(), uuid4()
    first = sample(0, 10, 1, old, NOW)
    assert store.save(first, NOW)
    assert not store.save(first, NOW)
    assert not store.save(first.model_copy(update={"message_id": uuid4()}), NOW)
    assert store.save(sample(0, 2, 1, old, NOW + timedelta(hours=1)), NOW)
    assert store.snapshot()[0]["sequence"] == 10
    assert store.save(sample(0, 0, 2, new, NOW), NOW)
    assert store.save(sample(0, 11, 1, old, NOW), NOW)
    store.engine.dispose()
    reopened = Store(url)
    assert len(reopened.history()) == 4
    assert reopened.snapshot()[0]["session_id"] == str(new)


def test_durable_generation(tmp_path):
    assert next_generation(tmp_path) == 1
    assert next_generation(tmp_path) == 2


@pytest.mark.parametrize(
    "changes",
    [
        {"device_id": "hardware-01"},
        {"source": "flight-controller"},
        {"position_valid": True, "position": None},
        {"mode": "arm"},
        {"command": "start"},
        {"captured_at": "2026-01-01T00:00:00"},
    ],
)
def test_invalid_input(changes):
    event = sample(0, 1, 1, uuid4(), NOW).model_dump(mode="json")
    with pytest.raises(ValidationError):
        decoder.validate_python(event | changes)


def test_missing_position_preserved():
    event = sample(0, 1, 1, uuid4(), NOW).model_dump() | {
        "position_valid": False,
        "position": None,
        "clock_quality": "unknown",
    }
    assert decoder.validate_python(event).position is None


def test_station_self_observation(tmp_path):
    s = uuid4()
    for identity in STATIONS:
        a, b = (observation(identity, seq, 1, s, NOW) for seq in (0, 1))
        assert (a.position == b.position) == (a.kind == "fixed_station")
        assert a.observation_source == "synthetic_station_self"
    with sqlite3.connect(tmp_path / "station.db") as db:
        db.execute("CREATE TABLE readings(id INTEGER PRIMARY KEY,payload TEXT NOT NULL)")
        record(db, a)
    with sqlite3.connect(tmp_path / "station.db") as db:
        assert decoder.validate_json(db.execute("SELECT payload FROM readings").fetchone()[0]) == a


def test_replay_only_delivers_telemetry():
    replay = ReplayTransport()
    received = []
    replay.start([], received.append, lambda _: None)
    observation = Frame("ofn/v1/sim/sim-01/telemetry", b"{}", NOW)
    command = Frame("ofn/v1/simulation/sim-01/request", b"{}", NOW)
    assert replay.replay([observation, command]) == 1
    assert len(received) == 1 and received[0].replayed
    assert received[0].payload == observation.payload
    assert received[0].received_at == observation.received_at

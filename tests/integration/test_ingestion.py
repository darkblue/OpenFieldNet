from datetime import UTC, datetime
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from ofn_center import ingest
from ofn_center.api import create_app
from ofn_center.store import Store, metadata
from ofn_simulator.__main__ import sample
from ofn_transport import Frame, topic


@pytest.fixture
def service(tmp_path, monkeypatch):
    url = "sqlite:///" + str(tmp_path / "service.db")
    metadata.create_all(Store(url).engine)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("OFN_VIEWER_TOKEN", "synthetic-testing-fixture")
    monkeypatch.setattr(ingest, "MqttTransport", lambda _: Mock())
    return create_app()


def test_viewer_and_command_isolation(service):
    with TestClient(service) as http:
        assert http.get("/api/v1/state").status_code == 401
        assert http.get("/metrics").status_code == 401
        assert http.post("/api/v1/session", json={"token": "wrong"}).status_code == 401
        assert (
            http.post("/api/v1/session", json={"token": "synthetic-testing-fixture"}).status_code
            == 200
        )
        assert http.get("/api/v1/state").json()["devices"] == []
        assert http.post("/api/v1/devices/hardware-01/commands", json={}).status_code == 404
        with http.websocket_connect("/api/v1/live") as ws:
            assert ws.receive_json()["broker_connected"] is False


def test_topic_guard_and_bounded_queue(monkeypatch):
    monkeypatch.setattr(ingest, "MqttTransport", lambda _: Mock())
    db = Mock()
    db.save_many.side_effect = lambda frames: [True] * len(frames)
    reader = ingest.Ingest(db)
    event = sample(0, 1, 1, uuid4(), datetime.now(UTC)).model_dump_json().encode()
    msg = Frame(topic("sim-02"), event, datetime.now(UTC))
    reader.message(msg)
    reader.process_batch()
    db.save_many.assert_not_called()
    replay = Frame(topic("sim-01"), event, datetime.now(UTC), replayed=True)
    reader.message(replay)
    assert reader.queue.empty()
    msg = Frame(topic("sim-01"), event, datetime.now(UTC))
    for _ in range(ingest.TELEMETRY_CAPACITY + 12):
        reader.message(msg)
    assert reader.queue.qsize() == ingest.TELEMETRY_CAPACITY
    reader.process_batch()
    db.save_many.assert_called_once()
    assert len(db.save_many.call_args.args[0]) == ingest.TELEMETRY_BATCH_SIZE


def test_confirmation_is_handled_before_backlogged_telemetry():
    from ofn_protocol.operations import Patrol, Receipt, channel
    from ofn_transport import MockTransport

    order = []
    store = Mock()
    operations = Mock()
    store.save_many.side_effect = lambda frames: order.append("telemetry") or [True] * len(frames)
    operations.confirm.side_effect = lambda _: order.append("receipt") or True
    transport = MockTransport()
    transport.start([], lambda _: None, lambda _: None)
    reader = ingest.Ingest(store, operations, transport)
    now = datetime.now(UTC)
    raw = sample(0, 1, 1, uuid4(), now).model_dump_json().encode()
    for _ in range(ingest.TELEMETRY_CAPACITY):
        reader.message(Frame(topic("sim-01"), raw, now))
    reader.message(
        Frame(
            channel("sim-01", "receipt"),
            Receipt(
                request_id=uuid4(),
                device_id="sim-01",
                epoch=uuid4(),
                at=now,
                outcome="applied",
                reason="confirmed",
                state=Patrol(),
            )
            .model_dump_json()
            .encode(),
            now,
        )
    )
    reader.process_batch()
    assert order == ["receipt", "telemetry"]
    assert transport.sent[0].topic == channel("sim-01", "settled")
    assert reader.queue.qsize() == ingest.TELEMETRY_CAPACITY - ingest.TELEMETRY_BATCH_SIZE


def test_pressure_replaces_only_older_validated_snapshots():
    from datetime import timedelta

    from ofn_center.pending_telemetry import PendingTelemetry
    from ofn_transport import MockTransport

    store = Mock()
    store.save_many.side_effect = lambda frames: [True] * len(frames)
    reader = ingest.Ingest(store, transport=MockTransport())
    reader.queue = PendingTelemetry(3)
    now, session = datetime.now(UTC), uuid4()

    def put(device_slot, seq, *, stamp=now, identity=session, route=None):
        event = sample(device_slot, seq, 1, identity, stamp)
        reader.message(
            Frame(route or topic(event.device_id), event.model_dump_json().encode(), now)
        )

    put(0, 10)
    put(1, 20)
    put(0, 11)
    put(0, 30, route=topic("sim-02"))
    put(0, 8)
    put(0, 40, identity=uuid4())
    put(0, 50, stamp=now - timedelta(seconds=45))
    put(0, 12)
    put(2, 1)
    assert reader.queue.qsize() == 3
    assert reader.queue.counters("sim-01") == {
        "queued": 2,
        "queue_full": 2,
        "expired_snapshot": 1,
        "snapshot_replaced": 1,
    }
    assert reader.queue.counters("sim-02") == {"queued": 1}
    reader.process_batch()
    events = [(event.device_id, event.sequence) for event, _ in store.save_many.call_args.args[0]]
    assert events == [("sim-02", 20), ("sim-01", 11), ("sim-01", 12)]


def test_processing_discards_center_queue_expired_state():
    from datetime import timedelta

    from ofn_transport import MockTransport

    store = Mock()
    reader = ingest.Ingest(store, transport=MockTransport())
    previous = datetime.now(UTC) - timedelta(seconds=8)
    event = sample(0, 3, 1, uuid4(), previous)
    assert reader.queue.offer((event, previous)) == "queued"
    reader.process_batch()
    store.save_many.assert_not_called()

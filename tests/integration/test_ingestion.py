from datetime import UTC, datetime
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from ofn_center import ingest
from ofn_center.api import create_app
from ofn_center.store import Store, metadata
from ofn_simulator.__main__ import sample
from ofn_transport import topic


@pytest.fixture
def service(tmp_path, monkeypatch):
    url = "sqlite:///" + str(tmp_path / "service.db")
    metadata.create_all(Store(url).engine)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("OFN_VIEWER_TOKEN", "synthetic-testing-fixture")
    monkeypatch.setattr(ingest, "client", lambda _: Mock())
    monkeypatch.setattr(ingest, "start", lambda _: None)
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
    monkeypatch.setattr(ingest, "client", lambda _: Mock())
    db = Mock()
    reader = ingest.Ingest(db)
    event = sample(0, 1, 1, uuid4(), datetime.now(UTC)).model_dump_json().encode()
    msg = Mock(topic=topic("sim-02"), payload=event, retain=False)
    reader.message(Mock(), None, msg)
    reader.process_one()
    db.save.assert_not_called()
    msg.topic = topic("sim-01")
    for _ in range(140):
        reader.message(Mock(), None, msg)
    assert reader.queue.qsize() == 128
    reader.process_one()
    db.save.assert_called_once()

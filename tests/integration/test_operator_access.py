import json
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

from fastapi.testclient import TestClient
from ofn_center import ingest
from ofn_center.api import create_app
from ofn_center.store import Store, metadata
from ofn_protocol.operations import Status


def test_scoped_grants_viewer_downgrade_origin_and_expiry(tmp_path, monkeypatch):
    url = "sqlite:///" + str(tmp_path / "center.db")
    metadata.create_all(Store(url).engine)
    alice = "test-only-alice-credential-123456789"
    viewer = "test-only-viewer-123456789"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("OFN_VIEWER_TOKEN", viewer)
    monkeypatch.delenv("OFN_OPERATOR_TOKEN", raising=False)
    monkeypatch.setenv(
        "OFN_OPERATOR_GRANTS",
        json.dumps([{"actor": "alice", "token": alice, "devices": ["sim-01"]}]),
    )
    monkeypatch.setattr(ingest, "client", lambda _: Mock())
    monkeypatch.setattr(ingest, "start", lambda _: None)
    app = create_app()
    now = datetime.now(UTC)
    epoch = uuid4()
    body = {
        "request_id": str(uuid4()),
        "action": "pause",
        "device_id": "sim-01",
        "epoch": str(epoch),
        "expires_at": (now + timedelta(seconds=8)).isoformat(),
    }
    route = "/api/v1/simulation/requests"
    with TestClient(app) as http:
        assert http.post(route, json=body).status_code == 401
        assert http.post("/api/v1/session", json={"token": alice}).json()["role"] == "operator"
        assert http.get("/api/v1/state").json()["operator"] == {
            "actor": "alice",
            "devices": ["sim-01"],
        }
        assert http.post(route, json=body | {"device_id": "sim-02"}).status_code == 403
        assert http.post(route, json=body | {"device_id": "hardware"}).status_code == 422
        assert (
            http.post(route, json=body, headers={"Origin": "https://unrelated.invalid"}).status_code
            == 403
        )
        app.state.operations.observe(Status(device_id="sim-01", epoch=epoch, at=now))
        send = Mock(return_value=True)
        app.state.ingest.dispatcher = lambda: send
        assert http.post(route, json=body).json()["outcome"] == "pending"
        assert http.post(route, json=body | {"action": "end"}).status_code == 409
        assert (
            http.post(
                route, json=body | {"request_id": str(uuid4()), "expires_at": now.isoformat()}
            ).json()["outcome"]
            == "rejected"
        )
        assert http.post("/api/v1/session", json={"token": viewer}).json()["role"] == "viewer"
        assert http.post(route, json=body).status_code == 403
        send.assert_called_once()

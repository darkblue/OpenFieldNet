from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from ofn_center import ingest, mavlink
from ofn_center.api import create_app
from ofn_center.store import Store, metadata
from ofn_mavlink.frames import RAW_TOPIC, STATUS_TOPIC
from ofn_mavlink.link import CAPABILITIES
from ofn_transport import Frame, MockTransport
from pymavlink.dialects.v20 import common


def status(session=None):
    return (
        mavlink.LinkStatus(
            session_id=session or uuid4(),
            state="RUNNING",
            px4_version="1.16.0",
            capabilities=CAPABILITIES,
            counts={},
        )
        .model_dump_json()
        .encode()
    )


def test_capture_duplicate_order_restart_and_bounded_log(tmp_path, monkeypatch):
    url = "sqlite:///" + str(tmp_path / "sitl.db")
    store = Store(url)
    metadata.create_all(store.engine)
    monkeypatch.setattr(mavlink, "CAPACITY", 4)
    capture = mavlink.Capture(store.engine, MockTransport())
    sender = common.MAVLink(None, srcSystem=1, srcComponent=1)
    now = datetime.now(UTC)

    def frame(boot, offset=0):
        packet = sender.attitude_encode(boot, 0, 0, 0, 0, 0, 0).pack(sender)
        return Frame(RAW_TOPIC, packet, now + timedelta(milliseconds=offset))

    current = frame(500)
    capture.connected(True)
    capture.process(
        [
            (capture.connection, msg)
            for msg in [
                Frame(STATUS_TOPIC, status(), now),
                current,
                frame(500, 50),
                frame(100, 100),
                Frame(RAW_TOPIC, b"bad", now),
            ]
        ]
    )
    assert capture.summary(now)["outcomes"] == {
        "recorded": 2,
        "duplicate": 1,
        "out_of_order": 1,
        "parse_error": 1,
    }
    message = capture.summary(now)["messages"][0]
    assert message["normalized"]["boot_ms"] == 500
    assert message["count"] == 3
    rows = capture.history(3)
    assert rows[1]["duplicate"] is True
    assert rows[2]["raw_hex"] == current.payload.hex()
    assert capture.summary(now + timedelta(seconds=6))["messages"][0]["stale"]
    capture.connected(False)
    assert not capture.summary(now)["online"]
    capture.connected(True)
    capture.process([(capture.connection, frame(600, 100))])
    assert capture.summary(now)["outcomes"]["unknown_session"] == 1
    capture.process([(capture.connection, Frame(STATUS_TOPIC, status(), now))])
    for boot in (1, 2):
        capture.process([(capture.connection, frame(boot, 200 + boot))])
    assert capture.summary(now + timedelta(seconds=1))["messages"][0]["normalized"]["boot_ms"] == 2
    reopened = mavlink.Capture(Store(url).engine, None)
    assert reopened.summary(now)["messages"] == []
    log = reopened.history(4)
    assert len(log) == 4
    assert reopened.history(4, before=log[-1]["id"]) == []


def test_viewer_authorization_and_archived_data_do_not_feed_live(tmp_path, monkeypatch):
    url = "sqlite:///" + str(tmp_path / "sitl.db")
    store = Store(url)
    metadata.create_all(store.engine)
    capture = mavlink.Capture(store.engine, MockTransport())
    now = datetime.now(UTC)
    sender = common.MAVLink(None, srcSystem=1, srcComponent=1)
    raw = sender.heartbeat_encode(2, 12, 0, 0, 3).pack(sender)
    capture.connected(True)
    capture.process(
        [
            (capture.connection, Frame(STATUS_TOPIC, status(), now)),
            (capture.connection, Frame(RAW_TOPIC, raw, now)),
        ]
    )
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("OFN_VIEWER_TOKEN", "mavlink-test-viewer-only")
    monkeypatch.setattr(ingest, "MqttTransport", lambda _: MockTransport())
    with TestClient(create_app()) as client:
        assert client.get("/api/v1/mavlink/history").status_code == 401
        login = client.post("/api/v1/session", json={"token": "mavlink-test-viewer-only"})
        assert login.status_code == 200
        replay = client.get("/api/v1/mavlink/history").json()
        assert replay["mode"] == "REPLAY"
        assert replay["frames"][0]["raw_hex"] == raw.hex()
        assert client.get("/api/v1/mavlink/live").json()["messages"] == []
        assert client.get("/api/v1/state").json()["devices"] == []
        assert client.post("/api/v1/mavlink/replay", json={}).status_code == 404

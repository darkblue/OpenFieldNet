"""Software tests use fixtures or isolated Linux PTYs."""

import gzip
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from ofn_center.api import create_app
from ofn_center.edge_history import EdgeArchive
from ofn_center.store import Store, metadata
from ofn_edge import acquisition as ac
from ofn_edge.gnss_cli import export, rows
from ofn_edge.gnss_test import trial
from ofn_edge.history import topic
from ofn_mavlink.journal import Stream
from ofn_mavlink.journal_test import combined, pty_trial, sample
from ofn_transport import Frame, MockTransport


def test_mavlink_v1_v2_unknown_crc_and_source():
    fixture = sample(3)
    damaged = bytearray(fixture)
    damaged[-1] ^= 1
    unknown = bytes.fromhex("fd000000bc0a0affff000000")
    wire = bytes(damaged) + unknown + fixture
    stream = Stream()
    reads = [row for i in range(0, len(wire), 3) for row in stream.feed(wire[i : i + 3])]
    reads.extend(stream.feed(b"", final=True))
    assert any(status == "INVALID_FRAME" for _, _, _, status, _ in reads)
    assert any(status == "UNKNOWN_DIALECT" for _, _, _, status, _ in reads)
    valid = [values for _, _, _, status, values in reads if status == "OK"]
    assert [v["wire_version"] for v in valid][-2:] == [1, 2]
    assert valid[-1]["system_id"] == 11 and valid[-1]["component_id"] == 7
    assert len(stream.buf) == 0


def test_three_protocols_capture_offline_and_mavlink_crash():
    results = combined(1)
    assert all(r["result"] == "PASS" and r["byte_identical"] for r in results.values()), results
    recovered = pty_trial(1, kill=True)
    assert recovered["result"] == "PASS" and recovered["signal"] == "SIGKILL", recovered
    assert ac.load(Path("configs/edge/mavlink.toml"), "mavlink")["receiver"]["enabled"] is False


def test_compact_gnss_rebuild_and_lossless_pack(tmp_path):
    from ofn_edge.gnss_store import exclusive, recover

    root = tmp_path / "capture"
    result = trial(0.6, preserve=root, compact=True)
    assert result["result"] == "PASS", result
    folder = next((root / "sessions").iterdir())
    row = next(rows(folder, 1, 0))
    assert row["host_utc"] and row["timestamp_source"] == "LINUX_READ"
    export(folder, SimpleNamespace(output=tmp_path / "wire.gz", format="raw-gzip"))
    export(folder, SimpleNamespace(output=tmp_path / "wire.bin", format="raw"))
    assert (
        gzip.decompress((tmp_path / "wire.gz").read_bytes()) == (tmp_path / "wire.bin").read_bytes()
    )
    with exclusive(root):
        (root / "gnss.db").rename(root / "gnss.previous")
        assert recover(root, True)[folder.name] == "RECOVERED"
    assert next(rows(folder, 1, 0)) == row


def test_archive_auth_pagination_and_out_of_order_isolation(tmp_path, monkeypatch):
    url = "sqlite:///" + str(tmp_path / "protocol.db")
    token = "phase82-viewer-test-token"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("OFN_VIEWER_TOKEN", token)
    monkeypatch.setenv("OFN_EDGE_HISTORY", "1")
    monkeypatch.setattr("ofn_center.ingest.MqttTransport", lambda _: MockTransport())
    store = Store(url)
    metadata.create_all(store.engine)
    archive = EdgeArchive(store.engine, MockTransport())
    now = datetime.now(UTC)
    node = "bench-82"

    def offer(protocol, kind, seconds, values, session="session-first"):
        at = (now + timedelta(seconds=seconds)).isoformat()
        data = {
            "id": str(uuid4()),
            "node_id": node,
            "session_id": str(uuid4()),
            "source": "LINUX",
            "at": at,
            "kind": kind,
            "data": {
                "protocol": protocol,
                "schema_version": 1,
                "collector_session": session,
                "boot_id": "boot-123",
                "source_mode": "LINUX_SERIAL",
                **values,
            },
        }
        frame = Frame(topic(node, "record"), json.dumps(data).encode(), now)
        assert archive.persist(frame) == archive.persist(frame)
        return data

    latest = offer("mavlink", "protocol_summary", -1, {"state": "CONNECTED", "fresh": True})
    offer("mavlink", "protocol_summary", -120, {"state": "DISABLED", "fresh": False})
    offer("crsf", "protocol_summary", -80, {"state": "CONNECTED", "fresh": True})
    sample_data = {
        "message_type": "ATTITUDE",
        "host_utc": now.isoformat(),
        "host_monotonic_ns": "10002",
        "timestamp_source": "LINUX_READ",
        "timestamp_uncertainty": None,
        "quality": "OBSERVED",
        "raw_ref": {"segment": "segment-0000001", "offset": 0, "length": 22},
        "measurements": {"roll_deg": 12.0},
        "sequence": 4,
    }
    for sequence in range(3):
        offer("mavlink", "protocol_observation", -20, sample_data | {"sequence": sequence})
    offer("mavlink", "protocol_observation", -3, sample_data, "session-second")
    with pytest.raises(ValueError, match="non-exportable"):
        offer(
            "mavlink",
            "protocol_observation",
            -1,
            sample_data | {"measurements": {"channels_raw": 128}},
        )
    endpoint = "/api/v1/telemetry-observation/"
    with TestClient(create_app()) as client:
        query = {"node_id": node}
        assert client.get(endpoint + "live", params=query).status_code == 401
        assert client.get(endpoint + "history", params=query).status_code == 401
        assert client.post("/api/v1/session", json={"token": token}).is_success
        collectors = client.get(endpoint + "live", params=query).json()["collectors"]
        assert collectors["mavlink"]["summary"] == latest
        assert collectors["mavlink"]["mode"] == "LIVE"
        assert collectors["crsf"]["mode"] == "STALE" and collectors["gnss"]["mode"] == "UNKNOWN"
        query.update(protocol="mavlink", session="session-first", message="ATTITUDE", limit="2")
        first = client.get(endpoint + "history", params=query).json()
        last = client.get(
            endpoint + "history", params=query | {"before": first["next_before"]}
        ).json()
        assert (
            first["mode"] == "RECORDED" and len(first["records"]) == 2 and len(last["records"]) == 1
        )
        assert len({r["id"] for r in first["records"] + last["records"]}) == 3
        assert (
            client.get(endpoint + "history", params=query | {"before": str(uuid4())}).status_code
            == 400
        )
        assert all(d["device_id"] != node for d in client.get("/api/v1/state").json()["devices"])

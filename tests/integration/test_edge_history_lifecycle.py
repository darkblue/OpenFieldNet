"""End-to-end retention, upload custody, and historic-only access."""

import gzip
import json
import time
import zipfile
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from ofn_center.api import create_app
from ofn_center.edge_history import EdgeArchive
from ofn_center.store import Store, metadata
from ofn_edge import gnss_store as wire
from ofn_edge.crsf_cli import CRSF
from ofn_edge.crsf_test import sample
from ofn_edge.gnss_cli import rows
from ofn_edge.gnss_test import fixture
from ofn_edge.history import topic
from ofn_edge.history_bundle import make_bundle, verify_bundle
from ofn_edge.history_lifecycle import Retention, lease
from ofn_edge.provisioning import allocations
from ofn_mavlink.journal_test import MAVLINK
from ofn_mavlink.journal_test import sample as mavlink_sample
from ofn_transport import Frame

TYPES = ((wire.GNSS, fixture), (CRSF, sample), (MAVLINK, mavlink_sample))
OPERATOR = "history-test-token-longer-than-24"
VIEWER = "catalogue-read-fixture"
CUTOFF = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()


def sealed(path, fmt, fixture_fn, *, expired=True, count=12):
    # A one-second-old open time forces a second segment without sleeping.
    settings = {
        "min_free_mib": 1,
        "max_history_mib": 0,
        "flush_interval_ms": 50,
        "commit_interval_ms": 50,
        "segment_seconds": 1,
        "segment_max_mib": 1,
    }
    sent = []
    with wire.exclusive(path, fmt):
        writer = wire.Writer(
            path,
            {
                "node_id": "fixture-node",
                "receiver_id": "fixture-rx",
                "boot_id": "fixture-boot",
                "source": "SYNTHETIC_PTY",
                "protocol": fmt.name,
                "version": "0.8.3",
            },
            settings,
            fmt,
        )
        if expired:
            start = (datetime.now(UTC) - timedelta(days=45)).isoformat()
            writer.stats["started_at"] = start
            writer.meta["started_at"] = start
            wire.save(writer.folder / "session.json", writer.meta)
        for index in range(count):
            block = fixture_fn(index)
            sent.append(block)
            writer.append((time.time_ns(), time.monotonic_ns(), 1, block))
            if index == count // 2:
                writer.opened -= 2
        summary = writer.close()
    assert summary["state"] == "SEALED"
    if expired:
        wire.save(
            writer.folder / "summary.json",
            summary
            | {
                "ended_at": (datetime.now(UTC) - timedelta(days=40)).isoformat(),
            },
        )
    assert wire.verify(writer.folder, fmt) == 2
    return writer.folder, b"".join(sent)


@pytest.mark.parametrize(("fmt", "fixture_fn"), TYPES, ids=["gnss", "crsf", "mavlink"])
def test_archive_seal_and_lease_prevents_circular_deletion(tmp_path, fmt, fixture_fn):
    root = tmp_path / "capture"
    folder, _ = sealed(root, fmt, fixture_fn)
    bundle = tmp_path / "history.zip"
    make_bundle(folder, fmt, bundle, rows(folder, 100, 0, fmt))
    assert verify_bundle(bundle)["session"]["session_id"] == folder.name
    policy = Retention(root, fmt, {"auto_delete": True, "min_free_mib": 1})
    with lease(folder):
        assert policy.cycle()["results"][0]["result"] == "SKIPPED"
        assert folder.is_dir()
    wire.save(folder / "protection.json", {"protected": True, "tags": []})
    assert policy.cycle()["results"] == []
    wire.save(folder / "protection.json", {"protected": False, "tags": []})
    assert policy.cycle()["results"][0]["result"] == "EXPIRED"
    assert not folder.exists() and bundle.is_file()
    with closing(wire.connect(root, fmt)) as db:
        assert db.execute("SELECT count(*) FROM frames").fetchone() == (0,)
    assert wire.read(root / "retention" / (folder.name + ".json"))["reason"] == "AGE"


def test_pressure_requires_separate_approval_and_never_deletes_active(tmp_path):
    root = tmp_path / "capture"
    folder, _ = sealed(root, CRSF, sample, expired=False)
    running = root / "sessions" / ("session-" + uuid4().hex)
    running.mkdir(mode=0o700)
    wire.save(running / "session.json", wire.read(folder / "session.json"))
    policy = Retention(
        root, CRSF, {"auto_delete": True, "min_free_mib": 128, "reclaim_target_mib": 256}
    )
    assert policy.plan(datetime.now(UTC), 1)["candidates"] == []
    policy.config["allow_early_eviction"] = True
    candidates = policy.plan(datetime.now(UTC), 1)["candidates"]
    assert [(row["session_id"], row["reason"]) for row in candidates] == [(folder.name, "PRESSURE")]
    note = policy.retire(candidates[0])
    assert note["result"] == "EXPIRED" and running.exists()


def test_center_import_export_auth_and_no_edge_cleanup(tmp_path, monkeypatch):
    edge, expected = sealed(tmp_path / "edge", CRSF, sample, count=263)
    original = tmp_path / "bundle.zip"
    result = make_bundle(edge, CRSF, original, rows(edge, 1000, 0, CRSF))
    url = f"sqlite:///{tmp_path / 'center.db'}"
    db = Store(url)
    metadata.create_all(db.engine)
    from ofn_transport import MockTransport

    monkeypatch.setattr("ofn_center.ingest.MqttTransport", lambda *_args, **_kw: MockTransport())
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("OFN_VIEWER_TOKEN", VIEWER)
    monkeypatch.setenv("OFN_HISTORY_ADMIN_TOKEN", OPERATOR)
    monkeypatch.setenv("OFN_HISTORY_DIR", str(tmp_path / "archives"))
    digest = result["sha256"]
    auth = {"Authorization": f"Bearer {OPERATOR}", "X-Content-SHA256": digest}
    prefix = "/api/v1/data-center"
    with TestClient(create_app()) as client:
        assert client.get(prefix + "/catalogue").status_code == 401
        assert client.post("/api/v1/session", json={"token": VIEWER}).is_success
        assert client.post(prefix + "/import", content=original.read_bytes()).status_code == 403
        imported = client.post(
            prefix + "/import?experiment=bench-83", headers=auth, content=original.read_bytes()
        )
        assert imported.status_code == 200, imported.text
        assert imported.json()["state"] == "ARCHIVED_VERIFIED"
        assert client.post(prefix + "/import", headers=auth, content=original.read_bytes()).json()[
            "duplicate"
        ]
        assert client.post(prefix + "/import", headers=auth, content=b"changed").status_code == 422
        listing = client.get(prefix + "/catalogue?protocol=crsf&experiment=bench-83")
        assert listing.json()["count"] == 1
        archive = prefix + "/archives/" + digest
        initial = client.get(archive + "/rows?limit=2").json()
        assert len(initial["rows"]) == 2 and initial["next_after"] is not None
        frame = initial["rows"][0]
        byte_probe = client.get(
            archive + "/raw",
            params={
                "segment": frame["raw_segment_id"],
                "offset": frame["raw_offset"],
                "length": frame["raw_length"],
            },
        )
        assert byte_probe.status_code == 200, byte_probe.text
        assert expected.startswith(bytes.fromhex(byte_probe.json()["hex"]))
        stats = client.get(
            archive + "/statistics",
            params={"topic": "LINK_STATISTICS", "field": "uplink_lq_percent"},
        )
        assert stats.is_success, stats.text
        assert stats.json()["records"] == stats.json()["valid"] == 263
        assert stats.json()["min"] <= stats.json()["mean"] <= stats.json()["max"]
        history = client.get(archive + "/export?format=json&fields=topic,host_utc").json()
        assert len(history["observations"]) == 526
        assert gzip.decompress(client.get(archive + "/export?format=raw-gzip").content) == expected
        assert client.get(archive + "/export?format=zip").content == original.read_bytes()
        cutoff = {"kind": "archives", "before": CUTOFF}
        assert client.post(prefix + "/cleanup", json=cutoff).status_code == 403
        assert client.post(prefix + "/cleanup", headers=auth, json=cutoff).json()["candidates"] == 1
        managed = tmp_path / "archives" / digest
        with lease(managed):
            assert (
                client.post(
                    prefix + "/cleanup", headers=auth, json=cutoff | {"approve": True}
                ).json()["removed"]
                == 0
            )
        assert (
            client.post(prefix + "/cleanup", headers=auth, json=cutoff | {"approve": True}).json()[
                "removed"
            ]
            == 1
        )
        assert client.get(archive + "/rows").status_code == 404
        assert client.get(prefix + "/catalogue?state=EXPIRED").json()["count"] == 1
        assert (
            client.post(prefix + "/import", headers=auth, content=original.read_bytes()).status_code
            == 422
        )
        assert edge.exists() and wire.verify(edge, CRSF) == 2


def test_arbitrary_archive_paths_rejected(tmp_path):
    invalid = tmp_path / "invalid.zip"
    with zipfile.ZipFile(invalid, "w") as archive:
        archive.writestr("../unexpected", "should never be extracted")
        archive.writestr("manifest.json", "{}")
        archive.writestr("observations.jsonl", "")
    with pytest.raises(ValueError, match="layout"):
        verify_bundle(invalid)
    assert not (tmp_path.parent / "unexpected").exists()


def test_provisioning_rejects_same_tty_and_default_node(tmp_path, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    base = {"serial": None, "state": Path(tmp_path) / "edge"}
    with pytest.raises(ValueError, match="unique"):
        allocations(SimpleNamespace(node_id="pi4-fixed", **base), ["gnss=/dev/ttyUSB0"])
    with pytest.raises(ValueError, match="independent"):
        allocations(
            SimpleNamespace(node_id="bench-pi3", **base), ["gnss=/dev/ttyUSB0", "crsf=/dev/ttyUSB0"]
        )


def test_expired_center_sample_retry_does_not_restore_history(tmp_path):
    from ofn_center.edge_history import records
    from ofn_center.history_catalogue import HistoryStore
    from ofn_center.telemetry_observation import query_history

    db = Store(f"sqlite:///{tmp_path / 'center.db'}")
    metadata.create_all(db.engine)
    centre = HistoryStore(db.engine, None, {})
    edge = EdgeArchive(db.engine, None)
    when = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    data = {
        "schema_version": 1,
        "protocol": "gnss",
        "collector_session": "session-test",
        "boot_id": "boot-test",
        "source_mode": "SYNTHETIC",
        "message_type": "GGA",
        "sequence": 0,
        "host_utc": when,
        "host_monotonic_ns": "100",
        "timestamp_source": "LINUX_READ",
        "timestamp_uncertainty": None,
        "raw_ref": {"segment": "segment-0000001", "offset": 0, "length": 3},
        "quality": "OBSERVED",
        "measurements": {"lat": 0.1},
    }
    event = {
        "id": str(uuid4()),
        "node_id": "fixture-node",
        "session_id": str(uuid4()),
        "at": when,
        "source": "MOCK",
        "kind": "protocol_observation",
        "data": data,
    }
    frame = Frame(topic("fixture-node", "record"), json.dumps(event).encode(), datetime.now(UTC))
    edge.persist(frame)
    centre.retire("protocol_observation", CUTOFF)
    edge.persist(frame)
    assert (
        query_history(db.engine, records, "fixture-node", "gnss", None, None, None, None, None, 10)[
            "records"
        ]
        == []
    )


def test_circular_retirement_reuses_index_pages_and_keeps_new_writer(tmp_path):
    root = tmp_path / "capture"
    old, _ = sealed(root, CRSF, sample, count=510)
    policy = Retention(root, CRSF, {"auto_delete": True, "min_free_mib": 1})
    old_db = root / "crsf.db"
    old_size = old_db.stat().st_size
    with wire.exclusive(root, CRSF):
        writer = wire.Writer(
            root,
            wire.read(old / "session.json"),
            {
                "min_free_mib": 1,
                "max_history_mib": 1,
                "flush_interval_ms": 50,
                "commit_interval_ms": 50,
                "segment_seconds": 60,
                "segment_max_mib": 1,
            },
            CRSF,
        )
        writer.apply_quota_snapshot(wire.MIB, writer.total)
        assert not writer.space()
        assert policy.cycle()["results"][0]["result"] == "EXPIRED"
        assert old_size <= old_db.stat().st_size
        writer.apply_quota_snapshot(policy.footprint(), writer.total)
        assert writer.space()
        frame = sample(1)
        writer.append((time.time_ns(), time.monotonic_ns(), 1, frame))
        closed = writer.close()
        assert closed["state"] == "SEALED" and closed["bytes_durable"] == len(frame)
    assert not old.exists() and wire.verify(writer.folder, CRSF) == 1


def test_retirement_resumes_after_files_removed_before_receipt(tmp_path, monkeypatch):
    root = tmp_path / "capture"
    folder, _ = sealed(root, CRSF, sample)
    policy = Retention(root, CRSF, {"auto_delete": True, "min_free_mib": 1})
    save = wire.save

    def interrupt(path, value):
        if path.parent == policy.audit and value.get("result") == "EXPIRED":
            raise OSError("simulated abrupt termination after files unlinked")
        return save(path, value)

    with monkeypatch.context() as patch:
        patch.setattr(wire, "save", interrupt)
        assert policy.cycle()["results"][0]["result"] == "RETRY_REQUIRED"
    receipt = policy.audit / (folder.name + ".json")
    assert not folder.exists() and wire.read(receipt)["result"] == "PENDING"
    policy.config["auto_delete"] = False
    assert policy.cycle()["results"][0]["result"] == "EXPIRED"
    assert wire.read(receipt)["result"] == "EXPIRED"


def test_raw_reference_crosses_only_contiguous_sealed_segments(tmp_path):
    from fastapi import HTTPException
    from ofn_center.history_routes import read_original

    archive_path = tmp_path / "fixture.zip"
    values = {"session/segment-0000001.crsf": b"ABCDE", "session/segment-0000002.crsf": b"FGH"}
    with zipfile.ZipFile(archive_path, "w") as archive:
        for name, raw in values.items():
            archive.writestr(name, raw)
    with zipfile.ZipFile(archive_path) as archive:
        members = {name: {"bytes": len(raw)} for name, raw in values.items()}
        assert read_original(archive, members, "segment-0000001", 3, 4) == b"DEFG"
        with pytest.raises(HTTPException) as exc:
            read_original(
                archive, {"session/segment-0000001.crsf": {"bytes": 5}}, "segment-0000001", 3, 4
            )
        assert exc.value.status_code == 416


def test_verification_rejects_unsealed_member_even_with_matching_digest(tmp_path):
    import hashlib

    folder, _ = sealed(tmp_path / "capture", CRSF, sample)
    good = tmp_path / "sealed.zip"
    make_bundle(folder, CRSF, good, rows(folder, 100, 0, CRSF))
    with zipfile.ZipFile(good) as archive:
        data = {name: archive.read(name) for name in archive.namelist()}
    forged = tmp_path / "unsealed.zip"
    manifest = json.loads(data["manifest.json"])
    extra = "session/segment-0000003.crsf"
    data[extra] = b"unsealed"
    manifest["members"][extra] = {
        "bytes": len(data[extra]),
        "sha256": hashlib.sha256(data[extra]).hexdigest(),
    }
    data["manifest.json"] = json.dumps(manifest).encode()
    with zipfile.ZipFile(forged, "w") as archive:
        for name, value in data.items():
            archive.writestr(name, value)
    with pytest.raises(ValueError, match="unsealed"):
        verify_bundle(forged)


def test_expiry_preserves_unconfirmed_edge_events(tmp_path):
    from ofn_edge.journal import RuntimeJournal

    journal = RuntimeJournal(tmp_path / "edge.db", 50, 0)
    now = datetime.now(UTC)
    at = (now - timedelta(days=31)).isoformat()
    try:
        assert journal.write("waiting", "{}", "mqtt", at)
        assert journal.write("confirmed", "{}", "local", at)
        assert journal.expire_confirmed(30, now) == 1
        assert journal.records("events", 5) == [("waiting", "{}")]
    finally:
        journal.close()


def test_boot_evidence_reads_first_trusted_logind_session_by_username(monkeypatch):
    import os
    import pwd

    from ofn_edge import provisioning

    expected_user = pwd.getpwuid(os.getuid()).pw_name

    def journal(*args):
        assert f"USER_ID={expected_user}" in args
        assert "_UID=0" in args and "_SYSTEMD_UNIT=systemd-logind.service" in args
        assert "--boot" in args
        return "\n".join(json.dumps({"__MONOTONIC_TIMESTAMP": stamp}) for stamp in ("900", "100"))

    monkeypatch.setattr(provisioning, "command", journal)
    assert provisioning.first_login_ns() == 100_000

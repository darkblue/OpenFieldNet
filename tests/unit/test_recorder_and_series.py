"""Integrated cloud software checks. No hardware acceptance by inference."""

import json
import sqlite3
import time
from hashlib import sha256
from types import SimpleNamespace
from uuid import uuid4

import pytest
from ofn_edge import capture, recorder


@pytest.mark.paced
def test_blocked_clock_rotates_without_blocking(monkeypatch, tmp_path):
    root = tmp_path / "session"
    recorder.create(root, uuid4(), "fixture")

    def slow(*args):
        time.sleep(3)
        raise OSError()

    monkeypatch.setattr(capture, "observe", slow)
    started = time.monotonic()
    recorder.record(root, 1, 0.2, "system", segment_samples=2)
    assert time.monotonic() - started < 2.5
    data = json.loads((root / "segments.json").read_bytes())
    assert data["complete"] and data["planned"] == data["actual"] == 5
    assert [p["actual"] for p in data["segments"]] == [2, 2, 1]
    assert len({p["segment_id"] for p in data["segments"]}) == 3
    assert all(
        p["sha256"] == sha256((root / p["file"]).read_bytes()).hexdigest() for p in data["segments"]
    )
    recorder.seal(root)
    assert "segments.json" in recorder.verify(root)
    assert recorder.inspect(root)["status"] == "PASS"
    assert json.loads((root / "status.json").read_bytes())["clock"] is None


@pytest.mark.paced
def test_recorder_overruns_and_read_errors(monkeypatch, tmp_path):
    root = tmp_path / "session"
    recorder.create(root, uuid4(), "fixture")

    def delayed(self):
        time.sleep(0.26)
        raise OSError()

    monkeypatch.setattr(capture.LinuxProvider, "sample", delayed)
    recorder.record(root, 1, 0.1, "local", segment_samples=2)
    data = json.loads((root / "segments.json").read_bytes())
    assert data["missed"] > 0 and not data["complete"]
    assert data["actual"] == data["errors"] == 10 - data["missed"]
    (root / "samples-0000.jsonl").write_bytes(b"changed")
    with pytest.raises(ValueError, match="segment digest"):
        recorder.seal(root)


def test_recorder_sqlite_failure_and_low_disk(tmp_path, monkeypatch):
    root = tmp_path / "failed"
    recorder.create(root, uuid4(), "fixture")
    add = recorder.add

    def fail(store, kind, **kw):
        if kind == "sample":
            raise sqlite3.OperationalError("disk")
        return add(store, kind, **kw)

    monkeypatch.setattr(recorder, "add", fail)
    with pytest.raises(sqlite3.OperationalError):
        recorder.record(root, 1, 1, "local")
    assert (root / "recording").exists()
    assert json.loads((root / "status.json").read_bytes())["state"] == "FAILED"
    monkeypatch.setattr(recorder, "add", add)
    recorder.seal(root)
    assert "unclean_exit" in (root / "events.jsonl").read_text()
    assert recorder.inspect(root)["status"] == "FAIL"
    low = tmp_path / "low"
    recorder.create(low, uuid4(), "fixture")
    monkeypatch.setattr(capture, "resources", lambda _: {"disk_free_bytes": 1})
    recorder.record(low, 1, 1, "local")
    item = json.loads((low / "segments.json").read_bytes())
    assert item["reason"] == "LOW_DISK" and item["missed"] == 1 and not item["complete"]


def test_series_gap_counts_range_zip_and_replay(tmp_path):
    import io
    import runpy
    import zipfile
    from pathlib import Path
    from uuid import UUID

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from ofn_center import ground, series
    from ofn_center.flight_replay import build

    setup = json.loads(Path("fixtures/flight-review/ground-a.json").read_bytes())
    del setup["session"], setup["observations"]
    source = tmp_path / "source"
    source.write_text(
        "".join(
            json.dumps({"t": i, "temperature_c": v}) + "\n"
            for i, v in enumerate([0, None, 2, 4, 10])
        )
    )
    parts = runpy.run_path("scripts/ground_import.py")["segments"](
        source, setup, "jsonl", tmp_path / "parts", 2
    )
    docs = [(tmp_path / "parts" / p["file"]).read_bytes() for p in parts]
    key = json.loads(docs[0])["series_id"]
    url = "/ground/series/" + key
    app = FastAPI()
    app.include_router(ground.routes(lambda _: None, lambda _: None, lambda: tmp_path, None))
    with TestClient(app) as client:
        for i in [2, 0]:
            client.post("/ground", content=docs[i]).raise_for_status()
        assert client.get(url + "/samples").json()["missing"] == [1]
        assert client.get(url + "/samples").json()["gaps"] == [[1, 4]]
        client.post("/ground", content=docs[1]).raise_for_status()
        assert client.post("/ground", content=docs[1]).json()["duplicate"]
        page = client.get(url + "/samples?offset=1&limit=2").json()
        assert page["count"] == 5 and page["mean"] == 4 and page["valid_ratio"] == 0.8
        assert [r["part"] for r in page["rows"]] == [0, 1]
        assert client.get(url + "/samples?metric=oops").status_code == 422
        with zipfile.ZipFile(io.BytesIO(client.get(url + "/archive?start=2&end=4").content)) as z:
            for line in z.read("SHA256SUMS").decode().splitlines():
                digest, path = line.split("  ")
                assert sha256(z.read(path)).hexdigest() == digest
            assert len(json.loads(z.read("series.json"))["exported"]) == 2
        result = build({"log_id": "series:" + key}, [series.timeline(tmp_path, UUID(key))], [])
        assert result["start_s"] == 0 and result["end_s"] == 4
        assert result["tracks"][0]["series"]["missing"] == []


def test_evidence_classification_and_immutability(tmp_path):
    from fastapi import HTTPException
    from ofn_center import acceptance

    exp = uuid4()
    assert acceptance.manifest(tmp_path, exp)["status"] == "NOT_RUN"
    item = {
        "experiment": str(exp),
        "device": "pi4-mobile",
        "method": "review",
        "kind": "clock",
        "status": "PASS",
        "source_sha256": "a" * 64,
        "scope": "PHYSICAL_MANUAL",
    }
    raw = json.dumps(item).encode()
    result = acceptance.store(tmp_path, exp, "pi4-mobile", raw)
    assert result["item"]["status"] == "BLOCKED"
    assert acceptance.store(tmp_path, exp, "pi4-mobile", raw)["duplicate"]
    with pytest.raises(HTTPException, match="immutable"):
        acceptance.store(tmp_path, exp, "pi4-mobile", raw + b" ")
    with pytest.raises(HTTPException, match="invalid"):
        acceptance.store(tmp_path, exp, "pi4-fixed", raw)
    item.update(kind="camera", scope="CLOUD_SMOKE", source_sha256="b" * 64)
    assert (
        acceptance.store(tmp_path, exp, "pi4-mobile", json.dumps(item).encode())["item"]["status"]
        == "NOT_RUN"
    )
    assert acceptance.manifest(tmp_path, exp)["status"] == "BLOCKED"


def test_segmented_recordings_and_desktop_identity(tmp_path, monkeypatch):
    from pathlib import Path

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from ofn_center import media, recorded_media

    app = FastAPI()
    app.include_router(recorded_media.routes(lambda _: None, lambda _: None, lambda: tmp_path))
    clip = Path("fixtures/flight-review/clock.webm").read_bytes()
    params = {
        "series": str(uuid4()),
        "experiment": str(uuid4()),
        "source": "synthetic",
        "device": "unit",
        "segment": 1,
        "width": 320,
        "height": 240,
        "duration_s": 8,
        "frame_rate": 5,
    }
    available = 0
    monkeypatch.setattr(
        recorded_media.shutil, "disk_usage", lambda _: SimpleNamespace(free=available)
    )
    with TestClient(app) as client:
        rejected = client.post("/recordings/webm", params=params, content=clip)
        assert rejected.status_code == 507 and rejected.json()["detail"] == "media_capacity"
        available = 2 * recorded_media.MAX_MEDIA_BYTES
        uploaded = client.post("/recordings/webm", params=params, content=clip)
        assert uploaded.status_code == 201, uploaded.text
        item = uploaded.json()
        assert item["bytes"] == len(clip)
        assert item["sha256"] == sha256(clip).hexdigest()
        assert client.post("/recordings/webm", params=params, content=clip).status_code == 409
        listed = client.get("/recordings").json()["recordings"]
        assert listed[-1]["missing_before"] == 1
        response = client.get(
            "/recordings/" + item["id"] + "/content", headers={"Range": "bytes=4-20"}
        )
        assert response.status_code == 206 and response.content == clip[4:21]
    assert media.MediaMTX("localhost", "", True).metadata().source_type == "desktop_uvc"
    assert media.MediaMTX("localhost", "").metadata().stream_id == "synthetic"


@pytest.mark.paced
def test_capture_receipt_and_clock_lineage(tmp_path, monkeypatch):
    import runpy

    from ofn_center import acceptance, ground

    exp = uuid4()
    pkg = {
        "manifest_sha256": "a" * 64,
        "architecture": "aarch64",
        "version": "0.1.0",
        "git_commit": "b" * 40,
        "build_id": "test",
        "stage": "7.7",
    }
    monkeypatch.setattr(capture, "build_info", lambda: pkg)
    raw = tmp_path / "raw"
    role = "pi4-mobile"
    recorder.create(raw, exp, role)
    recorder.record(raw, 1, 0.25, "local", segment_samples=2)
    recorder.seal(raw)
    record = recorder.inspect(raw)
    acceptance.store(
        tmp_path, exp, role, json.dumps({"command": "inspect", "result": record}).encode()
    )
    acceptance.store(
        tmp_path,
        exp,
        role,
        json.dumps({"package": pkg, "installed": {"ofn-edge": "0.1.0"}}).encode(),
    )
    output = tmp_path / "volumes"
    config = {
        "schema_version": 1,
        "experiment": str(exp),
        "kind": "STATIC_BENCH",
        "hardware": "Fixture",
        "environment": "Software test",
        "mounting": "fixture",
        "observation_height_m": 1,
        "git_commit": pkg["git_commit"],
        "build_id": "test",
        "started_at": "2026-01-01T00:00:00Z",
        "ended_at": "2026-01-01T00:00:01Z",
        "evidence_scope": "PHYSICAL_SENSOR_OBSERVATION",
        "gap_s": 2,
    }
    parts = runpy.run_path("scripts/ground_import.py")["segments"](
        raw, config, "recorder", output, 2
    )
    for part in parts:
        ground.save(tmp_path / "ground", (output / part["file"]).read_bytes())
    result = acceptance.manifest(tmp_path, exp)
    assert result["checks"][role + "/archive"] == "PASS"
    assert result["status"] == "PARTIAL"
    assert result["reports"][0]["clock"]["uncertainty_s"] is None
    assert result["checks"][role + "/clock"] == "NOT_RUN"

"""Integrated cloud software checks. No hardware acceptance by inference."""

import json
import sqlite3
import time
from hashlib import sha256
from uuid import uuid4

import pytest
from ofn_edge import capture, recorder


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

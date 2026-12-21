"""Lifecycle contract exercised against the three passive protocol adapters."""

import json
import time
from collections.abc import Callable
from contextlib import closing, contextmanager
from dataclasses import dataclass
from queue import Queue
from threading import Event

import pytest
from ofn_edge import acquisition
from ofn_edge import gnss_store as store
from ofn_edge.crsf_cli import CRSF
from ofn_edge.crsf_test import sample as crsf_sample
from ofn_edge.gnss_test import fixture, next_test_write, replayed_frames, trial, write_pty_input
from ofn_mavlink.journal import MAVLINK
from ofn_mavlink.journal_test import sample as mavlink_sample


@dataclass(frozen=True)
class Collector:
    format: store.JournalFormat
    frame: Callable[[int], bytes]
    baud: int


COLLECTORS = (
    Collector(store.GNSS, fixture, 115200),
    Collector(CRSF, crsf_sample, 420000),
    Collector(MAVLINK, mavlink_sample, 115200),
)


@pytest.fixture(params=COLLECTORS, ids=lambda collector: collector.format.name)
def collector(request):
    return request.param


@pytest.fixture
def settings():
    cfg = {key: bounds[0] for key, bounds in acquisition.LIMITS.items()}
    return cfg | {"min_free_mib": 1}


def test_pty_source_keeps_full_writes_and_bounds_scheduler_catchup(monkeypatch):
    from ofn_edge import gnss_test

    writes = []

    def partial_write(fd, chunk):
        assert fd == 7
        accepted = min(len(chunk), 2)
        writes.append(bytes(chunk[:accepted]))
        return accepted

    monkeypatch.setattr(gnss_test.os, "write", partial_write)
    write_pty_input(7, b"abcdefg")
    assert b"".join(writes) == b"abcdefg"
    assert next_test_write(1.0, 1.0001, 0.001) == pytest.approx(1.001)
    assert next_test_write(1.0, 1.150, 0.001) == pytest.approx(1.149)


def test_advisory_tty_readiness_preserves_capture_generation(tmp_path, monkeypatch):
    stop = Event()
    opened_fds = []
    chunks = Queue()

    @contextmanager
    def opened(*args):
        opened_fds.append(7)
        yield 7, dict.fromkeys(("vid", "pid", "driver", "serial", "port"))

    attempts = iter([BlockingIOError(), b"synthetic frame"])

    def read(fd, size):
        assert (fd, size) == (7, 16384)
        result = next(attempts)
        if isinstance(result, BlockingIOError):
            raise result
        stop.set()
        return result

    monkeypatch.setattr(acquisition, "opened", opened)
    monkeypatch.setattr(acquisition.select, "select", lambda *_: ([7], [], []))
    monkeypatch.setattr(acquisition.os, "read", read)
    stats = {"bytes_received": 0}
    acquisition.capture(
        {"baudrate": 115200},
        chunks,
        stats,
        stop,
        tmp_path / "identity.json",
        True,
    )
    assert opened_fds == [7]
    assert chunks.get_nowait()[2:] == (1, b"synthetic frame")
    assert stats["connection"] == "CONNECTED"


@pytest.mark.paced
@pytest.mark.parametrize("kill", [False, True], ids=["seal", "sigkill"])
def test_crsf_offline_pty_contract(kill):
    # GNSS and MAVLink already have timed PTY and SIGKILL scenarios in their
    # protocol suites. Keep the stricter CRSF deadline and byte checks here.
    result = trial(1.5, kill, 420000, fmt=CRSF, sample=crsf_sample)
    assert result["result"] == "PASS", result
    if kill:
        assert result["signal"] == "SIGKILL"
        assert result["missing_bytes"] <= 42000 * 5
    else:
        assert result["deadline_1s"] == result["deadline_5s_raw"] == "PASS"
        assert result["byte_identical"] and result["dropped"] == 0


def test_raw_survives_sqlite_contention_and_rebuild(tmp_path, collector, settings):
    fmt = collector.format
    # An interrupted raw write may have a valid prefix and an unstamped tail.
    # The tail remains available but cannot extend a prior connection generation.
    wire = collector.frame(7)
    interrupted = tmp_path / "interrupted.raw"
    interrupted.write_bytes(wire)
    interrupted.with_suffix(".idx").write_bytes(store.STAMP.pack(0, 1, 1, 5, 1))
    assert replayed_frames([interrupted], fmt) == sum(
        len(list(fmt.decoder().feed(fragment, 0, True))) for fragment in (wire[:5], wire[5:])
    )
    root = tmp_path / "recorder"
    identity = {
        "node_id": "lab",
        "receiver_id": "test",
        "boot_id": acquisition.BOOT,
        "protocol": fmt.name,
    }
    with store.exclusive(root, fmt), closing(store.connect(root, fmt)) as db:
        db.execute("BEGIN IMMEDIATE")
        writer = store.Writer(root, identity, settings, fmt)
        raw = collector.frame(7) + collector.frame(8)[:5]
        writer.append((time.time_ns(), time.monotonic_ns(), 1, raw))
        result = writer.close()
        db.rollback()
        assert result["sqlite"] == "DEGRADED"
        assert store.parts(writer.folder, fmt)[0].read_bytes() == raw
        assert store.verify(writer.folder, fmt) == 1
        assert replayed_frames(store.parts(writer.folder, fmt), fmt) == len(
            list(fmt.decoder().feed(raw, 0, True))
        )
        expected = len(list(fmt.decoder().feed(raw, 0, True)))
        for _ in range(2):
            assert store.recover(root, True, fmt)[writer.folder.name] == "RECOVERED"
            assert db.execute("select count(*) from frames").fetchone()[0] == expected


def test_capacity_preserves_existing_wire_files(tmp_path, monkeypatch, collector, settings):
    fmt = collector.format
    root = tmp_path / "recorder"
    with store.exclusive(root, fmt):
        writer = store.Writer(root, {"protocol": fmt.name}, settings, fmt)
        usage = store.shutil.disk_usage(root)
        monkeypatch.setattr(store.shutil, "disk_usage", lambda _: usage._replace(free=0))
        writer.append((time.time_ns(), time.monotonic_ns(), 1, collector.frame(1)))
        assert writer.stats["state"] == "STORAGE_BLOCKED"
        assert writer.close()["dropped_bytes"] == len(collector.frame(1))
        assert usage.total > 0 and not store.parts(writer.folder, fmt)


def test_raw_watermark_advances_after_batch_sync(tmp_path, collector, settings):
    fmt = collector.format
    root = tmp_path / "recorder"
    with store.exclusive(root, fmt):
        writer = store.Writer(root, {"protocol": fmt.name}, settings, fmt)
        raw = [collector.frame(i) for i in range(3)]
        for frame in raw:
            writer.append((time.time_ns(), time.monotonic_ns(), 1, frame))
        assert writer.stats["bytes_durable"] == 0
        assert writer.pending_size == sum(map(len, raw))
        writer.sync()
        stats = writer.close()
        assert stats["bytes_durable"] == len(b"".join(raw))
        assert stats["write_batches"] == 1 and stats["sync_calls"] == 2
        assert stats["durability_over_5000_ms"] == 0
        assert store.parts(writer.folder, fmt)[0].read_bytes() == b"".join(raw)


@pytest.mark.paced
def test_parallel_sigkill_software_loss_target(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    monkeypatch.setenv("OFN_BENCH_BATCHED", "1")
    with ThreadPoolExecutor(max_workers=len(COLLECTORS)) as workers:
        jobs = {
            entry.format.name: (
                entry,
                workers.submit(trial, 6.5, True, entry.baud, fmt=entry.format, sample=entry.frame),
            )
            for entry in COLLECTORS
        }
        for entry, handle in jobs.values():
            result = handle.result()
            bytes_per_second = entry.baud // 10
            evidence = {
                key: result[key]
                for key in (
                    "sent",
                    "stored",
                    "raw_prefix",
                    "first_raw_mismatch_offset",
                    "frames",
                    "expected_frames",
                    "sqlite_integrity",
                    "recovery_state",
                    "dropped",
                    "missing_bytes",
                )
            }
            assert result["sent"] > 5 * bytes_per_second and result["stored"] > 0, json.dumps(
                evidence
            )
            assert result["missing_bytes"] <= 5 * bytes_per_second, json.dumps(evidence)
            assert result["result"] == "PASS" and result["signal"] == "SIGKILL", json.dumps(
                evidence
            )

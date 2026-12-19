"""Lifecycle contract exercised against the three passive protocol adapters."""

import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass

import pytest
from ofn_edge import acquisition
from ofn_edge import gnss_store as store
from ofn_edge.crsf_cli import CRSF
from ofn_edge.crsf_test import sample as crsf_sample
from ofn_edge.gnss_test import fixture, replayed_frames, trial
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
                    "frames",
                    "expected_frames",
                    "sqlite_integrity",
                    "recovery_state",
                    "dropped",
                    "missing_bytes",
                )
            }
            assert result["sent"] > 5 * bytes_per_second and result["stored"] > 0, evidence
            assert result["missing_bytes"] <= 5 * bytes_per_second, evidence
            assert result["result"] == "PASS" and result["signal"] == "SIGKILL", evidence

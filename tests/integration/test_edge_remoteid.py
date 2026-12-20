"""Authorized synthetic Remote ID observations. No host radio access."""

import inspect
import json
import sqlite3
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from ofn_center.telemetry_observation import observation_columns
from ofn_edge import acquisition, gnss_store, remoteid_radio
from ofn_edge.crsf_test import pty_trial as crsf_trial
from ofn_edge.gnss_cli import rows
from ofn_edge.gnss_test import trial as gnss_trial
from ofn_edge.history_bundle import make_bundle, verify_bundle
from ofn_edge.remoteid import HEADER, REMOTEID, Stream, decode, messages
from ofn_edge.remoteid_cli import file_records, record_history, sample_location
from ofn_edge.traffic_risk import REFERENCE, SCENARIOS, evaluate
from ofn_mavlink.journal_test import pty_trial as mavlink_trial


def configuration(tmp: Path):
    return {key: bounds[0] for key, bounds in acquisition.LIMITS.items()} | {
        "min_free_mib": 1,
        "root": tmp,
        "receiver": {"id": "rid", "enabled": True},
        "node_id": "test-node",
        "config_digest": None,
        "chrony": False,
    }


@pytest.mark.parametrize("version", [0, 1, 2])
def test_wire_sentinels_and_pack_minimization(version):
    location = bytes([0x10 | version]) + sample_location(1)[1:]
    basic = bytes([version, 16]) + b"private-aircraft-id!".ljust(20) + bytes(3)
    system = bytes([0x40 | version]) + b"x" * 24
    self_id = bytes([0x30 | version]) + b"y" * 24
    pack = bytes([0xF0 | version, 25, 4]) + basic + system + self_id + location
    first, second, third, fourth = list(messages(pack))
    assert decode(first)["id_type"] == 1
    assert "operator_latitude" not in decode(second)
    assert "description" not in decode(third)
    assert decode(fourth)["altitude_hae_m"] == 50
    assert decode(fourth)["altitude_baro_m"] is None
    filt = remoteid_radio.Filter()
    (record,) = filt.observations("fixture", 1, 7, pack, 1)
    assert record[HEADER.size :] == location and b"private-aircraft" not in record
    assert not list(filt.observations("fixture", 1, 8, pack, 2))
    assert filt.counts["DUPLICATE"] == 1
    assert not list(filt.observations("fixture", 1, 9, pack[:-1], 3))
    assert filt.counts["INVALID_MESSAGE_PACK"] == 1
    parsed = Stream()
    output = [frame for byte in record for frame in parsed.feed(bytes([byte]))]
    assert len(output) == 1 and output[0][4]["medium"] == "BLE_LEGACY"
    assert output[0][4]["checksum_status"] == "NOT_PROVIDED"
    assert decode(b"\x19" + location[1:])["parse_status"] == "UNSUPPORTED_VERSION"
    invalid = location[:5] + bytes(8) + location[13:]
    assert decode(invalid)["latitude_deg"] is None


def test_location_speed_uses_multiplier_when_interpreting_sentinel():
    frame = bytearray(sample_location(1))
    frame[3] = 255
    assert decode(frame)["speed_m_s"] == 63.75
    frame[1] |= 1
    assert decode(frame)["speed_m_s"] is None


def test_lossy_radio_envelopes_and_provider_has_no_transmit_path(tmp_path):
    wire = sample_location(7)
    ad = bytes([30]) + b"\x16\xfa\xff\x0d\x11" + wire
    address = bytes.fromhex("060504030201")
    entries = [
        (2, bytes([3, 0]) + address + bytes([len(ad)]) + ad + b"\xf0", 1),
        (
            13,
            struct.pack("<HB", 0, 0) + address + b"\x01\x03" + bytes(12) + bytes([len(ad)]) + ad,
            2,
        ),
    ]
    for kind, report, medium in entries:
        event = bytes([0x3E, len(report) + 2, kind, 1]) + report
        frame = struct.pack("<HHH", 3, 1, len(event)) + event
        ((origin, encoding, _, data),) = tuple(remoteid_radio.advertising(frame, 1))
        assert origin == "0/01:02:03:04:05:06" and encoding == medium
        assert list(remoteid_radio.payloads(data)) == [(17, wire)]
        assert not list(remoteid_radio.advertising(frame[:-1], 1))
        assert not list(remoteid_radio.advertising(frame, 0))
    source = inspect.getsource(remoteid_radio.capture)
    assert all(text not in source for text in (".send", "os.write", "subprocess", "shell="))
    assert remoteid_radio.capabilities(tmp_path)["capabilities"]["wifi_nan"] == "UNSUPPORTED"


def test_linux_monitor_bind_uses_native_channel(monkeypatch):
    from types import SimpleNamespace

    class Bind:
        def __call__(self, fd, address, size):
            assert fd == 10 and size == 6
            assert struct.unpack("=HHH", address) == (31, 0xFFFF, 2)
            return 0

    monkeypatch.setattr(
        remoteid_radio.ctypes, "CDLL", lambda *a, **kw: SimpleNamespace(bind=Bind())
    )
    remoteid_radio.bind_monitor(10)


def test_history_verification_and_source_boundary(tmp_path):
    raw = tmp_path / "captured.jsonl"
    raw.write_text(
        json.dumps(
            {"received_utc": "2026-01-01T00:00:00+00:00", "payload": sample_location(1).hex()}
        )
        + "\n"
    )
    original = raw.read_bytes()
    cfg = configuration(tmp_path / "rid")
    state = record_history(cfg, file_records(raw))
    assert state["source"] == "RECORDED" and state["state"] == "SEALED"
    assert raw.read_bytes() == original and "observation_sample" not in state
    folder = cfg["root"] / "sessions" / state["session_id"]
    (result,) = rows(folder, 5, 0, REMOTEID)
    assert result["timestamp_source"] == "RECORDED_UTC"
    assert not result["host_monotonic_ns"] and result["altitude_ref"] == "WGS84_HAE"
    with gnss_store.exclusive(cfg["root"], REMOTEID):
        for _ in range(2):
            assert gnss_store.recover(cfg["root"], True, REMOTEID)[folder.name] == "RECOVERED"
    with closing(sqlite3.connect(cfg["root"] / "remoteid.db")) as db:
        assert db.execute("select count(*) from frames").fetchone()[0] == 1
    target = tmp_path / "archive.zip"
    make_bundle(folder, REMOTEID, target, rows(folder, 10, 0, REMOTEID))
    assert verify_bundle(target)["session"]["protocol"] == "remoteid"
    for mode in ("SYNTHETIC", "RECORDED", "LINUX_SERIAL"):
        with pytest.raises(ValueError, match="source mode"):
            observation_columns(
                "protocol_summary",
                {"protocol": "remoteid", "schema_version": 1, "source_mode": mode},
            )


@pytest.mark.paced
def test_four_isolated_recorders_parallel(tmp_path):
    def test_receiver(receiver, pipe, stats, stop, binding, test, paused):
        stats.update(connection="CONNECTED", connections=1)
        filt = remoteid_radio.Filter()
        for i in range(120):
            mono = time.monotonic_ns()
            for wire in filt.observations("fixture", 4, 0, sample_location(i), mono):
                pipe.put((time.time_ns(), mono, 1, wire))
            if stop.wait(0.006):
                break
        stop.set()

    with ThreadPoolExecutor(max_workers=4) as workers:
        remote = workers.submit(
            acquisition.record,
            configuration(tmp_path / "rid"),
            threading.Event(),
            None,
            True,
            REMOTEID,
            provider=test_receiver,
        )
        serial = [workers.submit(trial, 1.5) for trial in (gnss_trial, crsf_trial, mavlink_trial)]
        for job in serial:
            result = job.result(timeout=15)
            assert result["byte_identical"] and result["result"] == "PASS", result
        report = remote.result(timeout=15)
    assert report["indexed"] == 120 and report["bytes_received"] == report["bytes_durable"]
    assert report["durability_over_5000_ms"] == 0 and report["state"] == "SEALED"
    assert "observation_sample" not in report
    assert sum(1 for _ in tmp_path.rglob("*.db")) == 1


@pytest.mark.parametrize(
    "scenario,result",
    [(x, "PROXIMITY_IN_WINDOW") for x in ("approach", "crossing")]
    + [(x, "NO_PROXIMITY_IN_WINDOW") for x in ("parallel", "layers")]
    + [
        (x, "INSUFFICIENT_DATA")
        for x in ("stale", "interrupted", "invalid_position", "height_unknown", "quality_lost")
    ],
)
def test_risk_simulation_only_and_missing_evidence(scenario, result):
    assert evaluate(REFERENCE, SCENARIOS[scenario], 0)["result"] == result
    assert (
        evaluate(replace(REFERENCE, origin="LIVE"), SCENARIOS[scenario], 0)["result"]
        == "INSUFFICIENT_DATA"
    )


@pytest.mark.paced
def test_sigkill_recovery_keeps_recent_durable_software_data(tmp_path):
    import subprocess
    import sys

    root = tmp_path / "kill"
    code = """
import queue, sys, threading, time
from pathlib import Path
from ofn_edge import acquisition
from ofn_edge.remoteid import REMOTEID
from ofn_edge.remoteid_cli import sample_location
from ofn_edge.remoteid_radio import Filter
def provider(receiver, pipe, stats, stop, binding, test, paused):
    stats.update(connection="CONNECTED", connections=1)
    filt = Filter()
    for i in range(9999):
        if stop.is_set():
            return
        at = time.monotonic_ns()
        for record in filt.observations("fixture", 4, 0, sample_location(i), at):
            pipe.put_nowait((time.time_ns(), at, 1, record))
        stop.wait(.02)
cfg = {key: bounds[0] for key, bounds in acquisition.LIMITS.items()}
cfg.update(root=Path(sys.argv[1]), receiver={"id": "test"}, node_id="test",
           chrony=False, min_free_mib=1, config_digest=None,
           flush_interval_ms=500, durability_interval_ms=5000,
           segment_seconds=7)
acquisition.record(cfg, threading.Event(), test=True, fmt=REMOTEID, provider=provider)
"""
    with subprocess.Popen([sys.executable, "-c", code, str(root)]) as proc:
        try:
            deadline = time.monotonic() + 10
            while acquisition.snapshot(root, "remoteid").get("bytes_durable", 0) == 0:
                assert proc.poll() is None and time.monotonic() < deadline
                time.sleep(0.05)
            time.sleep(5.1)
            killed_at = time.monotonic_ns()
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=5)
    assert proc.returncode == -9
    (folder,) = (root / "sessions").iterdir()
    snapshots = gnss_store.parts(folder, REMOTEID)
    stamps = [stamp for path in snapshots for stamp in gnss_store.chunks(path) if stamp[3]]
    assert stamps and 0 <= killed_at - stamps[-1][3] <= 5_000_000_000
    with gnss_store.exclusive(root, REMOTEID):
        assert gnss_store.recover(root, True, REMOTEID)[folder.name] == "RECOVERED"
    assert gnss_store.verify(folder, REMOTEID) >= 1

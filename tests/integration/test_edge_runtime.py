import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

import pytest
from ofn_edge.config import ConfigurationError, load
from ofn_edge.hardware import MockProvider, SerialInput
from ofn_edge.journal import Journal


def config(tmp_path: Path, extra="") -> Path:
    path = tmp_path / "edge.toml"
    path.write_text(
        'version=1\n[node]\nid="robot-lab"\nprofile="robot-edge"\n'
        '[runtime]\nsample_interval=0.1\n[storage]\ndirectory="state"\nmin_free_bytes=0\n' + extra
    )
    return path


def launch(path, action, *args):
    return [sys.executable, "-m", "ofn_edge.cli", "--config", str(path), action, *args]


def run(path, action, *args):
    return subprocess.run(
        launch(path, action, *args), capture_output=True, text=True, timeout=10, check=False
    )


def test_journal_preserves_unconfirmed_and_reopens(tmp_path):
    path = tmp_path / "wal.db"
    first, second, third = uuid4(), uuid4(), uuid4()
    store = Journal(path, {"events": 2})
    assert store.append("events", first, "{}")
    assert store.append("events", second, '{"x":1}')
    assert not store.append("events", third, "{}")
    with pytest.raises(ValueError, match="Conflicting"):
        store.append("events", second, "{}")
    store.confirm(first)
    assert store.append("events", third, "{}")
    assert store.next_incarnation() == 1
    store.close()
    after = Journal(path, {"events": 2})
    assert after.check() and after.next_incarnation() == 2
    assert [row[0] for row in after.records("events", 10, pending=True)] == [
        str(second),
        str(third),
    ]
    after.close()


def test_mock_disconnect_and_network_reenumeration(tmp_path):
    path = tmp_path / "scenario.json"
    path.write_text('{"serial":[],"usb":[],"camera":[],"network":[]}')
    controller = MockProvider(path)
    removed = controller.sample()
    assert removed["serial"]["state"] == "NOT_AVAILABLE"
    assert removed["usb"]["state"] == "NOT_AVAILABLE"
    assert removed["camera"]["state"] == "NOT_AVAILABLE"
    path.write_text('{"network":[{"name":"mock0","carrier":false}]}')
    restored = controller.sample()
    assert controller.source == "MOCK"
    assert restored["serial"]["state"] == "AVAILABLE"
    assert restored["network"]["value"][0]["carrier"] is False


def test_serial_provider_readonly_and_reopens_pty():
    import tty
    from os import close, openpty, ttyname, write

    master, slave = openpty()
    serial = SerialInput(Path(ttyname(slave)))
    try:
        # The test harness configures its pseudo terminal, never the provider.
        tty.setraw(slave)
        write(master, b"edge-mock")
        assert serial.read()["data_hex"] == b"edge-mock".hex()
        assert serial.fd is not None
        import fcntl

        assert fcntl.fcntl(serial.fd, fcntl.F_GETFL) & os.O_ACCMODE == os.O_RDONLY
        serial.close()
        write(master, b"reset")
        assert serial.read()["bytes"] == 5
    finally:
        serial.close()
        close(master)
        close(slave)


def test_local_runtime_without_cloud_and_validating_configuration(tmp_path):
    path = config(tmp_path)
    status = run(path, "run", "--samples", "2")
    assert status.returncode == 0, status.stderr
    first = json.loads(status.stdout)
    assert first["source"] == "MOCK" and first["connectivity"]["center_https"] == "NOT_CONFIGURED"
    assert first["hardware"]["serial"]["state"] == "AVAILABLE"
    assert json.loads(run(path, "check-store").stdout) == {"sqlite_check": ["ok"]}
    assert len(json.loads(run(path, "export").stdout)["records"]) >= 4
    bad = path.read_text().replace("version=1", "version=99")
    path.write_text(bad)
    with pytest.raises(ConfigurationError):
        load(path)


def test_low_disk_preserves_service(tmp_path):
    path = config(tmp_path)
    path.write_text(path.read_text().replace("min_free_bytes=0", "min_free_bytes=1099511627776"))
    status = run(path, "run", "--samples", "1")
    assert status.returncode == 0, status.stderr
    view = json.loads(status.stdout)
    assert view["storage"] == "LOW_DISK"
    assert view["storage_details"]["counters"]["dropped_low_disk"] > 0
    assert view["storage_details"]["sqlite_state"] == "UNKNOWN"


def test_diagnostics_auth_offline_crash_recovery(tmp_path):
    # Link detection uses HTTPS to a closed local port instead of Internet resources.
    with socket.socket() as slot:
        slot.bind(("127.0.0.1", 0))
        port = slot.getsockname()[1]
    key = tmp_path / "key"
    key.write_text("phase06-integration-token")
    key.chmod(0o600)
    path = config(
        tmp_path,
        f'[diagnostics]\nport={port}\ntoken_file="key"\n'
        '[communication]\ncenter_https="https://127.0.0.1:1/health"\n',
    )
    process = subprocess.Popen(launch(path, "run"), stdout=subprocess.DEVNULL)
    endpoint = f"http://127.0.0.1:{port}/v1/state"
    try:
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            try:
                with urlopen(endpoint, timeout=1):
                    pytest.fail("Unauthenticated diagnostics access")
            except HTTPError as refused:
                assert refused.code == 401
                try:
                    with urlopen(
                        Request(endpoint, headers={"Authorization": "Bearer " + key.read_text()}),
                        timeout=1,
                    ) as response:
                        view = json.load(response)
                        if view["connectivity"]["center_https"] != "UNKNOWN":
                            break
                except HTTPError as not_ready:
                    assert not_ready.code == 503
            except URLError:
                pass
            time.sleep(0.1)
        else:
            pytest.fail("Diagnostics never started")
        assert view["connectivity"]["center_https"] == "UNREACHABLE"
        assert view["events_written"] >= 2
    finally:
        process.send_signal(signal.SIGKILL)
        process.wait(timeout=5)
    restored = run(path, "run", "--samples", "1")
    assert restored.returncode == 0, restored.stderr
    assert json.loads(restored.stdout)["session_id"] != view["session_id"]
    assert json.loads(run(path, "check-store").stdout)["sqlite_check"] == ["ok"]


def test_recorded_gnss_quality_keeps_archival_provenance():
    from datetime import UTC, datetime

    from ofn_edge.gnss import assess_recorded, recorded

    sample = recorded(Path("configs/edge/gnss-recorded.json"))
    assert sample["source"] == "REPLAY" and sample["satellites"] == 9
    assert sample["vertical_datum"] == "WGS84_ELLIPSOID"
    assert assess_recorded(sample, datetime.now(UTC))["state"] == "UNKNOWN"


def test_media_failure_does_not_stop_observation_or_journal(tmp_path):
    path = config(tmp_path, '[media]\nprovider="recorded"\nsource="does-not-exist.mp4"\n')
    completed = run(path, "run", "--samples", "1")
    assert completed.returncode == 0, completed.stderr
    status = json.loads(completed.stdout)
    assert status["media"]["state"] == "NOT_AVAILABLE"
    assert status["events_written"] >= 3
    assert status["hardware"]["serial"]["state"] == "AVAILABLE"


def test_mavlink_serial_retains_valid_bytes_across_chunk_boundaries():
    from ofn_mavlink.serial_input import SerialTelemetry
    from pymavlink.dialects.v20 import common

    parser = SerialTelemetry()
    device = common.MAVLink(None, srcSystem=7, srcComponent=3)
    raw = device.heartbeat_encode(2, 3, 0, 0, 4).pack(device)
    assert parser.read(raw[:5])["samples"] == []
    frame = parser.read(raw[5:])["samples"][0]
    assert frame["raw_hex"] == raw.hex() and frame["system_id"] == 7
    assert frame["normalized"]["backend"] == "LINUX_SERIAL"


def test_slow_media_hardware_and_center_keep_recording(tmp_path, monkeypatch):
    from threading import Event, Timer

    from ofn_edge import runtime

    blocked = Event()
    entered = {name: Event() for name in ("media", "hardware", "center")}

    def block(name):
        entered[name].set()
        blocked.wait(3)
        raise OSError("simulated failure")

    monkeypatch.setattr(runtime.media, "inspect", lambda config: block("media"))
    monkeypatch.setattr(runtime, "center_health", lambda address: block("center"))
    monkeypatch.setattr(MockProvider, "sample", lambda self: block("hardware"))
    conf = load(config(tmp_path, '[communication]\ncenter_https="https://127.0.0.1/health"\n'))
    conf.state.mkdir(mode=0o700)
    edge = runtime.Runtime(conf, Event())
    started = time.monotonic()
    timer = Timer(1.3, blocked.set)
    timer.start()
    try:
        edge.run(2)
        assert time.monotonic() - started < 1
        assert all(event.is_set() for event in entered.values())
        assert edge.view["storage"] == "AVAILABLE"
        assert edge.view["media"]["last_valid_at"] is None
        assert edge.view["connectivity"]["center_https"] == "UNKNOWN"
        assert edge.view["hardware"]["state"] == "UNKNOWN"
        assert edge.view["events_written"] >= 3
    finally:
        blocked.set()
        timer.cancel()


def test_sqlite_write_failure_survives_disk_recheck_and_recovers(tmp_path):
    from contextlib import closing
    from sqlite3 import connect
    from threading import Event

    from ofn_edge.runtime import Runtime

    conf = load(config(tmp_path))
    conf.state.mkdir(mode=0o700)
    edge = Runtime(conf, Event())
    try:
        edge.tick()
        with closing(connect(conf.state / "edge.db")) as lock:
            lock.execute("BEGIN IMMEDIATE")
            edge.tick()
            edge.tick()
            assert edge.view["storage"] == "DEGRADED"
            state = edge.view["storage_details"]
            assert state["disk_state"] == "AVAILABLE"
            assert state["sqlite_state"] == "DEGRADED"
            assert state["counters"]["dropped_sqlite"] == 2
            lock.rollback()
        edge.tick()
        assert edge.view["storage"] == "AVAILABLE"
    finally:
        edge.run(0)
    restarted = run(config(tmp_path), "run", "--samples", "1")
    assert restarted.returncode == 0, restarted.stderr
    report = json.loads(restarted.stdout)
    assert report["storage_details"]["counters"]["dropped_sqlite"] == 2


def test_runtime_storage_limits_and_keep_oversize_metadata(tmp_path):
    from ofn_edge.journal import RuntimeJournal

    path = tmp_path / "edge.db"
    journal = RuntimeJournal(path, 2, 60)
    one, two, three = (str(uuid4()) for _ in range(3))
    now = "2026-01-01T00:01:00+00:00"
    assert journal.write(one, '{"first":true}', "mqtt", now)
    assert journal.write(two, json.dumps("x" * 9000), "oversize", now)
    assert not journal.write(three, "{}", "mqtt", now)
    first = journal.stats()
    assert first["pending"] == first["local_retained"] == 1
    assert first["wal_bytes"] > 0
    assert first["last_persisted_at"] == now
    journal.confirm(one)
    assert not journal.write(three, "{}", "mqtt", now)
    assert journal.write(three, "{}", "mqtt", "2026-01-01T00:03:00+00:00")
    journal.close()
    restored = RuntimeJournal(path, 2, 60)
    assert restored.stats()["records"] == 2
    assert [row[0] for row in restored.records("events", 2, pending=True)] == [three]
    restored.close()


def test_lowered_journal_quota_keeps_pending_and_prunes_atomically(tmp_path):
    from ofn_edge.journal import RuntimeJournal

    path = tmp_path / "edge.db"
    at = "2026-01-01T00:00:00+00:00"
    with_store = RuntimeJournal(path, 4, 0)
    ids = [str(uuid4()) for _ in range(5)]
    for key in ids[:4]:
        assert with_store.write(key, "{}", "mqtt", at)
    with_store.confirm(ids[0])
    with_store.close()

    smaller = RuntimeJournal(path, 2, 0)
    try:
        assert not smaller.write(ids[4], "{}", "local", at)
        assert smaller.stats()["records"] == 4
        smaller.confirm(ids[1])
        smaller.confirm(ids[2])
        assert smaller.write(ids[4], "{}", "local", at)
        assert smaller.stats()["records"] == 2
        assert smaller.records("events", 2, pending=True) == [(ids[3], "{}")]
    finally:
        smaller.close()


def test_stationary_nmea_readonly_pty_and_disconnect():
    import tty

    from ofn_edge.hardware import LinuxProvider

    master, slave = os.openpty()
    tty.setraw(slave)
    provider = LinuxProvider(Path(os.ttyname(slave)), protocol="nmea")

    def send(body):
        checksum = 0
        for byte in body.encode():
            checksum ^= byte
        return f"${body}*{checksum:02X}\r\n".encode()

    try:
        assert provider.sample()["serial_input"]["reason"] == "no_data"
        raw = send("GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,")
        os.write(master, raw[:15])
        assert provider.sample()["serial_input"]["gnss"]["quality"] == "UNKNOWN"
        os.write(master, raw[15:])
        fix = provider.sample()["serial_input"]["gnss"]
        assert fix["source"] == "LINUX_SERIAL_NMEA" and fix["satellites"] == 8
        assert fix["captured_at"] is None and fix["receiver_utc_time_of_day"] == "123519"
        assert fix["vertical_datum"] == "MSL"
        assert fix["position"]["latitude_deg"] == pytest.approx(48.1173)
        assert fix["raw_observation"].encode() == raw[:-1]
        os.write(master, raw[:-4] + b"00\r\n")
        assert provider.sample()["serial_input"]["gnss"]["invalid_sentences"] == 1
        os.write(master, send("GNGGA,123520,,,,,0,00,99.99,,,,,,"))
        no_fix = provider.sample()["serial_input"]["gnss"]
        assert no_fix["validity"] == "invalid" and no_fix["position"] is None
        os.close(master)
        master = -1
        assert provider.sample()["serial_input"]["state"] == "NOT_AVAILABLE"
    finally:
        provider.close()
        if master >= 0:
            os.close(master)
        os.close(slave)


def test_archive_provenance_stays_out_of_live_projection(tmp_path, monkeypatch):
    from datetime import UTC, datetime

    from fastapi.testclient import TestClient
    from ofn_center.api import create_app
    from ofn_center.edge_history import EdgeArchive
    from ofn_center.store import Store, metadata
    from ofn_edge.history import topic
    from ofn_transport import Frame, MockTransport

    url = "sqlite:///" + str(tmp_path / "archive.db")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("OFN_VIEWER_TOKEN", "phase071-viewer-test-token")
    monkeypatch.setenv("OFN_EDGE_HISTORY", "1")
    monkeypatch.setattr("ofn_center.ingest.MqttTransport", lambda _: MockTransport())
    store = Store(url)
    metadata.create_all(store.engine)
    archive = EdgeArchive(store.engine, MockTransport())
    now = datetime.now(UTC)
    for source in ("LINUX", "MOCK"):
        node = f"lab-edge-{source.lower()}"
        sample = {
            "id": str(uuid4()),
            "node_id": node,
            "session_id": str(uuid4()),
            "source": source,
            "kind": "observation",
            "at": now.isoformat(),
            "data": {"navigation": {"source": "REPLAY", "quality": "UNKNOWN"}},
        }
        frame = Frame(topic(node, "record"), json.dumps(sample).encode(), now)
        assert archive.persist(frame) == archive.persist(frame)
        assert archive.summary(node, 10) == [sample]
    with TestClient(create_app()) as client:
        assert client.post(
            "/api/v1/session", json={"token": "phase071-viewer-test-token"}
        ).is_success
        saved = client.get("/api/v1/edge-history", params={"node_id": "lab-edge-linux"}).json()
        assert saved["mode"] == "REPLAY" and saved["records"][0]["source"] == "LINUX"
        response = client.get("/api/v1/state")
        assert response.is_success
        assert not any(
            device["device_id"].startswith("lab-edge-") for device in response.json()["devices"]
        )


def test_pi_acceptance_cloud_smoke_has_no_physical_pass(tmp_path):
    output = tmp_path / "smoke.jsonl"
    result = subprocess.run(
        [
            sys.executable,
            "scripts/edge_pi_bench.py",
            "--level",
            "3",
            "--reference",
            "3B",
            "--storage",
            str(tmp_path),
            "--pid",
            f"test={os.getpid()}",
            "--smoke-seconds",
            "0.25",
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    report = json.loads(result.stdout)
    assert report["status"] == "NOT_RUN" and report["mode"] == "CLOUD_SMOKE"
    assert report["reference_test_complete"] is False
    assert len(output.read_text().splitlines()) >= 3
    assert "**NOT_RUN**" in output.with_suffix(".md").read_text()


def test_uvc_queries_open_only_readonly(monkeypatch):
    import fcntl
    import struct

    from ofn_edge.uvc import inspect

    def ioctl(fd, command, data):
        assert fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE == os.O_RDONLY
        request = command & 0xFF
        if struct.unpack_from("=I", data)[0] != 0:
            raise OSError(22, "end of enumeration")
        if request == 2:
            assert len(data) == 64
            struct.pack_into("=I", data, 44, int.from_bytes(b"MJPG", "little"))
        elif request == 74:
            assert len(data) == 44
            struct.pack_into("=3I", data, 8, 1, 640, 480)
        else:
            assert request == 75 and len(data) == 52
            struct.pack_into("=3I", data, 16, 1, 1, 30)

    monkeypatch.setattr(fcntl, "ioctl", ioctl)
    camera = inspect(Path("/dev/null"))
    assert camera["formats"] == [
        {
            "fourcc": "MJPG",
            "sizes": [
                {
                    "width": 640,
                    "height": 480,
                    "frame_rates": [{"fps_numerator": 30, "fps_denominator": 1}],
                }
            ],
        }
    ]


def test_probe_reports_live_logical_timeout_and_worker_shutdown():
    from logging import getLogger
    from threading import Event

    from ofn_edge.diagnostic_probe import DiagnosticProbe

    entered = Event()
    unstick = Event()
    invocations = []

    def blocked():
        invocations.append(1)
        entered.set()
        unstick.wait(2)
        return {"state": "AVAILABLE"}

    probe = DiagnosticProbe(
        "stalled", blocked, interval=0.05, deadline=0.02, log=getLogger(__name__)
    )
    probe.thread.start()
    try:
        assert entered.wait(1)
        limit = time.monotonic() + 1
        while time.monotonic() < limit and probe.view().get("diagnostic_event") != "PROBE_TIMEOUT":
            time.sleep(0.005)
        assert probe.view()["in_flight"] is True
        result = probe.finish(0.02)
        assert result["diagnostic_event"] == "WORKER_SHUTDOWN_FAILURE"
        assert result["worker_alive"] is True
        assert len(invocations) == 1
    finally:
        unstick.set()
        probe.thread.join(1)


def test_probe_classifies_return_exception_unavailable_and_stale(monkeypatch):
    from logging import getLogger

    from ofn_edge import diagnostic_probe

    class Clock:
        monotonic = staticmethod(lambda: 10.0)

    monkeypatch.setattr(diagnostic_probe, "time", Clock)

    def run_once(sample):
        probe = diagnostic_probe.DiagnosticProbe(
            "test", sample, interval=1, deadline=0.5, log=getLogger(__name__)
        )
        original = probe.sample

        def wrapper():
            try:
                return original()
            finally:
                probe.stop.set()

        probe.sample = wrapper
        probe.run()
        return probe

    def errors():
        raise ValueError("fixture")

    assert run_once(errors).view()["diagnostic_event"] == "PROVIDER_EXCEPTION"
    assert (
        run_once(lambda: {"state": "NOT_AVAILABLE"}).view()["diagnostic_event"]
        == "PROVIDER_UNAVAILABLE"
    )

    def slow():
        Clock.monotonic = staticmethod(lambda: 11.0)
        return {"state": "AVAILABLE"}

    assert run_once(slow).view()["in_flight"] is False
    healthy = run_once(lambda: {"state": "AVAILABLE"})
    assert healthy.view()["last_valid_at"]
    Clock.monotonic = staticmethod(lambda: 13.0)
    assert healthy.view()["diagnostic_event"] == "PROBE_STALE"


def test_readonly_uvc_reports_device_loss_and_reenumeration(monkeypatch):
    import errno
    import fcntl
    import struct

    from ofn_edge.uvc import inspect

    def unplugged(fd, request, data):
        raise OSError(errno.ENODEV, "fixture unplugged")

    monkeypatch.setattr(fcntl, "ioctl", unplugged)
    assert inspect(Path("/dev/null"))["reason"] == "device_disconnected"

    def reinserted(fd, request, data):
        if request & 0xFF != 2 or struct.unpack_from("=I", data)[0]:
            raise OSError(errno.EINVAL, "no more formats")
        struct.pack_into("=I", data, 44, int.from_bytes(b"YUYV", "little"))

    monkeypatch.setattr(fcntl, "ioctl", reinserted)
    restored = inspect(Path("/dev/null"))
    assert restored["state"] == "AVAILABLE" and restored["formats"][0]["fourcc"] == "YUYV"

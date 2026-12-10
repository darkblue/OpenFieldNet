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
    assert json.loads(status.stdout)["storage"] == "LOW_DISK"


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

"""Passive CRSF exercises. Every writable serial descriptor belongs to an allocated PTY."""

import fcntl
import os
import pty
import random
import time
from contextlib import closing
from pathlib import Path

import pytest
from ofn_edge import acquisition, gnss_store
from ofn_edge.crsf_cli import CRSF
from ofn_edge.crsf_stream import Stream, crc8
from ofn_edge.crsf_test import pty_trial, sample
from ofn_edge.linux_baud import TCGETS2, TERMIOS2, UnsupportedBaudrate, set_speed


def test_known_wire_and_noise():
    # Fixed offline wire fixture, CRC/DVB-S2 check value independently specified.
    assert crc8(b"123456789") == 0xBC
    raw = bytes.fromhex("c80c14460058fb000704515c034e")
    assert raw[-1] == crc8(raw[2:-1])
    frame = next(Stream().feed(raw))
    assert frame[2] == "LINK_STATISTICS"
    assert frame[4]["uplink_snr_db"] == -5
    assert frame[4]["downlink_lq_percent"] == 92
    damaged = bytearray(sample(3))
    damaged[13] ^= 1
    unknown = b"\xc8\x03\x55\x11" + bytes((crc8(b"\x55\x11"),))
    stream = Stream()
    combined = b"\xc8\xff" + damaged + unknown + sample(11)
    rng = random.Random(81)
    frames = []
    start = 0
    while start < len(combined):
        step = rng.randint(1, 13)
        frames.extend(stream.feed(combined[start : start + step]))
        assert len(stream.buf) < 64
        start += step
    frames.extend(stream.feed(b"", final=True))
    assert any(frame[3] == "BAD_LENGTH" for frame in frames)
    assert any(frame[3] == "BAD_CRC" for frame in frames)
    assert any(frame[4].get("unknown") for frame in frames)
    assert frames[-1][4]["channels_raw"] == list(range(11, 27))
    for _ in Stream().feed(b"\xc8\xff" * (512 * 1024)):
        pass


@pytest.mark.parametrize("baud", acquisition.CRSF_BAUD)
def test_pty_exact_and_read_only(baud):
    master, slave = pty.openpty()
    try:
        receiver = {"device": os.ttyname(slave)}
        with acquisition.opened(receiver, baud, test=True) as (fd, _):
            assert fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE == os.O_RDONLY
            settings = bytearray(TERMIOS2.size)
            fcntl.ioctl(fd, TCGETS2, settings)
            assert TERMIOS2.unpack(settings)[-2:] == (baud, baud)
            with pytest.raises(BlockingIOError), acquisition.opened(receiver, baud, test=True):
                pytest.fail("serial ownership conflict not detected")
    finally:
        os.close(master)
        os.close(slave)


def test_unsupported_nonstandard_rate(monkeypatch):
    master, slave = pty.openpty()
    try:

        def unsupported(*args):
            raise OSError("unsupported ioctl")

        monkeypatch.setattr(fcntl, "ioctl", unsupported)
        with pytest.raises(UnsupportedBaudrate, match="420000"):
            set_speed(slave, 420000)
    finally:
        os.close(master)
        os.close(slave)


def test_crsf_native_capture_and_recovery():
    result = pty_trial(1.5)
    assert result["result"] == result["deadline_1s"] == "PASS", result
    assert result["byte_identical"] and result["dropped"] == 0
    crash = pty_trial(1.5, kill=True)
    assert crash["result"] == "PASS" and crash["signal"] == "SIGKILL", crash


def test_raw_survives_sqlite_contention_and_rebuild(tmp_path):
    root = tmp_path / "recorder"
    settings = {key: bounds[0] for key, bounds in acquisition.LIMITS.items()}
    settings["min_free_mib"] = 1
    identity = {
        "node_id": "lab",
        "receiver_id": "test",
        "boot_id": acquisition.BOOT,
        "protocol": "crsf",
    }
    with gnss_store.exclusive(root, CRSF), closing(gnss_store.connect(root, CRSF)) as db:
        db.execute("BEGIN IMMEDIATE")
        writer = gnss_store.Writer(root, identity, settings, CRSF)
        raw = sample(7) + sample(8)[:5]
        writer.append((time.time_ns(), time.monotonic_ns(), 1, raw))
        result = writer.close()
        db.rollback()
        assert result["sqlite"] == "DEGRADED"
        assert gnss_store.parts(writer.folder, CRSF)[0].read_bytes() == raw
        assert gnss_store.verify(writer.folder, CRSF) == 1
        expected = len(list(Stream().feed(raw, final=True)))
        for _ in range(2):
            assert gnss_store.recover(root, True, CRSF)[writer.folder.name] == "RECOVERED"
            assert db.execute("select count(*) from frames").fetchone()[0] == expected


def test_capacity_and_alignment_states(tmp_path, monkeypatch):
    root = tmp_path / "recorder"
    settings = {key: bounds[0] for key, bounds in acquisition.LIMITS.items()}
    with gnss_store.exclusive(root, CRSF):
        writer = gnss_store.Writer(root, {"protocol": "crsf"}, settings, CRSF)
        usage = shutil_usage = gnss_store.shutil.disk_usage(root)
        monkeypatch.setattr(gnss_store.shutil, "disk_usage", lambda _: usage._replace(free=0))
        writer.append((time.time_ns(), time.monotonic_ns(), 1, sample(1)))
        assert writer.stats["state"] == "STORAGE_BLOCKED"
        assert writer.close()["dropped_bytes"] == len(sample(1))
        assert shutil_usage.total > 0 and not gnss_store.parts(writer.folder, CRSF)
    stats = {"connection": "CONNECTED", "connections": 2, "last_observation_generation": 1}
    assert acquisition.observation_state(stats, 5_000_000_000) == "NO_VALID_FRAMES"
    stats.update(last_observation_generation=2, last_observation_ns=1)
    assert acquisition.observation_state(stats, 5_000_000_000) == "STALE"


def test_protocol_defaults_and_no_live_routing():
    config = acquisition.load(Path("configs/edge/crsf.toml"), "crsf")
    assert config["receiver"]["read_only"] is True
    assert config["receiver"]["baudrate"] == 420000
    assert config["root"] != acquisition.default_state()
    scope = Path("packages/edge/src/ofn_edge")
    for module in ("crsf_cli.py", "crsf_stream.py", "linux_baud.py"):
        source = (scope / module).read_text()
        assert all(word not in source for word in ("os.write(", "mqtt", "mavlink", "O_RDWR"))

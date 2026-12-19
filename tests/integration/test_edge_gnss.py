"""Cloud evidence only. Synthetic frames and isolated Linux PTYs."""

import os
import pty
import struct
import time
import tomllib
from contextlib import closing
from pathlib import Path

import pytest
from ofn_edge import acquisition as ac
from ofn_edge import gnss_store as store
from ofn_edge.gnss_cli import describe, rows
from ofn_edge.gnss_stream import Stream
from ofn_edge.gnss_test import fixture, line, packet, trial
from ofn_edge.hardware import SerialInput

CONFIG = Path("configs/edge/gnss.toml")


@pytest.mark.parametrize(
    ("body", "name"),
    [
        ("GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,", "GGA"),
        ("GNGNS,123519,4807.038,N,01131.000,E,AD,08,0.9,545.4,46.9,,", "GNS"),
        ("GPGSA,A,3,01,02,03,04,05,06,07,08,09,10,11,12,1.2,0.8,1.0", "GSA"),
        ("GAGSV,1,1,01,10,45,111,42,1", "GSV"),
        ("GPRMC,235959,A,4807.038,N,01131.000,E,022.4,084.4,230394,003.1,W", "RMC"),
        ("GPVTG,054.7,T,034.4,M,005.5,N,010.2,K", "VTG"),
        ("GNGST,123519,1,1,1,1,0.5,1.0,3", "GST"),
        ("GNGLL,4807.038,N,01131.000,E,123519,A", "GLL"),
        ("GPZDA,201530.00,04,07,2002,00,00", "ZDA"),
    ],
)
def test_nmea(body, name):
    frame = line(body)
    stream = Stream()
    rows = [r for b in frame for r in stream.feed(bytes([b]))]
    assert len(rows) == 1 and rows[0][2] == name and rows[0][3] == "OK"


@pytest.mark.parametrize(
    ("mid", "size", "name"),
    [
        (7, 92, "PVT"),
        (7, 84, "PVT"),
        (2, 28, "POSLLH"),
        (3, 16, "STATUS"),
        (0x35, 8, "SAT"),
        (0x30, 8, "SVINFO"),
        (4, 18, "DOP"),
        (0x32, 12, "SBAS"),
        (0x20, 16, "TIMEGPS"),
        (0x21, 20, "TIMEUTC"),
        (0x22, 20, "CLOCK"),
        (6, 52, "SOL"),
        (0x12, 36, "VELNED"),
        (9, 60, "HW"),
        (4, 40, "VER"),
        (0x38, 4, "RF"),
    ],
)
def test_ubx(mid, size, name):
    body = bytearray(size)
    if name == "SAT":
        body[4] = 1
    frame = packet(mid, body, 10 if name in {"HW", "VER", "RF"} else 1)
    for offset in range(len(frame) + 1):
        stream = Stream()
        (row,) = [*stream.feed(frame[:offset]), *stream.feed(frame[offset:])]
        assert row[2].endswith("-" + name) and row[3] == "OK"
        if name == "PVT":
            assert not row[-1]["valid"] and not row[-1]["receiver_time_validity"]


def test_sat_and_sbas_are_distinct():
    sat = packet(
        0x35, bytes(4) + bytes([1, 1, 0, 0]) + struct.pack("<BBBbhhI", 1, 120, 44, 57, 80, 0, 8)
    )
    (row,) = Stream().feed(sat)
    assert row[-1]["satellites"][0]["constellation"] == "SBAS" and "dgnss" not in row[-1]
    stream = Stream()
    a = line("GPGSV,2,1,02,33,45,111,42,1")
    b = line("GPGSV,2,2,02,10,45,111,42,1")
    assert next(iter(stream.feed(b)))[-1]["missing_parts"]
    assert list(stream.feed(a + b))[-1][-1]["cycle_count"] == 2
    assert list(stream.feed(a + a))[-1][-1]["missing_previous"]
    assert next(iter(stream.feed(b, 3000000000)))[-1]["missing_parts"]


def test_resync():
    damaged = bytearray(fixture(0))
    damaged[27] ^= 1
    mixed = (
        b"noise\xb5\x62\x01\x02\xff\xff" + damaged + packet(99, b"abc") + b"$XX*01\n" + fixture(1)
    )
    data = list(Stream().feed(mixed))
    assert [r[2] for r in data[-2:]] == ["NAV-CLOCK", "GGA"]
    assert len([r for r in data if r[3] == "FAILED"]) >= 3
    assert any(r[-1].get("unknown") for r in data)


def test_time_evidence():
    stream = Stream()
    a, b = stream.feed(
        line("GPZDA,235959,04,07,2002,00,00") + line("GPZDA,000001,05,07,2002,00,00")
    )
    assert a[-1]["receiver_date"] == "2002-07-04" and b[-1]["clock_event"] == "MIDNIGHT_POSSIBLE"
    a, b = stream.feed(
        b"".join(packet(32, struct.pack("<IihbBI", 100, 0, w, 18, 7, 10)) for w in [1023, 0])
    )
    assert b[-1]["clock_event"] == "WEEK_ROLLOVER_OR_RESET"
    assert "receiver_time" not in a[-1] and a[-1]["gps_week"] == 1023


def test_ownership():
    m, s = pty.openpty()
    try:
        path = os.ttyname(s)
        with ac.opened({"device": path}, 9600, True):
            with pytest.raises(BlockingIOError), ac.opened({"device": path}, 115200, True):
                pytest.fail()
            assert SerialInput(Path(path)).read()["state"] == "NOT_AVAILABLE"
    finally:
        os.close(m)
        os.close(s)


def test_config(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert ac.load(CONFIG)["root"] == tmp_path / ".local/state/openfieldnet-gnss"
    assert tomllib.loads(CONFIG.read_text())["receiver"]["baudrate"] == 115200
    for bad in ("baudrate = 12", 'device = "/dev/null"', "read_only = false", 'protocol = "send"'):
        path = tmp_path / "invalid.toml"
        path.write_text(
            "\n".join(
                bad if line.startswith(bad.split("=")[0]) else line
                for line in CONFIG.read_text().splitlines()
            )
        )
        with pytest.raises(ValueError):
            ac.load(path)
    assert ac.valid_path("/dev/serial/by-id/u-blox_000-1")
    assert not ac.valid_path("/dev/pts/4")


def writer(root):
    cfg = ac.load(CONFIG)
    cfg["min_free_mib"] = 1
    return store.Writer(root, {"node_id": "lab"}, cfg)


def push(w, data):
    w.stats["bytes_received"] += len(data)
    w.append((time.time_ns(), time.monotonic_ns(), 1, data))


def test_durable_offsets_and_rebuild(tmp_path):
    with store.exclusive(tmp_path):
        w = writer(tmp_path)
        data = fixture(1)
        push(w, data[:9])
        assert w.stats["bytes_durable"] == 0
        w.seal()
        push(w, data[9:])
        w.close()
        assert store.verify(w.folder) == 2
        for _ in range(2):
            assert store.recover(tmp_path, True)[w.folder.name] == "RECOVERED"
            result = list(rows(w.folder, 10, 0))
            assert [r["sequence_number"] for r in result] == [0, 28]
            assert result[1]["raw_offset"] == 19 and describe(result)["positions"] == 1
        store.parts(w.folder)[0].write_bytes(b"bad")
        assert store.recover(tmp_path, True)[w.folder.name] == "CORRUPTED"


def test_database_blocked_raw_survives(tmp_path):
    with store.exclusive(tmp_path), closing(store.connect(tmp_path)) as db:
        db.execute("BEGIN IMMEDIATE")
        w = writer(tmp_path)
        push(w, fixture(1))
        w.sync()
        stats = w.close()
        assert stats["sqlite"] == "DEGRADED" and stats["bytes_durable"] == len(fixture(1))
        db.rollback()
        assert store.recover(tmp_path)[w.folder.name] == "RECOVERED"
        assert len(list(rows(w.folder, 4, 0))) == 2


def test_low_space_and_sync_failure(tmp_path, monkeypatch):
    with store.exclusive(tmp_path):
        w = writer(tmp_path)
        w.cfg["min_free_mib"] = 100000000
        push(w, fixture(0))
        assert w.stats["state"] == "STORAGE_BLOCKED"
        w.cfg["min_free_mib"] = 1
        push(w, fixture(1))
        with monkeypatch.context() as patch:
            patch.setattr(os, "fdatasync", lambda fd: (_ for _ in ()).throw(OSError()))
            with pytest.raises(OSError):
                w.sync()
            assert w.stats["bytes_durable"] == 0
        assert w.close()["state"] == "PARTIAL"


@pytest.mark.parametrize(("baud", "kill"), [(9600, False), (115200, False), (115200, True)])
@pytest.mark.paced
def test_pty(baud, kill):
    result = trial(1.4, kill, baud)
    assert result["result"] == "PASS"
    if not kill:
        assert result["byte_identical"] and result["dropped"] == 0


def test_stale_fix_and_host_step(tmp_path):
    with store.exclusive(tmp_path):
        w = writer(tmp_path)
        for wall, mono in ((5_000_000_000, 1), (2_000_000_000, 2)):
            w.stats["bytes_received"] += len(fixture(1))
            w.append((wall, mono, 1, fixture(1)))
        assert w.close()["host_clock_steps"] == 1
        ts = time.monotonic_ns()
        store.save(
            tmp_path / "status.json",
            {
                "updated_ns": ts,
                "boot_id": ac.BOOT,
                "state": "RECORDING",
                "connection": "CONNECTED",
                "fix_observed_ns": ts - 5_000_000_000,
                "last_frame_ns": ts,
                "fix_valid": True,
            },
        )
        s = ac.snapshot(tmp_path)
        assert s["fresh"] and s["fix_valid"] is None


def test_missing_index_rebuilt_but_missing_seal_rejected(tmp_path):
    with store.exclusive(tmp_path):
        w = writer(tmp_path)
        push(w, fixture(0))
        w.close()
        with closing(store.connect(tmp_path)) as db:
            db.execute("DELETE FROM frames")
            db.commit()
        assert store.recover(tmp_path)[w.folder.name] == "RECOVERED"
        assert len(list(rows(w.folder, 10, 0))) == 2
        store.parts(w.folder)[0].with_suffix(".json").unlink()
        assert store.recover(tmp_path, True)[w.folder.name] == "CORRUPTED"


def test_capabilities_need_valid_evidence(tmp_path):
    with store.exclusive(tmp_path):
        w = writer(tmp_path)
        push(w, fixture(1) + b"$GPGSV,1,1,01*00\r\n")
        caps = w.close()["capabilities"]
        assert caps["topics"]["GGA"] == "OBSERVED"
        assert caps["topics"]["GSV"] == "NOT_OBSERVED"
        assert caps["receiver_support"] == "UNKNOWN"

"""Software fixtures only. No physical clock or receiver assertions."""

import json
import runpy
import subprocess
import sys
import zipfile
from datetime import UTC, datetime
from functools import reduce
from hashlib import sha256
from operator import xor
from uuid import uuid4

import pytest
from fastapi import HTTPException
from ofn_center import ground
from ofn_center.ground_analysis import analyze, from_log, overview, topic_groups
from ofn_center.ground_export import export_files, table
from ofn_edge import recorder
from ofn_edge.clock import observe, tracking
from ofn_edge.nmea_history import decode
from ofn_protocol.ground import GroundRun
from ofn_protocol.time_evidence import ClockEvidence, TimeAnchor, reference

convert = runpy.run_path("scripts/ground_import.py")


def config():
    return {
        "schema_version": 1,
        "kind": "RECORDED_DATA",
        "hardware": "tester",
        "environment": "lab",
        "experiment": str(uuid4()),
        "gap_s": 2,
    }


def nmea(text):
    data = text.encode()
    return b"$" + data + f"*{reduce(xor, data):02X}\r\n".encode()


def fix(t):
    return nmea(f"GPGGA,{t},4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,")


def test_identity_stable_and_different_revision(tmp_path):
    settings = config()
    a = convert["convert"](fix("120001"), settings, "gga")
    b = convert["convert"](fix("120001"), dict(reversed(list(settings.items()))), "gga")
    c = convert["convert"](fix("120001"), settings | {"gap_s": 1}, "gga")
    assert a == b and a.session != c.session and a.log_sha256 == c.log_sha256
    assert a.config_sha256 != c.config_sha256
    doc = a.model_dump_json().encode()
    assert not ground.save(tmp_path, doc)["duplicate"]
    assert ground.save(tmp_path, doc)["duplicate"]
    alternate = a.model_copy(update={"session": uuid4()})
    assert ground.save(tmp_path, alternate.model_dump_json().encode())["session"] == str(a.session)
    alternate.observations[0].lat = 2
    with pytest.raises(HTTPException):
        ground.save(tmp_path, alternate.model_dump_json().encode())
    assert not ground.save(tmp_path, c.model_dump_json().encode())["duplicate"]


def test_nmea_independent_satellites_and_diagnostics():
    rmc = decode(nmea("GNRMC,235959,A,4807.038,N,01131.000,E,10,85,290224,,,A"), 1)[1][0]
    assert rmc["ground_mps"] == pytest.approx(5.1444444) and rmc["receiver_date"] == "290224"
    assert decode(nmea("GPRMC,120000,V,,,,,,,010124,,,N"), 2)[1][0]["valid"] is False
    gsv = decode(nmea("GAGSV,1,1,02,01,45,180,32,02,40,200,,7"), 3)[1]
    assert gsv[0]["constellation"] == "Galileo" and gsv[1]["cn0_dbhz"] is None
    assert gsv[0]["signal_id"] == "7" and "lat" not in gsv[0]
    gsa = decode(
        nmea(",".join(["GLGSA", "A", "3", "01", "02"] + [""] * 10 + ["1", "0.8", "1.3"])), 4
    )[1]
    assert len(gsa) == 2 and gsa[0]["hdop"] == 0.8
    gst = decode(nmea("GBGST,120000,0,0,0,0,1,2,3"), 5)[1][0]
    assert gst["sigma_lat_m"] == 1 and gst["constellation"] == "BeiDou" and "accuracy_m" not in gst


def test_midnight_duplicate_leap_error_and_rollback(tmp_path):
    raw = tmp_path / "sensor"
    raw.write_bytes(
        fix("235959") * 2
        + fix("235960")
        + fix("000001")
        + b"$GPGGA,invalid*00\n"
        + fix("000002")
        + fix("000001")
    )
    out = tmp_path / "parts"
    index = convert["segments"](raw, config(), "nmea", out)
    runs = [GroundRun.model_validate_json((out / e["file"]).read_bytes()) for e in index]
    valid = [r for r in runs if r.topic == "GGA"]
    assert len(valid) == 2 and valid[1].epoch == 1
    assert valid[0].observations[1].t == 86401
    assert valid[0].observations[1].event == "MIDNIGHT"
    assert valid[0].observations[2].event == "GAP"
    assert valid[1].observations[0].event == "CLOCK_CHANGE"
    assert any(r.basis == "unknown" and r.observations[0].event == "LEAP_SECOND" for r in runs)
    assert any(r.observations[0].checksum == "INVALID" for r in runs)
    assert json.loads((out / "audit.jsonl").read_text().splitlines()[1])["duplicate"]


def test_clock_evidence_boundaries():
    boot = uuid4()
    utc = datetime(2024, 1, 1, tzinfo=UTC)
    anchor = TimeAnchor(
        t=10,
        utc=utc,
        source="bench",
        uncertainty_s=0.05,
        radius_s=20,
        drift_ppm=100,
        boot_session=boot,
    )
    assert reference(20, "monotonic", [anchor], boot)["uncertainty_s"] == pytest.approx(0.051)
    for basis, session, t in [
        ("unknown", boot, 10),
        ("monotonic", uuid4(), 11),
        ("monotonic", boot, 31),
        ("gps", boot, 10),
    ]:
        assert reference(t, basis, [anchor], session)["utc"] is None
    assert reference(15, "monotonic", [anchor], boot, 0.01)["status"] == "LOW_CONFIDENCE"
    gps = utc.timestamp() - 315964800 + 18
    known = TimeAnchor(t=gps, utc=utc, source="fixture", gps_utc_s=18, uncertainty_s=0.2)
    assert reference(gps, "gps", [known], None)["utc"] == utc.isoformat()
    assert reference(gps, "gps", [known.model_copy(update={"gps_utc_s": 17})], None)["utc"] is None
    with pytest.raises(ValueError):
        TimeAnchor(t=10, utc=utc, source="fixture", uncertainty_s=0, radius_s=2)


def test_clock_diagnostics(monkeypatch):
    report = tracking(
        "Leap status : Normal\nSystem time : 0.002 seconds slow of NTP time\nRoot delay : 0.01 seconds\nRoot dispersion : 0.003 seconds\nFrequency : 2 ppm fast"
    )
    assert report["offset_s"] == -0.002 and report["state"] == "REPORTED_SYNC"

    def fail(*args, **kwargs):
        raise FileNotFoundError()

    monkeypatch.setattr(subprocess, "run", fail)
    evidence = ClockEvidence.model_validate(observe("test", str(uuid4()), "ptp"))
    assert evidence.uncertainty_s is None and evidence.state == "UNAVAILABLE"


@pytest.mark.parametrize(
    ("kind", "topic", "fields", "expected"),
    [
        ("ulog", "vehicle_global_position/0", {"lat": 2, "lon": 3, "alt": 40}, None),
        ("dataflash", "GPS", {"Status": 3, "Lat": 2, "Lng": 3, "Alt": 40, "Spd": 0}, True),
        ("tlog", "GLOBAL_POSITION_INT", {"lat": 20000000, "lon": 30000000, "alt": 40000}, None),
    ],
)
def test_topic_projection_keeps_clocks_and_no_guessed_fix(kind, topic, fields, expected):
    extra = {"ulog": "vehicle_status/0", "dataflash": "MODE", "tlog": "SYSTEM_TIME"}[kind]
    report = {
        "log_id": str(uuid4()),
        "file_hash": "1" * 64,
        "experiment_id": "run",
        "source_id": "test",
        "format": kind,
        "vehicle_id": "v1",
        "timestamp_basis": "flight_boot",
        "points": [
            {"topic": topic, "seconds": 3, "fields": fields},
            {
                "topic": extra,
                "seconds": 4,
                "fields": {"time_boot_ms": 42, "time_unix_usec": 1700000000000000},
            },
            {"topic": extra, "seconds": 6, "fields": {"time_boot_ms": 1}},
        ],
    }
    assert (extra, 1) in topic_groups(report)
    geo = from_log(report, uuid4(), topic)
    assert geo.observations[0].valid is expected and geo.observations[0].altitude_m == 40
    other = from_log(report, uuid4(), extra)
    assert len(other.observations) == 1 and other.observations[0].time_boot_ms == 42
    assert other.observations[0].lat is None and other.observations[0].t == 4
    assert from_log(report, uuid4(), extra, 1).observations[0].event == "CLOCK_CHANGE"


@pytest.mark.paced
def test_recorder_seal_and_provenance(tmp_path):
    root = tmp_path / "archive"
    settings = config()
    cmd = [sys.executable, "scripts/ground_recorder.py", str(root)]
    subprocess.run([*cmd, "create", settings["experiment"], "test"], check=True)
    subprocess.run([*cmd, "start", "--seconds", "1", "--interval", "0.2"], check=True)
    source = tmp_path / "camera.webm"
    source.write_bytes(b"synthetic media file")
    recorder.attach(root, "camera.webm", source)
    with pytest.raises(ValueError):
        recorder.attach(root, "../leak", source)
    recorder.seal(root)
    archive = tmp_path / "bundle.zip"
    recorder.bundle(root, archive)
    assert recorder.verify_zip(archive)["camera.webm"] == sha256(source.read_bytes()).hexdigest()
    out = tmp_path / "review"
    index = convert["segments"](root, settings, "recorder", out)
    doc = GroundRun.model_validate_json((out / index[0]["file"]).read_bytes())
    assert doc.observations[0].clock and doc.observations[0].disk_free_bytes
    assert doc.evidence_files["camera.webm"] == recorder.digest(source)
    center = tmp_path / "center"
    ground.save(center, (out / index[0]["file"]).read_bytes())
    meta, analysis, digest, _ = ground.read(center, doc.session)
    files = export_files(meta, analysis, digest)
    clocks = json.loads(files["clock-evidence.json"])
    assert clocks[0]["clock"] == doc.observations[0].clock.model_dump(
        mode="json", exclude_none=True
    )
    assert clocks[0]["clock"]["boot_session"] == str(doc.boot_session)
    assert json.loads(files["source-index.json"])["evidence_files"] == doc.evidence_files
    with pytest.raises(ValueError):
        recorder.attach(root, "flight.bin", source)
    (root / "camera.webm").write_bytes(b"modified")
    with pytest.raises(ValueError):
        recorder.verify(root)


def test_archive_parts_and_exports(tmp_path):
    raw = tmp_path / "samples.jsonl"
    raw.write_text(
        "".join(
            json.dumps({"t": i, "ground_mps": i, "event": "ALERT" if i == 81 else None}) + "\n"
            for i in range(120)
        )
    )
    output = tmp_path / "parts"
    index = convert["segments"](raw, config() | {"basis": "simulation"}, "jsonl", output, limit=60)
    assert len(index) == 2 and index[-1]["part"] == 1
    runs = [GroundRun.model_validate_json((output / p["file"]).read_bytes()) for p in index]
    assert runs[0].series_id == runs[1].series_id and runs[0].session != runs[1].session
    result = analyze(runs[1])
    assert sum(result["stats"]["ground_mps"]["bins"]) == 60
    assert any("ALERT" in r["flags"] for r in overview(result["points"], 3))
    files = export_files(
        runs[1].model_dump(mode="json", exclude={"observations"}), result, "a" * 64
    )
    assert json.loads(files["source-index.json"])["part"] == 1
    assert b"'=value" in table([{"name": "=value", "n": -3}]) and b"'-3" not in table([{"n": -3}])


def test_reject_invalid_archives(tmp_path):
    for i, name in enumerate(["../events.jsonl", "secret", "/file", "events.jsonl"]):
        path = tmp_path / str(i)
        with zipfile.ZipFile(
            path, "w", compression=zipfile.ZIP_DEFLATED if i == 3 else zipfile.ZIP_STORED
        ) as z:
            z.writestr(name, "x")
            z.writestr("manifest.json", "{}")
        with pytest.raises(ValueError):
            recorder.verify_zip(path)


def test_distinct_signals_and_dop_sampling(tmp_path):
    data = tmp_path / "satellites.nmea"
    data.write_bytes(
        nmea("GAGSV,1,1,02,01,45,180,32,02,40,200,,7")
        + nmea("GAGSV,1,1,01,02,35,201,42,1")
        + nmea(",".join(["GLGSA", "A", "3", "01", "02"] + [""] * 10 + ["1", "0.8", "1.3"]))
    )
    out = tmp_path / "parts"
    index = convert["segments"](data, config(), "nmea", out)
    runs = [GroundRun.model_validate_json((out / e["file"]).read_bytes()) for e in index]
    assert len(runs) == 3 and all(doc.basis == "unknown" for doc in runs)
    assert analyze(runs[2])["stats"]["hdop"]["count"] == 1
    assert runs[0].observations[0].azimuth_deg == 180
    assert runs[0].observations[0].signal_id != runs[1].observations[0].signal_id


@pytest.mark.paced
def test_shutdown_recovery_preserves_partial_recording(tmp_path):
    import time

    folder = tmp_path / "interrupted"
    recorder.create(folder, uuid4(), "test")
    cmd = [sys.executable, "scripts/ground_recorder.py", str(folder)]
    with subprocess.Popen([*cmd, "start", "--seconds", "30"]) as process:
        try:
            for _ in range(100):
                if (folder / "recording").exists():
                    break
                time.sleep(0.05)
            assert (folder / "recording").exists()
            time.sleep(0.15)
        finally:
            process.kill()
    report = json.loads(subprocess.check_output([*cmd, "check"]))["result"]
    assert report["journal_ok"] and report["unclean_exit"]
    recorder.seal(folder)
    assert recorder.verify(folder)
    events = [json.loads(line) for line in (folder / "events.jsonl").read_text().splitlines()]
    assert events[0]["kind"] == "start" and events[-1]["kind"] == "unclean_exit"


def test_review_rejects_low_confidence_overlay():
    from ofn_center.flight_replay import build, row, track
    from ofn_mavlink.alignment import Anchor

    master = {"log_id": "a", "timestamp_basis": "simulation", "time_limit_s": 0.1}
    second = track("b", "ground", "clock", "flight_boot", "REPLAY", [row("gps", {}, 1)])
    anchor = Anchor(
        source_log_id="b",
        target_log_id="a",
        source_basis="flight_boot",
        target_basis="simulation",
        source_seconds=1,
        target_seconds=3,
        uncertainty_seconds=0.2,
        valid_radius_seconds=1,
        provenance="fixture",
    )
    result = build(master, [second], [anchor])["tracks"][0]
    assert result["low_confidence"] and result["rows"][0]["timeline_s"] is None
    assert result["uncertainty_s"] == 0.2
    master["time_limit_s"] = 0.3
    assert build(master, [second], [anchor])["tracks"][0]["rows"][0]["timeline_s"] == 3

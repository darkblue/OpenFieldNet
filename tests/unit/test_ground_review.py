import csv
import io
import json
import runpy
import zipfile
from hashlib import sha256
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from ofn_center.ground import parse_plan
from ofn_center.ground_analysis import analyze, statistics
from ofn_center.ground_export import export_files, packed, summary_rows, table
from ofn_protocol.ground import GroundRun
from pydantic import ValidationError


def example(which="a"):
    return GroundRun.model_validate_json(
        Path(f"fixtures/flight-review/ground-{which}.json").read_bytes()
    )


def test_missing_and_conflicting_measurements():
    run = example()
    assert statistics([0, None, 4, 2, 2]) == pytest.approx(
        {
            "count": 4,
            "valid_ratio": 0.8,
            "missing_ratio": 0.2,
            "mean": 2,
            "median": 2,
            "minimum": 0,
            "maximum": 4,
            "p5": 0,
            "p95": 4,
            "stddev": 2**0.5,
        }
    )
    assert statistics(["3D", "3D", "NONE"])["categories"] == {"3D": 2, "NONE": 1}
    raw = run.model_dump()
    for patch in (
        {"lat": 91},
        {"valid": True, "fix": "NONE"},
        {"ground_mps": -1},
        {"note": "=formula()"},
        {"network_rssi": 1e300},
    ):
        with pytest.raises(ValidationError):
            GroundRun.model_validate(raw | {"observations": [raw["observations"][0] | patch]})
    with pytest.raises(ValidationError):
        GroundRun.model_validate(raw | {"kind": "GROUND_MOBILE_OBSERVATION"})
    with pytest.raises(ValidationError):
        GroundRun.model_validate(raw | {"basis": "utc", "observations": [{"t": 1e12}]})


def test_no_jump_is_counted_or_exported():
    raw = example().model_dump()
    sample = {"valid": True, "lon": 0, "lat": 0, "ground_mps": 0, "air_mps": 4, "altitude_m": 60}
    run = GroundRun.model_validate(
        raw
        | {
            "altitude_reference": "AGL",
            "observations": [
                sample | {"t": 0},
                sample | {"t": 1},
                {"t": 2, "valid": False},
                sample | {"t": 3, "lon": 1},
                sample | {"t": 4, "lon": 2, "event": "RESTART"},
                sample | {"t": 20, "lon": 3},
            ],
        }
    )
    report = analyze(run)
    assert report["distance_m"] == 0 and report["stopped_s"] == 1
    assert report["stats"]["ground_mps"]["mean"] == 0 and report["stats"]["air_mps"]["mean"] == 4
    assert "GAP" in report["points"][-1]["flags"]
    files = export_files(run.model_dump(mode="json", exclude={"observations"}), report, "0" * 64)
    gpx = ET.fromstring(files["trajectory.gpx"])
    assert len(gpx.findall(".//{*}trkseg")) == 4
    assert not gpx.findall(".//{*}ele") and not gpx.findall(".//{*}time")
    features = json.loads(files["trajectory.geojson"])["features"]
    assert sum(f["geometry"] is None for f in features) == 1
    assert len([f for f in features if (f["geometry"] or {}).get("type") == "LineString"]) == 1


def test_evidence_manifest_and_stream_separation():
    rows = []
    for name in ("a", "b"):
        run = example(name)
        meta = run.model_dump(mode="json", exclude={"observations"})
        digest = sha256(run.model_dump_json().encode()).hexdigest()
        data = analyze(run)
        files = export_files(meta, data, digest)
        rows.extend(summary_rows(meta, data))
        for ext in ("geojson", "kml", "gpx"):
            blob = files["trajectory." + ext]
            assert b"rssi" not in blob and b"cn0" not in blob
        assert ET.fromstring(files["trajectory.kml"]).tag.endswith("}kml")
        assert (
            zipfile.ZipFile(io.BytesIO(files["trajectory.kmz"])).read("doc.kml")
            == files["trajectory.kml"]
        )
        assert json.loads(files["statistics.json"])["samples"] == len(run.observations)
        assert b"receiver_rssi" not in files["communication-statistics.csv"]
        assert b"network_rssi" not in files["receiver-diagnostics.csv"]
        assert json.loads(files["manifest.json"])["original_sha256"] == digest
        archive = zipfile.ZipFile(io.BytesIO(packed(files)))
        for line in archive.read("SHA256SUMS").decode().splitlines():
            checksum, filename = line.split("  ")
            assert sha256(archive.read(filename)).hexdigest() == checksum
    summary = list(csv.DictReader(io.StringIO(table(rows).decode("utf-8-sig"))))
    group = [r for r in summary if r["metric"] == "receiver_rssi"]
    assert len(group) == 2 and group[0]["receiver_id"] != group[1]["receiver_id"]
    assert group[0]["session"] != group[1]["session"]


def test_plan_reference_frames_only():
    simple = {"frame": 0, "command": 16, "params": [None, 0, 0, 0, 3, 4, 5]}
    plan = parse_plan(
        json.dumps(
            {
                "fileType": "Plan",
                "mission": {"items": [simple, simple | {"frame": 9}, simple | {"command": 999}]},
            }
        ).encode()
    )
    assert plan["references"][0]["position"]["lat"] == 3
    assert [p["position"] for p in plan["references"][1:]] == [None, None]
    assert plan["mode"] == "REPLAY"
    with pytest.raises(ValueError):
        parse_plan(b"QGC WPL 110\n1 2")


def test_gga_evidence_keeps_raw_clock_and_never_infers_error():
    convert = runpy.run_path("scripts/ground_import.py")["convert"]
    raw = b"$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47\n"
    setup = {
        "schema_version": 1,
        "experiment": str(example().experiment),
        "kind": "RECORDED_DATA",
        "hardware": "fixture",
        "environment": "mock",
        "gap_s": 2,
    }
    run = convert(raw, setup, "gga")
    obs = run.observations[0]
    assert obs.timestamp == "123519" and obs.t == 45319 and run.basis == "utc_time_of_day"
    assert obs.satellites_used == 8 and obs.hdop == 0.9 and obs.accuracy_m is None
    assert run.log_sha256 == sha256(raw).hexdigest()
    with pytest.raises(ValueError):
        convert(raw.replace(b"47\n", b"FF\n"), setup, "gga")

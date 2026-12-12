import json
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from ofn_center import ingest
from ofn_center.api import create_app
from ofn_center.flight_replay import build, log_track, row, track
from ofn_center.store import Store, metadata
from ofn_mavlink.alignment import Anchor
from ofn_simulator.lab import Lab


@pytest.fixture
def workbench(tmp_path, monkeypatch):
    url = "sqlite:///" + str(tmp_path / "center.db")
    metadata.create_all(Store(url).engine)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("OFN_VIEWER_TOKEN", "isolated-fixture-viewer")
    monkeypatch.setenv("OFN_OPERATOR_TOKEN", "isolated-fixture-operator")
    monkeypatch.setenv("OFN_REVIEW_DIR", str(tmp_path / "review"))
    monkeypatch.setenv("OFN_LAB_SCENARIO", "configs/scenarios/intermittent-link.json")
    monkeypatch.setenv("OFN_LAB_BIND", "127.0.0.1")
    monkeypatch.setenv("OFN_LAB_PORT", "0")
    monkeypatch.setenv("OFN_SIM_STATE", str(tmp_path))
    monkeypatch.setattr(ingest, "MqttTransport", lambda _: Mock())
    with Lab() as lab:

        def call(_, action, body=None):
            if action.startswith("experiments/"):
                from uuid import UUID

                return lab.archive.load(UUID(action.removeprefix("experiments/")))
            return lab.dispatch(action, body)

        monkeypatch.setattr("urllib.request.OpenerDirector.open", proxy(lab, call))
        with TestClient(create_app()) as http:
            yield http, lab


def proxy(lab, call):
    from contextlib import nullcontext
    from io import StringIO
    from urllib.error import HTTPError
    from urllib.parse import urlsplit

    def serve(_, request, **kwargs):
        path = urlsplit(request.full_url).path.lstrip("/")
        assert lab.saved["scope"] == "SIMULATION"
        if request.data:
            try:
                response = call(None, path, json.loads(request.data))
            except (ValueError, KeyError, TypeError) as err:
                raise HTTPError(request.full_url, 422, str(err), {}, None) from err
            return nullcontext(StringIO(json.dumps(response)))
        return nullcontext(StringIO(json.dumps(call(None, path))))

    return serve


def test_flight_viewer_permissions_history_and_media(workbench):
    http, _ = workbench
    base = "/api/v1/review"
    path = base + "/recordings/synthetic-flight-demo/content"
    assert http.get(path).status_code == 401
    assert http.post(base + "/flight", json={"source": "synthetic-flight-demo"}).status_code == 401
    assert http.post("/api/v1/session", json={"token": "isolated-fixture-viewer"}).is_success
    before = http.get("/api/v1/state").json()["devices"]
    demo = http.post(base + "/flight", json={"source": "synthetic-flight-demo"}).json()
    assert demo["mode"] == "REPLAY" and (demo["start_s"], demo["end_s"]) == (0, 8)
    assert {item["kind"] for item in demo["tracks"]} >= {"station", "topology", "telemetry"}
    piece = http.get(path, headers={"Range": "bytes=0-127"})
    assert piece.status_code == 206 and len(piece.content) == 128
    media = http.get(path)
    assert media.headers["Content-Type"] == "video/webm"
    assert sha256(media.content).hexdigest() == demo["recording"]["sha256"]
    new = base + "/recordings/webm"
    params = {
        "source": "synthetic replay",
        "experiment": "e-1",
        "device": "sim-01",
        "duration_s": 8,
        "width": 512,
        "height": 288,
    }
    assert http.post(new, params=params, content=media.content).status_code == 403
    assert http.post("/api/v1/session", json={"token": "isolated-fixture-operator"}).is_success
    assert http.post(new, params=params, content=b"not video").status_code == 422
    upload = http.post(new, params=params, content=media.content)
    assert upload.status_code == 201, upload.text
    assert upload.json()["sha256"] == demo["recording"]["sha256"]
    missing = base + f"/recordings/{uuid4()}/content"
    assert http.get(missing).status_code == 404
    assert http.get("/api/v1/state").json()["devices"] == before


def test_manual_input_is_experiment_only_and_replay_is_readonly(workbench, monkeypatch):
    http, lab = workbench
    monkeypatch.setenv("OFN_LAB_URL", "http://lab.invalid")
    lab.dispatch("start", {})
    input_path = "/api/v1/lab/controller-input"
    now = datetime.now(UTC)
    sample = {
        "request_id": str(uuid4()),
        "experiment_id": lab.saved["experiment_id"],
        "device_id": "sim-01",
        "controller": "test pad",
        "source": "mock",
        "axes": [0.4, -0.2],
        "buttons": [True],
        "observed_at": now.isoformat(),
        "expires_at": (now + timedelta(seconds=5)).isoformat(),
    }
    assert http.post("/api/v1/session", json={"token": "isolated-fixture-viewer"}).is_success
    assert http.post(input_path, json=sample).status_code == 403
    assert http.post("/api/v1/session", json={"token": "isolated-fixture-operator"}).is_success
    before = http.get("/api/v1/state").json()["devices"]
    assert http.post(input_path, json=sample | {"source": "recorded"}).status_code == 422
    assert http.post(input_path, json=sample | {"device_id": "real-aircraft"}).status_code == 422
    assert http.post(input_path, json=sample | {"expires_at": now.isoformat()}).status_code == 422
    assert lab.controller.clock_s == 0
    accepted = http.post(input_path, json=sample)
    assert accepted.is_success, accepted.text
    assert accepted.json()["feedback"]["time_s"] == 0.25
    assert http.post(input_path, json=sample).json() == accepted.json()
    assert lab.controller.clock_s == 0.25
    result = http.post(
        "/api/v1/review/flight", json={"source": "experiment:" + sample["experiment_id"]}
    ).json()
    inputs = next(source for source in result["tracks"] if source["kind"] == "operation")
    assert inputs["rows"][0]["timeline_s"] == 0.25
    assert inputs["rows"][0]["fields"]["actor"] == "demo-operator"
    assert http.get("/api/v1/state").json()["devices"] == before
    assert lab.controller.clock_s == 0.25


def test_legacy_format_playback_and_anchor_limit():
    master = {"log_id": "primary", "timestamp_basis": "simulation"}
    work = track(
        "reference",
        "truth",
        "Reference",
        "simulation",
        "fixture",
        [row("truth", {}, 10), row("truth", {}, 20)],
        local=True,
    )
    frames = {
        "ulog": ("vehicle_global_position/0", {"lat": 1, "lon": 2, "alt": 3}),
        "dataflash": ("GPS", {"Status": 3, "Lat": 1, "Lng": 2, "Alt": 3}),
        "tlog": ("GLOBAL_POSITION_INT", {"lat": 10000000, "lon": 20000000, "alt": 3000}),
    }
    candidates = []
    anchors = []
    for index, (kind, (topic, fields)) in enumerate(frames.items()):
        basis = "receiver_utc_unverified" if kind == "tlog" else "flight_boot"
        report = {
            "log_id": kind,
            "format": kind,
            "source_id": "sample",
            "timestamp_basis": basis,
            "data_provenance": "fixture",
            "points": [
                {"topic": topic, "fields": fields, "seconds": 100},
                {"topic": topic, "fields": fields, "seconds": 110},
                {"topic": topic, "fields": fields, "seconds": None},
            ],
        }
        candidate = log_track(report, False)
        anchor = Anchor(
            source_log_id=kind,
            target_log_id="primary",
            source_basis=basis,
            target_basis="simulation",
            source_seconds=100,
            target_seconds=8 + index,
            uncertainty_seconds=0.05,
            valid_radius_seconds=2,
            provenance="test pulse",
        )
        result = build(master, [work, candidate], [anchor])["tracks"][1]
        assert result["alignment"] == "anchored"
        assert result["uncertainty_s"] == 0.05
        assert [item["timeline_s"] for item in result["rows"]] == [8 + index, None, None]
        assert result["aligned_start_s"] == result["aligned_end_s"] == 8 + index
        assert result["rows"][0]["pose"]["position"]["alt_m"] == 3
        assert build(master, [candidate], [])["start_s"] is None
        candidates.append(candidate)
        anchors.append(anchor)

    combined = build(master, [work, *candidates], anchors)
    assert (combined["start_s"], combined["reference_start_s"], combined["end_s"]) == (8, 10, 20)
    assert [item["alignment"] for item in combined["tracks"]] == ["reference", *["anchored"] * 3]


def test_bounded_log_query_and_unknown_time(workbench):
    http, _ = workbench
    base = "/api/v1/review"
    http.post("/api/v1/session", json={"token": "isolated-fixture-operator"})
    params = {"experiment": "synthetic", "vehicle": "sim-01", "source": "unclocked"}
    payload = json.dumps([{"topic": "test", "data": i} for i in range(4)])
    report = http.post(base + "/logs/event", params=params, content=payload).json()
    page = http.get(base + "/logs/" + report["log_id"], params={"limit": 2, "offset": 2}).json()
    assert page["point_count"] == 4 and page["next_offset"] is None
    assert [item["fields"]["data"] for item in page["points"]] == [2, 3]
    response = http.post(base + "/flight", json={"source": report["log_id"]}).json()
    assert response["start_s"] is None
    assert response["tracks"][0]["rows"][0]["original_seconds"] is None
    from ofn_center.review import MAX_BYTES

    assert (
        http.post(base + "/logs/event", params=params, content=b"x" * (MAX_BYTES + 1)).status_code
        == 413
    )


def test_import_original_sih_frames_with_synthetic_receiver_clock(workbench):
    http, _ = workbench
    http.post("/api/v1/session", json={"token": "isolated-fixture-operator"})
    params = {"experiment": "PX4 SIH fixture", "vehicle": "sim-01", "source": "reclocked capture"}
    fixture = Path("fixtures/flight-review/px4-reclocked.tlog").read_bytes()
    response = http.post("/api/v1/review/logs/tlog", params=params, content=fixture)
    assert response.status_code == 201, response.text
    log = response.json()
    assert log["parsing_status"] == "parsed"
    reply = http.post("/api/v1/review/flight", json={"source": log["log_id"]}).json()
    track = reply["tracks"][0]
    assert reply["mode"] == "REPLAY" and track["basis"] == "receiver_utc_unverified"
    key = log["log_id"]
    url = "/api/v1/review/ground"
    assert http.post(url + "/logs/" + key).is_success
    converted = http.get(url + "/" + key).json()
    assert converted["meta"]["log_sha256"] == sha256(fixture).hexdigest()
    assert converted["samples"] == 4 and converted["points"][0]["satellites_visible"] == 10
    assert (
        converted["points"][0]["hdop"] == 0.7
        and converted["points"][0]["horizontal_accuracy_m"] == 0.9
    )
    assert track["source_count"] == 60
    assert any(item["pose"].get("roll_deg") is not None for item in track["rows"])


def test_analog_controller_evidence_is_optional_validated_and_read_only(workbench, monkeypatch):
    http, lab = workbench
    monkeypatch.setenv("OFN_LAB_URL", "http://lab.invalid")
    lab.dispatch("start", {})
    assert http.post("/api/v1/session", json={"token": "isolated-fixture-operator"}).is_success
    previous_live = http.get("/api/v1/state").json()["devices"]
    path = "/api/v1/lab/controller-input"
    now = datetime.now(UTC)
    sample = {
        "request_id": str(uuid4()),
        "experiment_id": lab.saved["experiment_id"],
        "device_id": "sim-01",
        "controller": "Generic browser controller",
        "source": "gamepad",
        "axes": [0.19],
        "buttons": [False, True],
        "input": {
            "connection_id": str(uuid4()),
            "mapping": "generic",
            "button_values": [0.38, 0.88],
            "calibration": {
                "deadzone": 0.08,
                "axes": [{"center": 0.01, "minimum": -0.92, "maximum": 0.89}],
            },
        },
        "observed_at": now.isoformat(),
        "expires_at": (now + timedelta(seconds=10)).isoformat(),
    }
    evidence = sample["input"]
    for invalid in [
        evidence | {"button_values": [0.38]},
        evidence | {"button_values": [-0.38, 0.88]},
        evidence | {"mapping": "unsupported"},
        evidence | {"calibration": {"deadzone": 0.08, "axes": []}},
        evidence
        | {
            "calibration": {
                "deadzone": 0.08,
                "axes": [{"center": 0.99, "minimum": -0.92, "maximum": 0.89}],
            },
        },
    ]:
        assert http.post(path, json=sample | {"input": invalid}).status_code == 422
    assert lab.controller.clock_s == 0
    accepted = http.post(path, json=sample)
    assert accepted.is_success, accepted.text
    assert accepted.json()["input"] == evidence
    assert http.post(path, json=sample).json() == accepted.json()
    modified = http.post(path, json=sample | {"input": evidence | {"button_values": [0.4, 0.88]}})
    assert modified.status_code == 422
    assert lab.controller.clock_s == 0.25
    archive = http.post(
        "/api/v1/review/flight", json={"source": "experiment:" + sample["experiment_id"]}
    ).json()
    inputs = next(track for track in archive["tracks"] if track["key"] == "experiment-input")
    observation = inputs["rows"][0]
    assert observation["fields"]["input"] == evidence
    assert observation["original_at"] == accepted.json()["observed_at"]
    assert observation["timeline_s"] == 0.25
    assert http.get("/api/v1/state").json()["devices"] == previous_live


def test_communication_report_is_authenticated_and_replay_is_read_only(workbench):
    http, lab = workbench
    report_url = "/api/v1/review/communication"
    flight = "/api/v1/review/flight"
    assert http.get(report_url).status_code == 401
    assert http.post(flight, json={"source": "comm:multipath"}).status_code == 401
    assert http.post("/api/v1/session", json={"token": "isolated-fixture-viewer"}).is_success
    report = http.get(report_url).json()
    assert report["scope"] == "SYNTHETIC_SOFTWARE_ONLY"
    clock = lab.controller.clock_s
    live = http.get("/api/v1/state").json()["devices"]
    first = http.post(flight, json={"source": "comm:multipath"}).json()
    second = http.post(flight, json={"source": "comm:multipath"}).json()
    assert first == second and first["mode"] == "REPLAY"
    assert {"station-receptions", "counter-receipt", "counter-transaction"} <= {
        item["key"] for item in first["tracks"]
    }
    unknown = http.post(flight, json={"source": "comm:unknown-clock"}).json()["tracks"]
    unrelated = next(item for item in unknown if item["key"] == "unrelated-source-clock")
    assert unrelated["alignment"] == "unrelated"
    assert all(row["timeline_s"] is None for row in unrelated["rows"])
    assert http.post(flight, json={"source": "comm:unknown"}).status_code == 404
    assert http.post(report_url, json=first).status_code == 405
    assert http.get("/api/v1/state").json()["devices"] == live
    assert lab.controller.clock_s == clock


def test_ground_review_is_offline_and_requires_operator(workbench):
    http, _ = workbench
    url = "/api/v1/review/ground"
    assert http.get(url).status_code == 401
    http.post("/api/v1/session", json={"token": "isolated-fixture-viewer"})
    assert http.post(url + "/examples").status_code == 403
    http.post("/api/v1/session", json={"token": "isolated-fixture-operator"})
    before = http.get("/api/v1/state").json()["devices"]
    sessions = http.post(url + "/examples").json()
    assert len(sessions) == 2 and all(not s["duplicate"] for s in sessions)
    assert all(s["duplicate"] for s in http.post(url + "/examples").json())
    key = sessions[0]["session"]
    source = "ground:" + key
    result = http.post("/api/v1/review/flight", json={"source": source}).json()
    assert result["mode"] == "REPLAY" and result["end_s"] == 80
    assert result["tracks"][0]["rows"][31]["fields"]["valid"] is False
    path = url + "/" + key
    assert http.get(path + "/export/mission.plan").status_code == 404
    assert http.get(path + "/export/coverage.geojson").status_code == 404
    assert http.get(path + "/export/experiment.json?start=1000").status_code == 422
    wpl = b"QGC WPL 110\n0 1 3 16 0 0 0 0 1 2 3 1\n"
    assert http.post(path + "/plan", content=wpl).json()["sha256"] == sha256(wpl).hexdigest()
    assert http.post(path + "/plan", content=wpl + b"\n").status_code == 409
    assert (
        http.get(path).json()["plan"]["references"][0]["position"]["altitude_datum"] == "RELATIVE"
    )
    assert http.get("/api/v1/state").json()["devices"] == before


def test_ground_unknown_clock_and_indexed_page(workbench):
    http, _ = workbench
    http.post("/api/v1/session", json={"token": "isolated-fixture-operator"})
    url = "/api/v1/review/ground"
    doc = json.loads(Path("fixtures/flight-review/ground-a.json").read_bytes())
    doc.update(
        basis="unknown",
        observations=[{"t": i, "valid": True, "lon": 0, "lat": 0} for i in range(2100)],
    )
    doc["observations"][1101] = {"t": 1101, "event": "ALERT", "valid": False}
    assert http.post(url, json=doc).is_success
    path = url + "/" + doc["session"]
    data = http.get(path).json()
    points = data["points"]
    assert data["samples"] == 2100 and len(points) < 500
    assert {1100, 1101, 1102} <= {p["i"] for p in points}
    page = http.get(path + "/samples?start=1100&offset=1&limit=2").json()
    assert [row["t"] for row in page["rows"]] == [1101, 1102]
    assert http.get(path + "/samples?limit=501").status_code == 422
    result = http.post("/api/v1/review/flight", json={"source": "ground:" + doc["session"]}).json()
    assert result["start_s"] is None and result["tracks"][0]["alignment"] == "unrelated"
    doc["source"] = "different"
    assert http.post(url, json=doc).status_code == 409
    assert http.post(url, json=doc | {"private_key": "secret"}).status_code == 422
    assert http.post(url, json=doc | {"observations": [{"t": 2}, {"t": 1}]}).status_code == 422

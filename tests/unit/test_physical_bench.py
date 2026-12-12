import json
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from ofn_center.flight_replay import build
from ofn_center.physical_bench import routes, tracks
from ofn_protocol.bench import BenchReport


def make_report(experiment, session, role, bits):
    return {
        "schema_version": 1,
        "experiment": str(experiment),
        "node": role,
        "node_session": str(uuid4()),
        "role": role,
        "transport": "mqtt",
        "source_session": str(session),
        "status": "OBSERVED",
        "source": "SYNTHETIC_SOFTWARE_ONLY",
        "payload": "synthetic-temperature",
        "clock_quality": "UNVERIFIED_ACROSS_NODES",
        "device_model": "UNKNOWN",
        "system_version": "Linux",
        "interface": "eth0",
        "build": {
            "git_commit": "1" * 40,
            "manifest_sha256": "1" * 64,
            "build_id": "test",
            "architecture": "x86_64",
            "python": "3.12.0",
            "software_version": "0.1.0",
            "signature": "UNSIGNED",
        },
        "started_at": "2026-12-11T00:00:00Z",
        "ended_at": "2026-12-11T00:00:01Z",
        "seconds": 1,
        "sequence_map": f"{bits:02x}" + "00" * 7499,
        "connection_events": [{"at": "2026-12-11T00:00:00Z", "ready": True}],
        "metrics": (
            {"offered": 3, "accepted_by_adapter": bits.bit_count()}
            if role == "publisher"
            else {
                "received": bits.bit_count() + 1,
                "duplicate": 1,
                "reordered": 0,
                "sqlite_integrity": True,
            }
        ),
    }


def test_report_preserves_sha256_git_object_id():
    report = make_report(uuid4(), uuid4(), "publisher", 0b011)
    commit = "0123456789abcdef" * 4
    report["build"]["git_commit"] = commit
    assert BenchReport.model_validate(report).build.git_commit == commit


def test_immutable_import_identity_correlation_and_replay(tmp_path):
    app = FastAPI()

    def operator(request: Request):
        if request.headers.get("x-test-role") != "operator":
            raise HTTPException(403)

    app.include_router(routes(lambda request: None, operator, lambda: tmp_path))
    client = TestClient(app)
    route = "/physical-bench"
    operator_header = {"x-test-role": "operator"}
    experiment, session = uuid4(), uuid4()
    publisher = make_report(experiment, session, "publisher", 0b011)
    receiver_a = make_report(experiment, session, "receiver-a", 0b110)
    receiver_b = make_report(experiment, session, "receiver-b", 0b011)
    assert client.post(route, json=publisher).status_code == 403
    assert client.post(route, content=b" " * 65537, headers=operator_header).status_code == 413
    assert client.post(route, json=publisher, headers=operator_header).status_code == 201
    repeated = client.post(route, json=publisher, headers=operator_header)
    assert repeated.json()["duplicate"] is True
    assert (
        client.post(route, json=publisher | {"seconds": 2}, headers=operator_header).status_code
        == 409
    )
    invalid = receiver_a | {"source": "PHYSICAL_LAN_SYNTHETIC_PAYLOAD"}
    assert client.post(route, json=invalid, headers=operator_header).status_code == 422
    receiver_a["metrics"]["sqlite_integrity"] = False
    assert client.post(route, json=receiver_a, headers=operator_header).status_code == 201
    assert client.post(route, json=receiver_b, headers=operator_header).status_code == 201
    catalogue = client.get(route).json()
    assert catalogue["experiments"] == [str(experiment)]
    assert catalogue["entries"] == [
        {
            "experiment": str(experiment),
            "transport": "mqtt",
            "source": "SYNTHETIC_SOFTWARE_ONLY",
        }
    ]
    evidence = client.get(f"{route}/{experiment}").json()
    assert evidence["mode"] == "REPLAY"
    assert evidence["correlation"]["status"] == "UNKNOWN"
    assert evidence["correlation"]["comparisons"][0]["accepted_absent_from_ledger"] is None
    assert evidence["correlation"]["comparisons"][1]["accepted_absent_from_ledger"] == 0
    assert evidence["correlation"]["network_loss_rate"] is None
    assert all("sequence_map" not in record for record in evidence["reports"])
    replay = build(
        {"log_id": str(experiment), "timestamp_basis": "simulation"},
        tracks(tmp_path, experiment),
        [],
    )
    assert len(replay["tracks"]) == 3
    assert all(track["alignment"] == "unrelated" for track in replay["tracks"])
    assert all(
        sample["timeline_s"] is None for track in replay["tracks"] for sample in track["rows"]
    )


def test_sequence_correlation_keeps_original_counts(tmp_path):
    app = FastAPI()
    app.include_router(routes(lambda req: None, lambda req: None, lambda: tmp_path))
    client = TestClient(app)
    experiment, session = uuid4(), uuid4()
    for role, bits in (("publisher", 0b011), ("receiver-a", 0b110), ("receiver-b", 0b011)):
        report = make_report(experiment, session, role, bits)
        assert client.post("/physical-bench", content=json.dumps(report)).status_code == 201
    detail = client.get(f"/physical-bench/{experiment}").json()
    assert detail["correlation"]["status"] == "CORRELATED_LEDGER"
    first = detail["correlation"]["comparisons"][0]
    assert first["accepted_absent_from_ledger"] == 1
    assert first["persisted_outside_accepted"] == 1


def test_ground_conversion_keeps_bench_provenance():
    import runpy

    convert = runpy.run_path("scripts/ground_import.py")["convert"]
    doc = make_report(uuid4(), uuid4(), "receiver-a", 3)
    setup = {
        "schema_version": 1,
        "experiment": doc["experiment"],
        "kind": "STATIC_BENCH",
        "environment": "test",
        "gap_s": 2,
    }
    run = convert(json.dumps(doc).encode(), setup, "bench")
    assert str(run.session) == doc["node_session"] and run.kind == "SYNTHETIC_SOFTWARE_ONLY"
    assert run.observations[-1].received == 3 and run.observations[-1].duplicates == 1
    assert run.observations[-1].rtt_ms is None and not run.observations[-1].valid

import json
from hashlib import sha256
from unittest.mock import Mock

from fastapi.testclient import TestClient
from ofn_center import ingest
from ofn_center.api import create_app
from ofn_center.store import Store, metadata
from ofn_mavlink.registration import model_direction_enu
from pytest import approx


def test_review_access_integrity_and_no_live_projection(tmp_path, monkeypatch):
    url = "sqlite:///" + str(tmp_path / "center.db")
    metadata.create_all(Store(url).engine)
    viewer = "test-only-viewer-credential"
    operator = "test-only-operator-credential"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("OFN_VIEWER_TOKEN", viewer)
    monkeypatch.setenv("OFN_OPERATOR_TOKEN", operator)
    monkeypatch.setenv("OFN_REVIEW_DIR", str(tmp_path / "archive"))
    monkeypatch.setattr(ingest, "MqttTransport", lambda _: Mock())
    body = json.dumps(
        [
            {"time_s": 3, "topic": "marker", "x": 7, "=column": "=FORMULA()"},
            {"time_s": 3, "topic": "marker", "x": 9},
            {"time_s": 8, "topic": "marker", "x": 10},
        ]
    ).encode()
    base = "/api/v1/review"
    source = base + "/logs/truth?experiment=e1&vehicle=sim-01&source=ground-truth"
    target = base + "/logs/video?experiment=e1&vehicle=sim-01&source=camera"
    with TestClient(create_app()) as http:
        assert http.get(base + "/logs").status_code == 401
        assert http.post("/api/v1/session", json={"token": viewer}).status_code == 200
        assert http.post(source, content=body).status_code == 403
        assert http.post("/api/v1/session", json={"token": operator}).json()["role"] == "operator"
        assert (
            http.post(
                source, content=body, headers={"Origin": "https://example.invalid"}
            ).status_code
            == 403
        )
        before = http.get("/api/v1/state").json()["devices"]
        left = http.post(source, content=body).json()
        right = http.post(target, content=b'[{"time_s": 30, "topic": "frame"}]').json()
        invalid = http.post(target, content=b"not a JSON log").json()
        assert invalid["parsing_status"] == "invalid"
        assert left["file_hash"] == sha256(body).hexdigest()
        folder = tmp_path / "archive" / left["log_id"]
        assert (folder / "original").read_bytes() == body
        review = base + "/logs/" + left["log_id"]
        points = http.get(review, params={"topic": "marker"}).json()["points"]
        assert [row["seconds"] for row in points] == [3, 3, 8]
        assert http.get(review, params={"near": 7, "limit": 1}).json()["points"][0]["seconds"] == 8
        csv = http.get(review + "/csv", params={"topic": "marker"}).text
        assert "'=FORMULA()" in csv and "'=column" in csv
        clocks = {"source": left["log_id"], "target": right["log_id"], "seconds": 3.25}
        assert http.post(base + "/align", json=clocks).json()["status"] == "unrelated"
        anchor = {
            "source_log_id": left["log_id"],
            "target_log_id": right["log_id"],
            "source_basis": "simulation",
            "target_basis": "presentation",
            "source_seconds": 3,
            "target_seconds": 30,
            "uncertainty_seconds": 0.02,
            "valid_radius_seconds": 1,
            "provenance": "synthetic marker",
        }
        result = http.post(base + "/align", json=clocks | {"anchor": anchor}).json()
        assert result["seconds"] == 30.25 and result["uncertainty_seconds"] == 0.02
        assert (
            http.post(base + "/align", json=clocks | {"seconds": 8, "anchor": anchor}).json()[
                "status"
            ]
            == "unrelated"
        )
        assert http.get("/api/v1/state").json()["devices"] == before


def test_known_model_pose():
    assert model_direction_enu((1, 0, 0), (0, 0, 0)) == approx((0, 1, 0))
    assert model_direction_enu((1, 0, 0), (0, 0, 90)) == approx((1, 0, 0))
    assert model_direction_enu((1, 0, 0), (0, 90, 0)) == approx((0, 0, 1))
    assert model_direction_enu((0, 1, 0), (0, 0, 0)) == approx((-1, 0, 0))

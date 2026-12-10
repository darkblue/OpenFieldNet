import csv
from datetime import timedelta
from pathlib import Path
from uuid import UUID

from ofn_protocol.integrity import assess
from ofn_simulator.experiments import ExperimentArchive, export_csv
from ofn_simulator.quality import CommunicationQuality, Delivery
from ofn_simulator.scenario import Scenario, SimulationController
from ofn_simulator.world import EPOCH, FRAME


def load(identifier):
    return Scenario.model_validate_json(
        Path(f"configs/scenarios/phase-03/{identifier}.json").read_text()
    )


def test_truth_isolated_from_sensor_packets_and_detector():
    scenario = load("S07")
    controller = SimulationController(scenario)
    original = controller.world.truth("aircraft-one", 3)
    packet = controller.world.telemetry("aircraft-one", 6)
    assert original.frame == FRAME
    assert packet["position"]["accuracy_m"] == 24
    assert not {"ground_truth", "health", "fault", "labels", "expected_anomaly"} & packet.keys()
    result = assess(
        packet | {"received_at": (EPOCH + timedelta(seconds=3)).isoformat()},
        None,
        EPOCH + timedelta(seconds=3),
        True,
    )
    assert result["state"] == "DEGRADED"


def test_clock_and_packet_metrics_count_original_sequences():
    quality = CommunicationQuality()
    quality.accept(Delivery(1, 1, 1.25, 10))
    quality.accept(Delivery(0, 0, 1.5, 15))
    quality.accept(Delivery(1, 1, 1.75, 10))
    view = quality.report(offered=3, duration=2, pending=1, outages=[])
    assert view["received_unique"] == 2 and view["received"] == 3
    assert view["duplicate_rate"] == round(1 / 3, 5)
    assert view["out_of_order_rate"] == 0.5
    assert view["goodput_bytes_per_s"] == 12.5
    assert view["aoi_s"] == 1
    assert view["delay_ms"] == {"p50": 750.0, "p95": 1500.0, "p99": 1500.0}
    assert view["rtt_ms"] is None
    assert CommunicationQuality().report(0, 0, 0, [])["aoi_s"] is None


def test_experiment_archive_and_csv_report_real_results(tmp_path):
    path = tmp_path / "experiments.db"
    archive = ExperimentArchive(path)
    controller = SimulationController(load("S01"))
    first = archive.create(controller)
    assert first["summary"]["offered"] == 0
    controller.start()
    controller.advance(12)
    identifier = UUID(first["experiment_id"])
    report = archive.save(controller, identifier, first["created_at"], first["environment"])
    assert report["navigation"]["aircraft-one"]["fp"] == 0
    assert report["summary"]["received_unique"] == 24
    assert ExperimentArchive(path).active() == report
    assert archive.list()[0]["experiment_id"] == str(identifier)
    rows = list(csv.DictReader(export_csv(report).splitlines()))
    assert rows[0]["received_unique"] == "24"
    clone = archive.create(SimulationController(Scenario.model_validate(report["config"])))
    assert clone["experiment_id"] != str(identifier)
    assert archive.load(identifier) == report


def test_normal_position_noise_is_not_an_alert_and_multi_station_conflicts_are():
    controller = SimulationController(load("S08"))
    controller.start()
    controller.advance(12)
    report = controller.report()
    assert report["navigation"]["aircraft-one"]["fp"] == 0
    assert report["navigation"]["aircraft-one"]["tp"] > 0
    rows = report["station_observations"]["aircraft-one"]
    assert {o["station_id"] for o in rows} == {"station-fixed-01", "station-mobile-01"}
    assert all(o["station_position"] != o["observed_position"] for o in rows)

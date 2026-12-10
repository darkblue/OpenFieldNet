"""Run and verify the twelve versioned simulation fixtures."""

import argparse
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ofn_center.terrain import DEMO_ROUTES, SyntheticTerrain, Waypoint, evaluate
from ofn_center.video import correlate
from ofn_simulator.experiments import metadata
from ofn_simulator.scenario import Scenario, SimulationController

FIXTURES = Path(__file__).resolve().parents[1] / "configs/scenarios/phase-03"


def run(scenario: Scenario) -> dict:
    controller = SimulationController(scenario)
    controller.start()
    controller.advance(scenario.duration_s)
    data = controller.report()
    key = "aircraft-one"
    quality = data["communication"][key]
    nav = data["navigation"][key]
    findings = {f["category"] for event in nav["events"] for f in event["assessment"]["findings"]}
    codes = {f["code"] for event in nav["events"] for f in event["assessment"]["findings"]}
    evidence = {}
    match scenario.scenario_id:
        case "S01":
            success = (
                quality["offered_original"] == quality["received_unique"]
                and nav["fp"] == 0
                and nav["tn"] > 0
            )
        case "S02":
            success = (
                quality["delay_ms"]["p95"] > 0
                and quality["jitter_mean_absolute_delay_change_ms"] > 0
            )
        case "S03":
            success = quality["duplicate_rate"] > 0 and quality["out_of_order_rate"] > 0
        case "S04" | "S05":
            station = data["communication"]["fixed-one"]
            resumed = all(
                x["first_delivery_after_resume_s"] is not None
                for x in quality["simulated_recovery"]
            )
            success = (
                quality["not_received_fraction"] > 0
                and resumed
                and (
                    station["not_received_fraction"] == 0
                    if scenario.scenario_id == "S04"
                    else station["not_received_fraction"] > 0
                )
            )
        case "S06":
            observations = data["station_observations"][key]
            evidence["station_ids"] = sorted({x["station_id"] for x in observations})
            evidence["observations"] = observations
            success = (
                len(evidence["station_ids"]) == 2
                and len({x["observation_id"] for x in observations}) == 2
            )
        case "S07":
            success = nav["tp"] > 0 and "receiver_fix_degraded" in codes
        case "S08":
            success = nav["tp"] > 0 and "independent_observation_conflict" in codes
        case "S09":
            now = datetime(2026, 1, 1, tzinfo=UTC)
            result = correlate(now, now - timedelta(seconds=2), now)
            evidence["video_state"] = result["state"]
            evidence["offset_s"] = result["offset_s"]
            success = result["state"] == "MISALIGNED"
        case "S10" | "S11":
            route = (
                DEMO_ROUTES["patrol"]
                if scenario.scenario_id == "S11"
                else [Waypoint(x_m=x, y_m=500, altitude_m=180) for x in (700, 890)]
            )
            result = evaluate(SyntheticTerrain(), route)
            evidence["terrain_state"] = result["state"]
            evidence["contains_nodata"] = result["contains_nodata"]
            success = result["state"] == (
                "UNKNOWN" if scenario.scenario_id == "S10" else "CONFLICT"
            )
        case "S12":
            success = (
                quality["duplicate_rate"] > 0
                and len(findings & {"clock", "position", "sensor", "navigation", "observation"})
                >= 3
            )
        case _:
            raise ValueError("unknown standard scenario")
    return {
        "scenario_id": scenario.scenario_id,
        "name": scenario.name,
        "config": data["config"],
        "passed": bool(success),
        "communication": quality,
        "navigation": nav,
        "evidence": evidence,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    outcomes = []
    for path in sorted(FIXTURES.glob("S*.json")):
        outcome = run(Scenario.model_validate_json(path.read_text()))
        outcomes.append(outcome)
        print(outcome["scenario_id"], "PASS" if outcome["passed"] else "FAIL")
    args.output.write_text(
        json.dumps(
            {
                "run_at": datetime.now(UTC).isoformat(),
                "scope": "SIMULATION",
                "environment": metadata(),
                "scenarios": outcomes,
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n"
    )
    if len(outcomes) != 12 or not all(item["passed"] for item in outcomes):
        raise SystemExit(1)


if __name__ == "__main__":
    main()

"""Generate isolated Phase 7.4 lab evidence for the dashboard and CI."""

import argparse
import json
import os
import tempfile
from pathlib import Path
from uuid import uuid4

from ofn_simulator.command_consistency import command_trial, latency_trial
from ofn_simulator.communication_observability import SCENARIOS, telemetry_trial
from ofn_simulator.experiments import metadata, stamp
from ofn_simulator.performance_lab import bulk_loopback, media_competition


def generate(work: Path, iterations: int) -> dict:
    runs = []
    for name in SCENARIOS:
        target = work / name
        target.mkdir()
        identifier = uuid4()
        run = {
            "scenario": name,
            "experiment_id": str(identifier),
            "clock_basis": "shared_virtual_clock",
            "provenance": "SYNTHETIC",
            "network": telemetry_trial(target, identifier, name),
        }
        if name in ("single", "multipath"):
            run["command"] = command_trial(target, identifier, single=name == "single")
        runs.append(run)
    cases = [
        ("idle", 3600, 0, 0, False, 0.25),
        ("short-retention", 1, 2, 25, False, 0.25),
        ("long-retention", 3600, 2, 25, False, 0.25),
        ("duplicate-burst", 3600, 5, 200, False, 0.25),
        ("history-competition", 3600, 2, 25, True, 0.25),
        ("history-no-wait", 3600, 2, 25, True, 0.0),
    ]
    trials = []
    for name, keep, copies, delay, pressure, lock_timeout in cases:
        trial = latency_trial(
            work / (name + ".sqlite"),
            keep,
            iterations,
            copies,
            delay,
            pressure=pressure,
            lock_timeout_s=lock_timeout,
        )
        trials.append({"case": name, **trial})
    return {
        "schema": 1,
        "recorded_at": stamp(),
        "environment": metadata()
        | {
            "runtime": "offline synthetic software",
            "cpu_count": os.cpu_count(),
        },
        "scope": "SYNTHETIC_SOFTWARE_ONLY",
        "runs": runs,
        "latency": trials,
        "workloads": {"bulk_loopback": bulk_loopback(), "recorded_media": media_competition(work)},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--iterations", type=int, default=100, choices=range(1, 1001), metavar="1..1000"
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ofn-communication-") as temp:
        report = generate(Path(temp), args.iterations)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, separators=(",", ":"), allow_nan=False) + "\n")


if __name__ == "__main__":
    main()

"""Grade an executed MQTT workload using explicit, independently reported thresholds."""

import argparse
import json
import math
from pathlib import Path


def grade(report: dict, target_seconds: int) -> dict:
    trials = report.get("trials", [])
    trial = next((row for row in trials if row["nodes"] == 100 and row["rate_hz"] == 2), None)
    criteria = {
        "minimum_original_offers": 100 * 2 * target_seconds,
        "maximum_missing_fraction": 0.01,
        "maximum_center_to_commit_p95_ms": 1000,
        "requires_projection_reopen_match": True,
    }
    if not trial:
        return {"execution": "NOT_RUN", "acceptance": "BLOCKED", "criteria": criteria, "checks": {}}

    def check(value, predicate):
        if value is None:
            return "BLOCKED"
        return "PASS" if predicate(value) else "FAIL"

    def nonnegative_at_most(value, maximum):
        return type(value) in (int, float) and math.isfinite(value) and 0 <= value <= maximum

    offered = trial.get("original_offers")
    stored = trial.get("stored_unique")
    loss = None
    if type(offered) is int and type(stored) is int and offered > 0:
        loss = (offered - stored) / offered
    p95 = (trial.get("center_receive_to_commit_ms") or {}).get("p95")
    checks = {
        "original_workload": check(offered, lambda n: type(n) is int and n >= 200 * target_seconds),
        "original_persistence": check(loss, lambda n: nonnegative_at_most(n, 0.01)),
        "center_receive_to_commit_p95": check(p95, lambda n: nonnegative_at_most(n, 1000)),
        "projection_reopen": check(
            trial.get("projection_reopen_matches"), lambda value: value is True
        ),
    }
    status = (
        "FAIL"
        if "FAIL" in checks.values()
        else "BLOCKED"
        if "BLOCKED" in checks.values()
        else "PASS"
    )
    return {
        "execution": "PASS",
        "acceptance": status,
        "criteria": criteria,
        "observed": {"offered": offered, "stored": stored, "missing_fraction": loss, "p95_ms": p95},
        "checks": checks,
        "scope": "SYNTHETIC_SOFTWARE_ONLY",
    }


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("report", type=Path)
    cli.add_argument("--seconds", type=int, choices=(60, 600), required=True)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    result = grade(json.loads(args.report.read_text()), args.seconds)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))
    return 0 if result["acceptance"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())

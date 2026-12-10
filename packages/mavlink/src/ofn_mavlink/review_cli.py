"""Parse one bounded offline log into a derived report."""

import argparse
import json
import resource
from dataclasses import asdict
from pathlib import Path
from uuid import UUID

from .logs import PROVIDERS, scan


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("format", choices=tuple(PROVIDERS))
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--id", required=True, type=UUID)
    parser.add_argument("--experiment", required=True)
    parser.add_argument("--vehicle", required=True)
    parser.add_argument("--source", required=True)
    args = parser.parse_args()
    resource.setrlimit(resource.RLIMIT_AS, (768 * 1024 * 1024, 768 * 1024 * 1024))
    report = scan(args.input, args.format, args.id, args.experiment, args.vehicle, args.source)
    report["points"] = [asdict(point) for point in report["points"]]
    with args.output.open("x") as output:
        json.dump(report, output, allow_nan=False, separators=(",", ":"))


if __name__ == "__main__":
    main()

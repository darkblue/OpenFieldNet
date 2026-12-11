"""Exercise the bundled collectors with two independent TLS receivers on loopback."""

import argparse
import json
import subprocess
import time
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from ofn_center.physical_bench import correlate
from ofn_protocol.bench import BenchReport
from sitl_support import loopback_broker, running

ROLES = ("publisher", "receiver-a", "receiver-b")
IDENTITIES = ("bench-pub", "station-fixed-01", "station-fixed-02")


def smoke(python: Path, bundle: Path, root: Path) -> dict:
    experiment = str(uuid4())
    key = f"ofn/lab/phase05/phase74/{experiment}/synthetic-temperature"
    acl = f"user {IDENTITIES[0]}\ntopic write {key}\n" + "".join(
        f"user {identity}\ntopic read {key}\n" for identity in IDENTITIES[1:]
    )
    state = root / "evidence"
    state.mkdir()
    plan = root / "plan.toml"
    reports = []
    with loopback_broker(root, list(IDENTITIES), acl) as (certs, port), ExitStack() as stack:
        for identity in IDENTITIES:
            (Path(certs) / identity / "tls.key").chmod(0o600)
        plan.write_text(
            f"""schema_version = 1
experiment = "{experiment}"
host = "localhost"
transport = "mqtt"
port = {port}
publish_seconds = 2
receive_seconds = 7
hz = 10
"""
            + "".join(f'\n[nodes.{role}]\ninterface = "lo"\n' for role in ROLES)
        )
        base = [str(python), "-B", str(bundle / "scripts/phase75_bench.py")]
        options = [
            "--plan",
            str(plan),
            "--bundle",
            str(bundle),
            "--certs",
            str(certs),
            "--state",
            str(state),
        ]
        for role in ROLES:
            subprocess.run([*base, "preflight", *options, "--role", role], check=True, timeout=15)
        processes = [
            stack.enter_context(
                running(
                    [*base, "run", *options, "--role", role],
                    root / f"{role}.log",
                )
            )
            for role in ROLES[1:]
        ]
        deadline = time.monotonic() + 10
        while not all((state / experiment / role / "ready").exists() for role in ROLES[1:]):
            if time.monotonic() > deadline or any(proc.poll() is not None for proc in processes):
                messages = "\n".join((root / f"{role}.log").read_text() for role in ROLES[1:])
                raise RuntimeError(f"bench receivers did not become ready\n{messages}")
            time.sleep(0.1)
        subprocess.run([*base, "run", *options, "--role", ROLES[0]], check=True, timeout=15)
        for process in processes:
            assert process.wait(timeout=15) == 0
        for role in ROLES:
            path = state / experiment / role / "report.json"
            subprocess.run([*base, "validate", "--report", str(path)], check=True, timeout=15)
            model = BenchReport.model_validate_json(path.read_bytes())
            assert model.source == "SYNTHETIC_SOFTWARE_ONLY"
            reports.append(model.model_dump(mode="json"))
    outcome = correlate(reports)
    assert outcome["acceptance"] == "PASS"
    return {"physical_hardware": "NOT_RUN", "reports": reports, "correlation": outcome}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", required=True, type=Path)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="ofn-phase75-bench-") as directory:
        result = smoke(args.python, args.bundle, Path(directory))
    args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()

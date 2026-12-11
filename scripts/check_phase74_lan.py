"""Run the actual Phase 7.4 two-receiver CLI on private loopback transports."""

import argparse
import json
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from sitl_support import ROOT, loopback_broker, running
from zenoh_lab import loopback_zenoh

NODES = ("station-fixed-01", "station-fixed-02")


def trial(root: Path, transport: str, certs: Path, port: int, experiment: str) -> dict:
    shared = [
        "--transport",
        transport,
        "--host",
        "localhost",
        "--port",
        str(port),
        "--certs",
        str(certs),
        "--experiment",
        experiment,
    ]
    script = str(ROOT / "scripts/phase74_lan.py")
    with ExitStack() as stack:
        subscribers = []
        for node in NODES:
            subscriber = [
                sys.executable,
                script,
                "receive",
                *shared,
                "--identity",
                node,
                "--seconds",
                "5",
                "--database",
                str(root / (node + ".sqlite")),
                "--output",
                str(root / (node + ".json")),
                "--ready-file",
                str(root / (node + ".ready")),
            ]
            subscribers.append(stack.enter_context(running(subscriber, root / (node + ".log"))))
        until = time.monotonic() + 7
        while time.monotonic() < until and all(p.poll() is None for p in subscribers):
            if all((root / (node + ".ready")).is_file() for node in NODES):
                break
            time.sleep(0.05)
        else:
            raise RuntimeError("LAN CLI receivers did not become ready")
        subprocess.run(
            [
                sys.executable,
                script,
                "publish",
                *shared,
                "--identity",
                "bench-pub",
                "--seconds",
                "2",
                "--hz",
                "10",
                "--output",
                str(root / "publisher.json"),
            ],
            check=True,
            timeout=9,
        )
        for process in subscribers:
            assert process.wait(timeout=10) == 0
        reports = [json.loads((root / (node + ".json")).read_text()) for node in NODES]
        sent = json.loads((root / "publisher.json").read_text())
        assert sent["offered"] == 20
        for row in reports:
            assert row["received"] == 20 and row["duplicate"] == 0 and row["source_sessions"] == 1
            assert row["one_way_delay_ms"] is None and row["sqlite_bytes"] > 0
            assert row["sqlite_integrity"] is True
            assert row["source_session"] == sent["source_session"]
            assert row["persisted_sequences"] == sent["accepted_sequences"]
    return {"publisher": sent, "stations": reports}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    experiment = str(uuid4())
    with TemporaryDirectory(prefix="ofn-phase74-lan-proof-") as directory:
        root = Path(directory)
        mqtt = root / "mqtt"
        zenoh = root / "zenoh"
        mqtt.mkdir()
        zenoh.mkdir()
        topic = f"ofn/lab/phase05/phase74/{experiment}/synthetic-temperature"
        acl = f"user bench-pub\ntopic write {topic}\n" + "".join(
            f"user {name}\ntopic read {topic}\n" for name in NODES
        )
        with loopback_broker(mqtt, ["bench-pub", *NODES], acl) as (certs, port):
            mqtt_result = trial(mqtt, "mqtt", Path(certs), port, experiment)
        with loopback_zenoh(zenoh) as (endpoint, certs):
            zenoh_result = trial(zenoh, "zenoh", certs, int(endpoint.rsplit(":", 1)[1]), experiment)
        args.output.write_text(
            json.dumps(
                {
                    "measurement": "two process receivers on the same Linux loopback host; synthetic temperatures",
                    "physical_hardware": "NOT_RUN",
                    "mqtt": mqtt_result,
                    "zenoh": zenoh_result,
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()

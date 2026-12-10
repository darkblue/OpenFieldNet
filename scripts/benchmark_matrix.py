"""Run repeatable real MQTT ingest trials against an isolated broker."""

import argparse
import json
import math
import os
import platform
import resource
import socket
import subprocess
import threading
import time
from collections.abc import Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from ofn_center.ingest import SAMPLES, Ingest
from ofn_center.store import SampleArrival, Store, events, metadata
from ofn_simulator.__main__ import sample
from ofn_transport import topic
from ofn_transport.mqtt import MqttTransport
from sqlalchemy import select

IMAGE = (
    "eclipse-mosquitto:2.0@sha256:6a332cc7a8dbe011cbc076180cbb76b37c6f0f55809682ea08e7980ef0112ad9"
)


def openssl(*args: str) -> None:
    subprocess.run(
        ["openssl", *args], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )


def certificates(root: Path, identities: list[str]) -> None:
    ca_key = str(root / "ca.key")
    ca = str(root / "ca.crt")
    openssl(
        "req",
        "-new",
        "-x509",
        "-newkey",
        "ec",
        "-pkeyopt",
        "ec_paramgen_curve:prime256v1",
        "-nodes",
        "-keyout",
        ca_key,
        "-out",
        ca,
        "-subj",
        "/CN=OpenFieldNet Benchmark CA",
        "-days",
        "1",
    )
    acl = ["user center", "topic read ofn/v1/sim/+/telemetry"]
    for identity in ["broker", "center", *identities]:
        directory = root / identity
        directory.mkdir()
        key = str(directory / "tls.key")
        crt = str(directory / "tls.crt")
        csr = str(root / "request.csr")
        ext = root / "extensions"
        ext.write_text(
            "extendedKeyUsage=serverAuth\nsubjectAltName=DNS:localhost\n"
            if identity == "broker"
            else "extendedKeyUsage=clientAuth\n"
        )
        openssl(
            "req",
            "-new",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:prime256v1",
            "-nodes",
            "-keyout",
            key,
            "-out",
            csr,
            "-subj",
            "/CN=" + identity,
        )
        openssl(
            "x509",
            "-req",
            "-in",
            csr,
            "-CA",
            ca,
            "-CAkey",
            ca_key,
            "-CAcreateserial",
            "-extfile",
            str(ext),
            "-out",
            crt,
            "-days",
            "1",
        )
        if identity == "broker":
            directory.chmod(0o755)
            Path(key).chmod(0o444)
            Path(crt).chmod(0o444)
        if identity in identities:
            acl.extend([f"user {identity}", f"topic write {topic(identity)}"])
    (root / "acl").write_text("\n".join(acl) + "\n")
    (root / "mosquitto.conf").write_text(
        "listener 8883\nallow_anonymous false\nrequire_certificate true\nuse_identity_as_username true\n"
        "cafile /certs/ca.crt\ncertfile /certs/broker/tls.crt\nkeyfile /certs/broker/tls.key\nacl_file /certs/acl\n"
    )
    Path(ca).chmod(0o444)
    (root / "acl").chmod(0o444)
    (root / "mosquitto.conf").chmod(0o444)
    root.chmod(0o755)


@contextmanager
def broker(root: Path):
    name = "ofn-benchmark-" + uuid4().hex[:10]
    with socket.socket() as port:
        port.bind(("127.0.0.1", 0))
        bind_port = str(port.getsockname()[1])
    cmd = [
        "docker",
        "run",
        "--rm",
        "-d",
        "--name",
        name,
        "-p",
        f"127.0.0.1:{bind_port}:8883",
        "-v",
        f"{root}/mosquitto.conf:/mosquitto/config/mosquitto.conf:ro",
        "-v",
        f"{root}/broker:/certs/broker:ro",
        "-v",
        f"{root}/ca.crt:/certs/ca.crt:ro",
        "-v",
        f"{root}/acl:/certs/acl:ro",
        IMAGE,
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    os.environ.update(OFN_CERTS=str(root), MQTT_HOST="localhost", MQTT_PORT=bind_port)
    try:
        yield name
    finally:
        subprocess.run(["docker", "stop", "-t", "1", name], check=False, capture_output=True)


def quantile(values: list[float], probability: float) -> float | None:
    if not values:
        return None
    return round(values[max(0, math.ceil(len(values) * probability) - 1)], 3)


class MeasuredStore(Store):
    def __init__(self, url: str):
        super().__init__(url)
        self.commit_ms: list[float] = []

    def save_many(self, samples: Sequence[SampleArrival]) -> list[bool]:
        outcomes = super().save_many(samples)
        committed_at = datetime.now(UTC)
        self.commit_ms.extend(
            max(0, (committed_at - received).total_seconds() * 1000)
            for (_, received), inserted in zip(samples, outcomes, strict=True)
            if inserted
        )
        return outcomes


def trial(root: Path, identities: list[str], rate: float, seconds: float, name: str) -> dict:
    output = root / f"{len(identities)}.db"
    store = MeasuredStore("sqlite:///" + str(output))
    metadata.create_all(store.engine)
    before = output.stat().st_size

    def counters():
        return {
            x.labels["outcome"]: int(x.value)
            for family in SAMPLES.collect()
            for x in family.samples
            if x.name.endswith("_total")
        }

    before_counts = counters()
    reader = Ingest(store)
    reader.transport.start([(topic("+"), 0)], reader.message, reader.connection_changed)
    done = threading.Event()

    def drain():
        while not done.is_set() or not reader.queue.empty():
            reader.process_batch()

    worker = threading.Thread(target=drain)
    worker.start()
    publishers = [MqttTransport(identity) for identity in identities]
    sessions = [uuid4() for _ in publishers]
    attempts = 0
    sent = 0
    try:
        for publisher in publishers:
            publisher.start([], lambda _: None, lambda _: None)
        wait_until = time.monotonic() + 15
        while not (reader.ready and all(p.connected for p in publishers)):
            if time.monotonic() >= wait_until:
                raise TimeoutError("Benchmark MQTT handshakes")
            time.sleep(0.05)
        # Extra copies and reordered source records stay distinct from original offers.
        started = time.monotonic()
        cpu_start = time.process_time()
        envelopes: dict[str, bytes] = {}
        copies = 0
        reordered = 0
        for tick in range(math.ceil(seconds * rate)):
            for pub, session in zip(publishers, sessions, strict=True):
                now = datetime.now(UTC)
                payload = sample(0, tick, 1, session, now).model_copy(
                    update={"device_id": pub.identity}
                )
                raw = payload.model_dump_json().encode()
                attempts += 1
                if tick == 2:
                    envelopes[pub.identity] = raw
                    continue
                sent += pub.publish(topic(pub.identity), raw)
                if tick == 1:
                    copies += pub.publish(topic(pub.identity), raw)
                if tick == 3:
                    reorder_sent = pub.publish(topic(pub.identity), envelopes.pop(pub.identity))
                    sent += reorder_sent
                    reordered += reorder_sent
            time.sleep(max(0, started + (tick + 1) / rate - time.monotonic()))
        duration = time.monotonic() - started
        time.sleep(1)
        cpu_percent = (time.process_time() - cpu_start) / (duration + 1) * 100
    finally:
        for pub in publishers:
            pub.stop()
        reader.transport.stop()
        done.set()
        worker.join()
    with store.engine.connect() as db:
        rows = db.execute(select(events.c.received_at, events.c.payload)).all()
    stored = len(rows)
    after_counts = counters()
    outcomes = {k: v - before_counts.get(k, 0) for k, v in after_counts.items()}
    highest = {}
    accepted_out_of_order = 0
    for row in sorted(rows, key=lambda item: item.received_at):
        key = row.payload["device_id"]
        sequence = row.payload["sequence"]
        prior = highest.get(key, -1)
        accepted_out_of_order += int(sequence < prior)
        highest[key] = max(prior, sequence)
    delays = sorted(
        (
            row.received_at.replace(tzinfo=UTC) - datetime.fromisoformat(row.payload["captured_at"])
        ).total_seconds()
        * 1000
        for row in rows
    )
    commit_delays = sorted(store.commit_ms)
    size = output.stat().st_size - before
    latest = {d["device_id"]: d["sequence"] for d in store.snapshot()}
    store.engine.dispose()
    reopened = Store("sqlite:///" + str(output))
    try:
        recovered = latest == {d["device_id"]: d["sequence"] for d in reopened.snapshot()}
    finally:
        reopened.engine.dispose()
    broker_usage = subprocess.check_output(
        ["docker", "stats", "--no-stream", "--format", "{{json .}}", name], text=True
    )
    return {
        "nodes": len(identities),
        "rate_hz": rate,
        "duration_s": round(duration, 3),
        "original_offers": attempts,
        "original_accepted_by_client": sent,
        "stored_unique": stored,
        "ingest_outcomes": outcomes,
        "stored_out_of_order": accepted_out_of_order,
        "storage_throughput_per_s": round(stored / duration, 3),
        "missing_original_fraction": round((attempts - stored) / attempts, 5),
        "duplicate_publish_attempts_accepted_by_client": copies,
        "reordered_attempts_accepted_by_client": reordered,
        "receive_latency_ms": {
            "p50": quantile(delays, 0.5),
            "p95": quantile(delays, 0.95),
            "p99": quantile(delays, 0.99),
        },
        "center_receive_to_commit_ms": {
            "p50": quantile(commit_delays, 0.5),
            "p95": quantile(commit_delays, 0.95),
            "p99": quantile(commit_delays, 0.99),
        },
        "cpu_percent_center_and_generators": round(cpu_percent, 2),
        "max_rss_kib_process": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "broker_sample_after_trial": json.loads(broker_usage),
        "database_growth_bytes": size,
        "projection_reopen_matches": recovered,
        "web_update_ms": None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rate", type=float, default=2)
    parser.add_argument("--seconds", type=float, default=5)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--nodes", type=int, choices=[1, 10, 50, 100], nargs="+", default=[1, 10, 50, 100]
    )
    args = parser.parse_args()
    if not (0.5 <= args.rate <= 20 and 4 <= args.seconds * args.rate <= 1800):
        parser.error("Require .5–20 Hz and 4–1800 samples per identity")
    sizes = sorted(set(args.nodes))
    nodes = [f"sim-{1000 + i}" for i in range(max(sizes))]
    work = Path(".local").resolve()
    work.mkdir(mode=0o700, exist_ok=True)
    with TemporaryDirectory(prefix="ofn-bench-", dir=work) as temp:
        root = Path(temp)
        certificates(root, nodes)
        with broker(root) as name:
            trials = []
            for size in sizes:
                result = trial(root, nodes[:size], args.rate, args.seconds, name)
                trials.append(result)
                report = {
                    "at_utc": datetime.now(UTC).isoformat(),
                    "platform": platform.platform(),
                    "logical_cpus": os.cpu_count(),
                    "python": platform.python_version(),
                    "git_commit": os.getenv("OFN_GIT_COMMIT", "unknown"),
                    "software": {
                        "paho-mqtt": version("paho-mqtt"),
                        "sqlalchemy": version("sqlalchemy"),
                        "broker": IMAGE,
                        "docker": subprocess.check_output(
                            ["docker", "version", "--format", "{{.Server.Version}}"], text=True
                        ).strip(),
                    },
                    "scope": "Real MQTT 5 mTLS and center ingestion with SQLite, one logical publisher and certificate per identity. CPU/RSS combine harness and center. No browser or PostGIS in this matrix.",
                    "trials": trials,
                }
                args.output.write_text(json.dumps(report, indent=2) + "\n")
                print(
                    f"{size} nodes: {result['stored_unique']}/{result['original_offers']} original messages stored",
                    flush=True,
                )


if __name__ == "__main__":
    main()

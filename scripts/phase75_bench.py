"""Run a three-Pi bench role from an isolated, verified edge installation."""

import argparse
import hashlib
import importlib.util
import ipaddress
import json
import platform
import re
import shutil
import socket
import ssl
import sys
import time
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

# Keep exclusive, hashed offline bundles free of interpreter cache files.
sys.dont_write_bytecode = True
from edge_install import package_identity, verify, verify_receipt, wheel_versions
from ofn_protocol.bench import MAX_REPORT_BYTES, BenchReport
from phase74_lan import run

ROLES = {
    "publisher": ("bench-pub", "publish", "Raspberry Pi 4 Model B"),
    "receiver-a": ("station-fixed-01", "receive", "Raspberry Pi 4 Model B"),
    "receiver-b": ("station-fixed-02", "receive", "Raspberry Pi 3 Model B"),
}
PRIVATE = [ipaddress.IPv4Network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]


def utc() -> str:
    return datetime.now(UTC).isoformat()


def private_ip(value: str) -> bool:
    try:
        return any(ipaddress.IPv4Address(value) in network for network in PRIVATE)
    except ValueError:
        return False


def model_name() -> str:
    try:
        return Path("/proc/device-tree/model").read_text().rstrip("\x00\n")
    except OSError:
        return "UNKNOWN"


def settings(path: Path, role: str, physical_lan: bool) -> dict:
    with path.open("rb") as file:
        config = tomllib.load(file)
    identity, direction, expected = ROLES[role]
    run_id = UUID(config["experiment"])
    if run_id.int == 0:
        raise ValueError("replace the template experiment UUID")
    experiment = str(run_id)
    node = config["nodes"][role]
    port = config["port"]
    transport = config["transport"]
    host = config["host"]
    interface = node["interface"]
    if (
        config.get("schema_version") != 1
        or transport not in {"mqtt", "zenoh"}
        or type(port) is not int
        or not 1 <= port <= 65535
        or not re.fullmatch(r"[a-zA-Z0-9.-]{1,253}", host)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", interface)
    ):
        raise ValueError("invalid plan schema, transport, port, host or interface")
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    software_loopback = (
        not physical_lan
        and interface == "lo"
        and all(ipaddress.ip_address(item[4][0]).is_loopback for item in addresses)
    )
    if not addresses or (
        not software_loopback and not all(private_ip(item[4][0]) for item in addresses)
    ):
        raise ValueError("use private IPv4 LAN addresses or the synthetic loopback interface")
    duration = config["publish_seconds"]
    receive = config["receive_seconds"]
    hz = config["hz"]
    if (
        any(type(value) is not int for value in (duration, receive, hz))
        or not 1 <= duration < receive <= 300
        or not 1 <= hz <= 200
        or duration * hz > 60_000
    ):
        raise ValueError("require 1 <= publish_seconds < receive_seconds <= 300 and 1..200 Hz")
    return {
        "identity": identity,
        "direction": direction,
        "expected": expected,
        "experiment": experiment,
        "host": host,
        "port": port,
        "transport": transport,
        "interface": interface,
        "seconds": duration if direction == "publish" else receive,
        "hz": hz,
    }


def preflight(args, plan: dict) -> dict:
    model = model_name()
    if args.physical_lan and not model.startswith(plan["expected"]):
        raise ValueError(f"board model {model!r} does not match {plan['expected']!r}")
    if not (Path("/sys/class/net") / plan["interface"]).is_dir():
        raise ValueError("configured network interface is unavailable")
    bundle = args.bundle.resolve()
    document = verify(bundle)
    identity = package_identity(bundle, document)
    if identity["architecture"] != platform.machine():
        raise ValueError("bundle architecture does not match running Python")
    program = Path(sys.executable).absolute().with_name("ofn-edge")
    verify_receipt(program, identity, wheel_versions(document["files"]))
    for module in ("ofn_transport", "paho" if plan["transport"] == "mqtt" else "zenoh"):
        if importlib.util.find_spec(module) is None:
            raise ValueError(f"installed dependency missing: {module}")
    context = ssl.create_default_context(cafile=str(args.certs / "ca.crt"))
    cert = args.certs / plan["identity"]
    key = cert / "tls.key"
    if key.stat().st_mode & 0o077:
        raise ValueError("private key is readable by group or other users")
    context.load_cert_chain(cert / "tls.crt", key)
    free = shutil.disk_usage(args.state).free
    if free < 128 * 1024 * 1024:
        raise ValueError("at least 128 MiB of available storage is required")
    return {
        **{
            k: identity[k]
            for k in (
                "release_version",
                "stage",
                "build_python",
                "build_timestamp",
                "ci_run_id",
                "ci_run_attempt",
                "dependency_lock_sha256",
                "core_sha256",
            )
            if k in identity
        },
        "git_commit": identity["git_commit"],
        "build_id": identity["build_id"],
        "software_version": identity["version"],
        "architecture": identity["architecture"],
        "python": platform.python_version(),
        "manifest_sha256": identity["manifest_sha256"],
        "signature": identity["signature"],
    }


def tcp_samples(host: str, port: int) -> list[float]:
    result = []
    for _ in range(3):
        started = time.monotonic_ns()
        try:
            with socket.create_connection((host, port), timeout=1):
                result.append((time.monotonic_ns() - started) / 1_000_000)
        except OSError:
            continue
    return result


def capture(args, plan: dict, build: dict) -> dict:
    folder = args.state / plan["experiment"] / args.role
    folder.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder.mkdir(mode=0o700)
    args.database = folder / "receipts.sqlite"
    args.ready_file = folder / "ready"
    args.host = plan["host"]
    args.port = plan["port"]
    args.role, requested_role = plan["direction"], args.role
    for name in ("identity", "experiment", "transport", "interface", "seconds", "hz"):
        setattr(args, name, plan[name])
    tcp = tcp_samples(args.host, args.port) if args.tcp_diagnostic else []
    start_wall, start_mono = utc(), time.monotonic()
    print(f"Running {requested_role} in {folder}", flush=True)
    data = run(args)
    keys = (
        "offered",
        "accepted_by_adapter",
        "callback_received",
        "queued",
        "received",
        "duplicate",
        "reordered",
        "invalid",
        "queue_overflow",
        "queue_remaining_at_stop",
        "sqlite_integrity",
        "sqlite_bytes",
        "wal_bytes",
        "cpu_seconds",
        "peak_rss_kib",
        "temperature_c_before",
        "temperature_c_after",
        "interface_bytes_delta",
    )
    metrics = {key: data[key] for key in keys if key in data}
    if metrics.get("interface_bytes_delta") and min(metrics["interface_bytes_delta"].values()) < 0:
        metrics["interface_bytes_delta"] = None
    if args.role == "receive" and "sqlite_bytes" in metrics:
        # Also account for changes caused by close/checkpoint without forcing an extra checkpoint.
        metrics["sqlite_bytes"] = max(metrics["sqlite_bytes"], args.database.stat().st_size)
    report = {
        "schema_version": 1,
        "experiment": plan["experiment"],
        "node": plan["identity"],
        "node_session": str(uuid4()),
        "role": requested_role,
        "transport": args.transport,
        "source_session": data.get("source_session"),
        "source": (
            "PHYSICAL_LAN_SYNTHETIC_PAYLOAD" if args.physical_lan else "SYNTHETIC_SOFTWARE_ONLY"
        ),
        "status": data["status"],
        "payload": "synthetic-temperature",
        "clock_quality": "UNVERIFIED_ACROSS_NODES",
        "device_model": model_name(),
        "system_version": platform.freedesktop_os_release().get("PRETTY_NAME", "UNKNOWN"),
        "interface": args.interface,
        "build": build,
        "started_at": data.get("started_at", start_wall),
        "ended_at": data.get("ended_at", utc()),
        "seconds": data.get("seconds", time.monotonic() - start_mono),
        "sequence_map": data.get("accepted_sequences", data.get("persisted_sequences")),
        "connection_events": data.get("connection_events", []),
        "metrics": metrics
        | {
            "tcp_connect_ms": tcp,
            "disk_free_bytes": shutil.disk_usage(folder).free,
        },
    }
    BenchReport.model_validate(report)
    partial = folder / "report.partial"
    with partial.open("x") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write("\n")
    output = folder / "report.json"
    partial.rename(output)
    print(output)
    return report


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("preflight", "run", "validate"))
    cli.add_argument("--plan", type=Path)
    cli.add_argument("--role", choices=ROLES)
    cli.add_argument("--bundle", type=Path)
    cli.add_argument("--certs", type=Path)
    cli.add_argument("--state", type=Path)
    cli.add_argument("--report", type=Path)
    cli.add_argument("--physical-lan", action="store_true")
    cli.add_argument("--tcp-diagnostic", action="store_true", help="sample TCP connect only")
    args = cli.parse_args()
    try:
        if args.action == "validate":
            if args.report is None:
                cli.error("validate requires --report")
            with args.report.open("rb") as stream:
                original = stream.read(MAX_REPORT_BYTES + 1)
            if len(original) > MAX_REPORT_BYTES:
                raise ValueError("report exceeds 64 KiB")
            report = BenchReport.model_validate_json(original)
            print(
                json.dumps(
                    {
                        "status": "PASS",
                        "run_status": report.status,
                        "source": report.source,
                        "experiment": str(report.experiment),
                        "sha256": hashlib.sha256(original).hexdigest(),
                    }
                )
            )
            return 0
        if not all((args.plan, args.role, args.bundle, args.certs, args.state)):
            cli.error("preflight and run require --plan, --role, --bundle, --certs and --state")
        plan = settings(args.plan, args.role, args.physical_lan)
        build = preflight(args, plan)
        if args.action == "preflight":
            print(json.dumps({"status": "PASS", "build": build, "role": args.role}))
            return 0
        return 0 if capture(args, plan, build)["status"] == "OBSERVED" else 2
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Bench {args.action} blocked: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

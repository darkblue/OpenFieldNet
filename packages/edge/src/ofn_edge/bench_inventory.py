"""Private read-only hardware acceptance inventory. Invoked by the existing bench tools."""

import argparse
import hashlib
import json
import platform
import sqlite3
import ssl
import stat
import subprocess
import time
from contextlib import closing
from pathlib import Path

from . import acquisition as ac
from .config import load
from .protocols import PROTOCOLS
from .provenance import PROCESS, config_digest
from .provisioning import boot_report, linger, service_properties
from .storage_guard import private_directory

PUBLIC_BUILD = (
    "version",
    "stage",
    "development_phase",
    "git_commit",
    "build_id",
    "architecture",
    "manifest_sha256",
    "signature",
    "feature_manifest",
)
WATERMARKS = (
    "bytes_received",
    "bytes_durable",
    "indexed",
    "dropped_bytes",
    "queue_overflows",
    "checksum_failures",
    "valid_frames",
    "connections",
    "first_valid_durable_evidence_ns",
    "max_read_to_sync_ms",
    "durability_over_5000_ms",
    "connection",
    "sqlite",
)


def public_build(data: dict) -> dict:
    return {k: data[k] for k in PUBLIC_BUILD if k in data}


def cert_inventory(directory: Path | None, node: str) -> dict:
    if directory is None:
        return {"status": "NOT_RUN", "reason": "MQTT_NOT_CONFIGURED"}
    ca, cert, key = directory / "ca.crt", directory / node / "tls.crt", directory / node / "tls.key"
    try:
        if any(not p.is_file() for p in (ca, cert, key)):
            return {"status": "BLOCKED", "reason": "CREDENTIAL_FILE_MISSING"}
        private = not (stat.S_IMODE(key.stat().st_mode) & 0o077)
        first = cert.read_text().split("-----BEGIN CERTIFICATE-----", 1)[1]
        leaf = (
            "-----BEGIN CERTIFICATE-----"
            + first.split("-----END CERTIFICATE-----", 1)[0]
            + "-----END CERTIFICATE-----"
        )
        result = {
            "profile": "MQTT_MTLS",
            "minimum_tls": "TLSv1.2",
            "key_permissions": "PASS" if private else "FAIL",
            "certificate_sha256": hashlib.sha256(ssl.PEM_cert_to_DER_cert(leaf)).hexdigest(),
            "handshake": "UNKNOWN",
        }
        metadata = subprocess.run(
            [
                "openssl",
                "x509",
                "-in",
                str(cert),
                "-noout",
                "-subject",
                "-enddate",
                "-nameopt",
                "RFC2253",
            ],
            check=True,
            text=True,
            capture_output=True,
            timeout=4,
        ).stdout.splitlines()
        identity = next(
            (row.removeprefix("subject=") for row in metadata if row.startswith("subject=")), ""
        )
        expires = next(
            (row.removeprefix("notAfter=") for row in metadata if row.startswith("notAfter=")), None
        )
        checked = subprocess.run(
            ["openssl", "verify", "-purpose", "sslclient", "-CAfile", str(ca), str(cert)],
            check=False,
            text=True,
            capture_output=True,
            timeout=4,
        )
        error = checked.stderr.lower()
        chain = (
            "PASS" if not checked.returncode else "EXPIRED" if "expired" in error else "UNTRUSTED"
        )
        return result | {
            "status": "PASS"
            if chain == "PASS" and identity == f"CN={node}" and private
            else "FAIL",
            "chain": chain,
            "identity_binding": "PASS" if identity == f"CN={node}" else "FAIL",
            "expires_at": expires,
        }
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return {"status": "UNKNOWN", "reason": "CURRENT_CERTIFICATE_METADATA_UNAVAILABLE"}


def index(root: Path, name: str) -> dict:
    db = root / (name + ".db")
    if db.is_symlink():
        return {"integrity": "FAIL", "reason": "UNSAFE_INDEX"}
    if not db.is_file():
        return {"integrity": "UNKNOWN", "reason": "INDEX_NOT_INITIALIZED"}
    try:
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0.25)) as conn:
            deadline = time.monotonic() + 2
            conn.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
            return {
                "integrity": "PASS"
                if conn.execute("PRAGMA quick_check(1)").fetchone() == ("ok",)
                else "FAIL",
                "size_bytes": db.stat().st_size,
                "wal_bytes": db.with_name(db.name + "-wal").stat().st_size
                if db.with_name(db.name + "-wal").is_file()
                else 0,
            }
    except (OSError, sqlite3.Error):
        return {"integrity": "UNKNOWN", "reason": "INDEX_READ_FAILED_OR_BUSY"}


def inventory(config: Path) -> dict:
    edge = load(config)
    installed = PROCESS.observe(edge.node_id, None).get("installed_package") or {}
    assignments: dict[str, dict] = {}
    result: dict[str, dict] = {}
    receivers: dict[Path, str] = {edge.serial.resolve(): "edge"} if edge.serial else {}
    states = {edge.state.resolve(): "edge"}
    for name in PROTOCOLS:
        path = ac.config_path(name)
        if not path.exists():
            result[name] = {"status": "NOT_RUN", "reason": "NOT_CONFIGURED"}
            continue
        try:
            if path.resolve() != path:
                raise ValueError("configuration is not a real file")
            cfg = ac.load(path, name)
            if cfg["node_id"] != edge.node_id:
                raise ValueError("recorder node mismatch")
            receiver = cfg["receiver"]
            if not receiver["enabled"]:
                result[name] = {"status": "NOT_RUN", "reason": "CONFIGURED_DISABLED"}
                continue
            root = cfg["root"]
            if any(root.is_relative_to(d) or d.is_relative_to(root) for d in states):
                raise ValueError("recorder state overlaps another binding")
            states[root] = name
            if name != "remoteid":
                device = Path(receiver["device"])
                target = device.resolve()
                if target in receivers:
                    prior = receivers[target]
                    if prior in result:
                        result[prior] = {"status": "BLOCKED", "reason": "SHARED_DEVICE"}
                    raise ValueError("serial device already allocated")
                receivers[target] = name
                binding = (
                    "STABLE" if receiver["device"].startswith("/dev/serial/by-") else "VOLATILE"
                )
            else:
                binding = "AUTHORIZED_BLE"
            unit = f"ofn-{name}{ac.suffix()}.service"
            service = service_properties(unit)
            view = {
                "status": "BLOCKED",
                "binding": binding,
                "enabled": True,
                "config_sha256": cfg["config_digest"],
                "service": {
                    key: service.get(key)
                    for key in ("ActiveState", "UnitFileState", "MainPID", "NRestarts")
                },
                "build": public_build(installed),
            }
            assignments[name] = {"unit": unit, "state": str(root), "config": str(path)}
            if not root.exists():
                result[name] = view | {"reason": "STATE_NOT_INITIALIZED"}
                continue
            private_directory(root)
            observed = ac.snapshot(root, name)
            bound = (
                observed.get("fresh") is True
                and observed.get("boot_id") == ac.BOOT
                and observed.get("config_sha256") == cfg["config_digest"]
                and str(observed.get("pid")) == service.get("MainPID")
                and service.get("ActiveState") == "active"
                and Path(service.get("FragmentPath", ""))
                == ac.home("CONFIG", ".config") / "systemd/user" / unit
            )
            current = observed.get("build") or {}
            db = index(root, name)
            status = "UNKNOWN"
            if bound and current and installed and current != installed:
                status = "RESTART_REQUIRED"
            elif bound and current and current == installed:
                status = observed.get("state", "UNKNOWN")
            result[name] = view | {
                "status": status,
                "index": db,
                "running_build": public_build(current) if bound else {},
                "session": observed.get("session_id") if bound else None,
                "source": observed.get("source") if bound else None,
                "recording": {k: observed.get(k) for k in WATERMARKS} if bound else {},
            }
        except (OSError, ValueError, KeyError, TypeError):
            result[name] = {"status": "BLOCKED", "reason": "CONFIGURATION_OR_DIRECTORY_UNVERIFIED"}
    boot = boot_report({k: v for k, v in assignments.items() if result[k]["status"] != "BLOCKED"})
    return {
        "schema": 1,
        "node_id": edge.node_id,
        "role": edge.profile,
        "boot_id": ac.BOOT,
        "architecture": platform.machine(),
        "configuration_sha256": config_digest(config),
        "build": public_build(installed),
        "linger": linger(),
        "recorders": result,
        "boot": {
            "first_login_monotonic_ns": boot["first_login_monotonic_ns"],
            "recorders": {
                name: {
                    key: evidence[key]
                    for key in (
                        "status",
                        "service_started_monotonic_ns",
                        "first_valid_frame_ns",
                        "first_valid_durable_evidence_ns",
                    )
                }
                for name, evidence in boot["recorders"].items()
            },
        },
        "transport": cert_inventory(edge.mqtt_certs, edge.node_id),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(inventory(args.config), allow_nan=False))


if __name__ == "__main__":
    main()

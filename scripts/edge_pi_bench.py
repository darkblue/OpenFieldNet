"""Sample a reference board without changing services or device settings."""

import argparse
import ipaddress
import json
import os
import platform
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import time
import tomllib
from contextlib import closing
from datetime import UTC, datetime
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

# Running directly out of a verified bundle must leave its file set unchanged.
sys.dont_write_bytecode = True
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from edge_bench_evidence import HOURS, PERIPHERALS, SCHEMA, SamplingEvidence
from edge_install import digest_file, package_identity, preflight, verify

HERTZ = os.sysconf("SC_CLK_TCK")


def read(path: Path) -> str | None:
    try:
        return path.read_text(errors="replace").strip("\x00\n ")
    except OSError:
        return None


def identity() -> dict[str, Any]:
    capacity = re.search(
        r"^MemTotal:\s+(\d+)\s+kB", read(Path("/proc/meminfo")) or "", re.MULTILINE
    )
    os_release = platform.freedesktop_os_release()
    available = re.search(
        r"^MemAvailable:\s+(\d+)\s+kB", read(Path("/proc/meminfo")) or "", re.MULTILINE
    )
    return {
        "model": read(Path("/proc/device-tree/model")),
        "architecture": platform.machine(),
        "os_release": {key: os_release.get(key) for key in ("ID", "VERSION_ID", "PRETTY_NAME")},
        "pi_image": bool(read(Path("/etc/rpi-issue"))),
        "memory_bytes_available": int(available[1]) * 1024 if available else None,
        "kernel": platform.release(),
        "memory_bytes_visible": int(capacity[1]) * 1024 if capacity else None,
    }


def named_target(value: str) -> tuple[str, str]:
    label, sep, target = value.partition("=")
    if not sep or not re.fullmatch(r"[a-zA-Z0-9_-]{1,24}", label) or not target:
        raise argparse.ArgumentTypeError("expected LABEL=TARGET")
    return label, target


def pid_for(kind: str, value: str) -> int:
    if kind == "pid":
        return int(value)
    command = (
        ["systemctl", "--user", "show", "--property=MainPID", "--value", "--", value]
        if kind == "unit"
        else ["docker", "inspect", "--format", "{{.State.Pid}}", "--", value]
    )
    try:
        return int(
            subprocess.check_output(command, text=True, stderr=subprocess.DEVNULL, timeout=3)
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def proc_sample(pid: int) -> dict[str, Any]:
    path = Path("/proc") / str(pid)
    try:
        stat = (path / "stat").read_text().split(") ", 1)[1].split()
        status = (path / "status").read_text().splitlines()
        rss = next(int(line.split()[1]) * 1024 for line in status if line.startswith("VmRSS:"))
    except (OSError, StopIteration, ValueError, IndexError):
        return {"state": "NOT_AVAILABLE", "pid": pid or None}
    usage = {}
    for line in (read(path / "io") or "").splitlines():
        key, _, value = line.partition(":")
        if key in ("read_bytes", "write_bytes") and value.strip().isdigit():
            usage[key] = int(value)
    groups = read(path / "cgroup") or ""
    group = next((line[3:] for line in groups.splitlines() if line.startswith("0::")), "")
    group_path = Path("/sys/fs/cgroup") / group.lstrip("/")
    value = read(group_path / "memory.current") if group and group != "/" else None
    return {
        "state": "AVAILABLE",
        "pid": pid,
        "start_ticks": int(stat[19]),
        "rss_bytes": rss,
        "cpu_s": (int(stat[11]) + int(stat[12])) / HERTZ,
        "process_io": usage,
        "cgroup": group if value else None,
        "cgroup_memory_bytes": int(value) if value and value.isdigit() else None,
    }


def board_name(model: str | None) -> str | None:
    match = re.fullmatch(r"Raspberry Pi ([34]) Model B(?: Rev .+)?", model or "")
    return match[1] + "B" if match else None


def temperatures() -> dict[str, float]:
    readings = {}
    for zone in sorted(Path("/sys/class/thermal").glob("thermal_zone*"))[:32]:
        value = read(zone / "temp")
        if value and value.lstrip("-").isdigit():
            readings[zone.name] = int(value) / 1000
    return readings


def totals(services: dict[str, dict]) -> tuple[int | None, int | None]:
    if not services or any(row["state"] != "AVAILABLE" for row in services.values()):
        return None, None
    groups = {
        row["cgroup"]: row["cgroup_memory_bytes"]
        for row in services.values()
        if row["cgroup"] and row["cgroup_memory_bytes"] is not None
    }
    distinct_cgroups = len(groups) == len(services)
    return sum(row["rss_bytes"] for row in services.values()), sum(
        groups.values()
    ) if distinct_cgroups else None


def sqlite_sample(path: Path, *, integrity: bool, role: str) -> dict:
    result: dict[str, Any] = {"bytes": None, "wal_bytes": None, "tables": {}, "last_record": 0}
    try:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            return {**result, "status": "FAIL", "reason": "not_regular_database"}
        result["instance"] = [info.st_dev, info.st_ino]
        result["bytes"] = info.st_size
    except OSError:
        return {**result, "status": "BLOCKED", "reason": "database_missing_or_unreadable"}
    try:
        result["wal_bytes"] = path.with_name(path.name + "-wal").stat().st_size
    except FileNotFoundError:
        result["wal_bytes"] = 0
    except OSError:
        return {**result, "status": "BLOCKED", "reason": "wal_unreadable"}
    try:
        with closing(
            sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=0.1)
        ) as db:
            deadline = time.monotonic() + (1 if integrity else 0.3)
            db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
            names = {
                row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")
            }
            expected = (
                {"events"}
                if role == "runtime"
                else {"receptions", "notices"}
                if role == "station"
                else set()
            )
            if not expected <= names or not names & {"events", "receptions", "notices"}:
                return {**result, "status": "FAIL", "reason": "missing_journal_schema"}
            for table in ("events", "receptions", "notices"):
                if table in names:
                    count, pending, high = db.execute(
                        f"SELECT count(*), count(CASE WHEN NOT confirmed THEN 1 END), max(rowid) FROM {table}"
                    ).fetchone()
                    result["tables"][table] = {"records": count, "pending": pending}
                    result["last_record"] = max(result["last_record"], high or 0)
            if integrity:
                ok = db.execute("PRAGMA integrity_check(1)").fetchone() == ("ok",)
                result["integrity"] = "PASS" if ok else "FAIL"
                if not ok:
                    return {**result, "status": "FAIL", "reason": "sqlite_integrity_check_failed"}
            if "runtime_stats" in names:
                result["counters"] = dict(
                    db.execute(
                        "SELECT name,value FROM runtime_stats WHERE name LIKE 'dropped_%' "
                        "OR name='local_only_oversize'"
                    )
                )
                recent = db.execute(
                    "SELECT value FROM runtime_stats WHERE name='last_write_ms'"
                ).fetchone()
                if recent:
                    result["last_record"] = recent[0]
    except sqlite3.Error as exc:
        code = (getattr(exc, "sqlite_errorcode", 0) or 0) & 255
        if code in {sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB, sqlite3.SQLITE_ERROR}:
            return {**result, "status": "FAIL", "reason": "sqlite_schema_or_content_invalid"}
        return {**result, "status": "BLOCKED", "reason": "sqlite_unavailable_or_check_timed_out"}
    return {**result, "status": "PASS"}


def service_exit(kind: str, target: str) -> dict:
    if kind == "pid":
        return {}
    query = (
        [
            "systemctl",
            "--user",
            "show",
            "-p",
            "NRestarts",
            "-p",
            "ExecMainCode",
            "-p",
            "ExecMainStatus",
            "--",
            target,
        ]
        if kind == "unit"
        else [
            "docker",
            "inspect",
            "--format",
            "NRestarts={{.RestartCount}}\nExecMainStatus={{.State.ExitCode}}\nOOM={{.State.OOMKilled}}",
            "--",
            target,
        ]
    )
    try:
        output = subprocess.check_output(query, text=True, stderr=subprocess.DEVNULL, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return {}
    values: dict[str, int | bool] = {}
    for line in output.splitlines():
        name, _, number = line.partition("=")
        if name in {"NRestarts", "ExecMainCode", "ExecMainStatus"} and number.lstrip("-").isdigit():
            values[name] = int(number)
        if name == "OOM" and number in {"true", "false"}:
            values[name] = number == "true"
    return values


def peripheral_evidence(address: str, key: Path) -> dict:
    url = urlsplit(address)
    host = url.hostname
    if (
        not host
        or url.scheme != "http"
        or not ipaddress.ip_address(host).is_loopback
        or url.username
        or url.password
        or url.path not in ("", "/")
        or url.query
        or url.fragment
        or key.stat().st_mode & 0o077
    ):
        raise ValueError("Require a loopback HTTP diagnostics endpoint and private token file")
    with key.open("rb") as stream:
        token = stream.read(257).strip()
    if not 16 <= len(token) <= 256 or any(not 33 <= byte <= 126 for byte in token):
        raise ValueError("Invalid diagnostics token")
    connection = HTTPConnection(host, url.port or 80, timeout=1)
    try:
        connection.request(
            "GET", "/v1/state", headers={"Authorization": "Bearer " + token.decode()}
        )
        response = connection.getresponse()
        if response.status != 200:
            return {}
        raw = response.read(262_145)
        if len(raw) > 262_144:
            return {}
        view = json.loads(raw)
    finally:
        connection.close()
    if not isinstance(view, dict):
        return {}
    return view


def fresh(timestamp: str | None, maximum: float = 30) -> bool:
    try:
        return (
            0
            <= (datetime.now(UTC) - datetime.fromisoformat(timestamp or "")).total_seconds()
            <= maximum
        )
    except (TypeError, ValueError):
        return False


def ssd_available(device: Path, storage: Path) -> bool:
    try:
        details = device.stat()
        if not stat.S_ISBLK(details.st_mode) or storage.stat().st_dev != details.st_rdev:
            return False
        output = subprocess.check_output(
            ["lsblk", "--noheadings", "--inverse", "--output", "TYPE,TRAN,ROTA", "--", str(device)],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=3,
        )
        return any(line.split() == ["disk", "usb", "0"] for line in output.splitlines())
    except (OSError, subprocess.SubprocessError):
        return False


def read_diagnostics(args) -> dict:
    if args.diagnostics_url:
        try:
            return peripheral_evidence(args.diagnostics_url, args.token_file)
        except (OSError, ValueError, HTTPException, AttributeError, TypeError):
            pass
    return {}


def peripherals(args, document: dict) -> dict:
    view = read_diagnostics(args) if args.require_peripheral else {}
    hardware = view.get("diagnostic_observations", {}).get("hardware", {})
    linux = view.get("source") == "LINUX"
    live = linux and hardware.get("state") == "AVAILABLE" and fresh(hardware.get("observed_at"))
    serial = view.get("hardware", {}).get("serial_input", {}) if live else {}
    gnss = serial.get("gnss", {})
    camera = view.get("camera_capabilities", {}) if linux else {}
    media = view.get("media", {})
    predicates = {
        "serial": serial.get("state") == "AVAILABLE" and serial.get("bytes", 0) > 0,
        "gnss": gnss.get("source") == "LINUX_SERIAL_NMEA" and gnss.get("validity") == "valid",
        "camera": camera.get("state") == "AVAILABLE"
        and bool(camera.get("formats"))
        and fresh(camera.get("observed_at")),
        "ssd": bool(args.ssd and ssd_available(args.ssd, args.storage)),
        "media": media.get("state") == "AVAILABLE" and fresh(media.get("observed_at")),
    }
    # Keep the source class, never the device identifier, endpoint or position.
    evidence = {}
    for name in args.require_peripheral:
        result = "PASS" if predicates[name] else "BLOCKED"
        check = document["checks"].get("serial" if name == "gnss" else name, {})
        if check.get("status") in {"BLOCKED", "FAIL"}:
            result = check["status"]
        evidence[name] = {"status": result}
    if "gnss" in evidence:
        evidence["gnss"]["date_known"] = bool(gnss.get("captured_at"))
        evidence["gnss"]["vertical_datum"] = (
            "MSL" if gnss.get("vertical_datum") == "MSL" else "UNKNOWN"
        )
    if "media" in evidence:
        origin = media.get("source")
        evidence["media"]["source_class"] = (
            origin if origin in {"recorded", "rtsp", "MOCK"} else "UNKNOWN"
        )
    return evidence


def process_binding(pid: int, program: Path | None, config: Path | None) -> dict:
    try:
        with (Path("/proc") / str(pid) / "cmdline").open("rb") as stream:
            args = stream.read(8192).decode(errors="replace").strip("\x00").split("\x00")
    except OSError:
        return {"role": "unknown"}
    bin_names = {Path(name).name for name in args[:3]}
    config_match = False
    role = "unknown"
    if "ofn-edge" in bin_names or "ofn_edge.cli" in bin_names:
        role = "runtime"
        if "--config" in args and config:
            offset = args.index("--config") + 1
            if offset < len(args):
                selected = Path(args[offset])
                if not selected.is_absolute():
                    try:
                        selected = (Path("/proc") / str(pid) / "cwd").resolve(
                            strict=True
                        ) / selected
                    except OSError:
                        selected = Path("/")
                config_match = selected.resolve() == config.resolve()
    elif "ofn_mavlink.station" in bin_names:
        role = "station"
    elif bin_names & {"mosquitto"}:
        role = "broker"
    elif bin_names & {"mediamtx", "ffmpeg", "gst-launch-1.0"}:
        role = "media"
    # Python's venv launcher resides in the release recorded in the script shebang.
    # Compare its parent directory, without resolving the python symlink to system Python.
    requested = Path(args[0])
    matches = bool(
        program
        and requested.is_absolute()
        and requested.parent.resolve() == program.resolve().parent
    )
    return {"role": role, "release_matches": matches, "config_matches": config_match}


def config_digest(path: Path | None) -> str | None:
    try:
        return digest_file(path) if path else None
    except OSError:
        return None


def reference_check(board: dict, requested: str) -> tuple[bool, str]:
    memory = board["memory_bytes_visible"] or 0
    low, high = (
        (700_000_000, 1_100_000_000) if requested == "3B" else (7_000_000_000, 9_000_000_000)
    )
    model = board_name(board["model"])
    match = (
        model == requested
        and low <= memory <= high
        and board["architecture"] == "aarch64"
        and board["pi_image"]
        and board["os_release"]["ID"] in {"debian", "raspbian"}
    )
    return match, "PASS" if match else "FAIL" if model else "NOT_RUN"


def service_samples(args, targets, previous, elapsed: float) -> dict:
    values = {}
    for name, (kind, target) in targets.items():
        pid = pid_for(kind, target)
        row = proc_sample(pid)
        row.update(process_binding(pid, args.program, args.config))
        row["service_exit"] = service_exit(kind, target)
        last = previous.get(name, {})
        if (
            last.get("pid") == pid
            and row.get("start_ticks") is not None
            and row["start_ticks"] == last.get("start_ticks")
            and elapsed > last["tick"]
        ):
            row["cpu_pct_of_one_core"] = round(
                100 * (row["cpu_s"] - last["cpu_s"]) / (elapsed - last["tick"]), 2
            )
        values[name] = row
        previous[name] = row | {"tick": elapsed}
    return values


def record(stream, document: dict) -> None:
    stream.write(json.dumps(document, allow_nan=False) + "\n")
    stream.flush()


def markdown(path: Path, report: dict) -> None:
    lines = [
        "# OpenFieldNet edge acceptance",
        "",
        f"Level {report['level']} · **{report['status']}**",
        "",
        f"UTC {report['started_at']} – {report['finished_at']}",
        "",
        "| Dimension | Result |",
        "| --- | --- |",
    ]
    for name, value in report["acceptance"].items():
        lines.append(f"| {name} | {value['status']} |")
    for name in (
        "samples",
        "rss_peak_bytes",
        "cpu_peak_sample_pct_of_one_core",
        "process_restarts",
        "database_changes",
        "workload",
    ):
        if name in report:
            lines.append(f"| {name} | `{json.dumps(report[name])}` |")
    with path.open("x", encoding="utf-8") as output:
        output.write("\n".join(lines) + "\n")


def measure(args, targets: dict) -> dict:
    board = identity()
    match, reference = reference_check(board, args.reference)
    mode = (
        "CLOUD_SMOKE" if args.smoke_seconds else "PHYSICAL_REFERENCE" if match else "NON_REFERENCE"
    )
    precheck = preflight(args.config, args.bundle, args.storage, args.program)
    precheck["checks"]["reference"] = {
        "status": reference,
        "detail": "reference board and capacity",
    }
    db_paths = {name: Path(path) for name, path in args.database}
    service_roles = {label: "runtime" for label in targets}
    for role in ("station", "broker", "media"):
        for name in getattr(args, role):
            service_roles[name] = role
    if "runtime" in service_roles.values():
        db_paths.setdefault("runtime", args.storage / "edge.db")
        if args.config and precheck["checks"]["configuration"]["status"] == "PASS":
            with args.config.open("rb") as stream:
                configured = tomllib.load(stream).get("storage", {}).get("directory")
            if (
                not configured
                or (args.config.absolute().parent / configured / "edge.db").resolve()
                != db_paths["runtime"].resolve()
            ):
                precheck["checks"]["configuration"] = {
                    "status": "FAIL",
                    "detail": "runtime database does not match configuration",
                }
    if "station" in service_roles.values():
        db_paths.setdefault("station", args.storage / "station.db")
    duration = (
        args.smoke_seconds
        or (args.short_seconds if args.level == 3 else HOURS[args.reference] * 3600)
        if args.level >= 3
        else 0
    )
    env = ["architecture", "board", "python", "memory", "disk_free", "account", "storage_access"]
    if args.unit:
        env.append("systemd")
    header = {
        "schema": SCHEMA,
        "kind": "environment",
        "hardware": board,
        "reference": args.reference,
        "mode": mode,
        "level": args.level,
        "started_at": datetime.now(UTC).isoformat(),
        "preflight": precheck,
        "sample_interval_s": args.interval,
        "required_duration_s": duration,
        "service_kinds": {label: item[0] for label, item in targets.items()},
        "required_services": service_roles,
        "required_databases": sorted(db_paths),
        "environment_checks": env,
        "requested_peripherals": list(args.require_peripheral),
        "peripherals": peripherals(args, precheck),
    }
    sampled = SamplingEvidence(header)
    previous: dict[str, dict] = {}
    done = None
    with args.output.open("x", encoding="utf-8") as output:
        record(output, header)
        if (match or board_name(board["model"]) or args.smoke_seconds) and args.level in (1, 3, 4):
            begun = time.monotonic()
            deadline = begun + duration
            next_turn = begun
            while True:
                tick = time.monotonic()
                last = tick >= deadline
                elapsed = round(tick - begun, 4)
                values = service_samples(args, targets, previous, elapsed)
                disk = shutil.disk_usage(args.storage)
                diagnostics = (
                    read_diagnostics(args)
                    if precheck["configuration_features"].get("mqtt_archive")
                    else {}
                )
                sample = {
                    "kind": "sample",
                    "sequence": sampled.samples,
                    "at": datetime.now(UTC).isoformat(),
                    "elapsed_s": elapsed,
                    "services": values,
                    "service_cgroups_bytes": totals(values)[1],
                    "temperature_c": temperatures(),
                    "disk_free_bytes": disk.free,
                    "disk_used_bytes": disk.used,
                    "configuration_sha256": config_digest(args.config),
                    "mqtt_archive_connected": (
                        diagnostics.get("connectivity", {}).get("mqtt") == "CONNECTED"
                        and fresh(diagnostics.get("observed_at"))
                    ),
                    "databases": {
                        label: sqlite_sample(
                            path, integrity=last or not sampled.samples, role=label
                        )
                        for label, path in db_paths.items()
                    },
                }
                sampled.add(sample)
                record(output, sample)
                if last:
                    break
                next_turn = min(deadline, max(next_turn + args.interval, time.monotonic()))
                time.sleep(max(0, next_turn - time.monotonic()))
        endcheck = preflight(args.config, args.bundle, args.storage, args.program)
        done = {
            "kind": "end",
            "at": datetime.now(UTC).isoformat(),
            "configuration_sha256": endcheck["configuration_sha256"],
            "package": endcheck["package"],
            "package_status": endcheck["checks"]["installed_provenance"]["status"],
            "configuration_status": endcheck["checks"]["configuration"]["status"],
            "peripherals": peripherals(args, endcheck)
            if args.level >= 3
            else header["peripherals"],
        }
        record(output, done)
        conclusion = sampled.summary(done)
        record(output, conclusion)
    return conclusion


class EvidenceMismatch(ValueError):
    """A bounded public explanation when the supplied evidence identity differs."""


def import_evidence(args) -> dict:
    expected = verify(args.bundle)
    identity = package_identity(args.bundle, expected)
    if expected["schema"] not in (2, 3):
        raise ValueError("Import requires a versioned candidate")
    with args.import_report.open("rb") as evidence:

        def entries():
            while line := evidence.readline(262145):
                if len(line) > 262144:
                    raise ValueError("Oversized evidence record")
                yield json.loads(line)

        rows = entries()
        header = next(rows, None)
        if not header or header.get("kind") != "environment" or header.get("schema") != SCHEMA:
            raise ValueError("Unrecognized acceptance report")
        if header["reference"] != args.reference:
            raise EvidenceMismatch("selected reference board differs")
        if header["mode"] not in {"PHYSICAL_REFERENCE", "CLOUD_SMOKE", "NON_REFERENCE"}:
            raise ValueError("Unknown evidence mode")
        if header["level"] not in range(5):
            raise ValueError("Unknown evidence level")
        board_match, board_status = reference_check(header["hardware"], args.reference)
        header["environment_checks"] = sorted(
            set(header["environment_checks"])
            | {
                "architecture",
                "board",
                "python",
                "memory",
                "disk_free",
                "account",
                "storage_access",
            }
        )
        header["preflight"]["checks"]["reference"] = {"status": board_status}
        if header["mode"] == "PHYSICAL_REFERENCE" and not board_match:
            header["preflight"]["checks"]["reference"] = {"status": "FAIL"}
        supplied = header["preflight"].get("package") or {}
        if any(supplied.get(key) != value for key, value in identity.items()):
            raise EvidenceMismatch("package provenance does not match the supplied candidate")
        if header["preflight"].get("configuration_sha256") != config_digest(args.config):
            raise EvidenceMismatch(
                "configuration SHA-256 does not match the supplied configuration"
            )
        header["preflight"]["package"] = {
            **identity,
            "installed_python": supplied.get("installed_python"),
            "features": supplied.get("features"),
        }
        sampled = SamplingEvidence(header)
        ended = None
        summary_seen = False
        for row in rows:
            if summary_seen:
                raise ValueError("Unexpected record after summary")
            if row["kind"] == "sample" and ended is None:
                sampled.add(row)
            elif row["kind"] == "end" and ended is None:
                ended = row
            elif row["kind"] == "summary" and ended is not None:
                summary_seen = True
            else:
                raise ValueError("Invalid evidence record order")
    evaluated = sampled.summary(ended)
    # Imported attachments can be inspected by the owner. Keep only their content
    # fingerprints here, never journal lines, paths, credentials or coordinates.
    attachments = {
        label: {"sha256": digest_file(Path(path)), "bytes": Path(path).stat().st_size}
        for label, path in args.attachment
    }
    safe = {
        key: evaluated[key]
        for key in (
            "schema",
            "level",
            "status",
            "mode",
            "reference",
            "reference_test_complete",
            "configuration_sha256",
            "samples",
            "duration_s",
            "missing_sample_gaps",
            "aggregate_cgroups_peak_bytes",
        )
    }
    safe["acceptance"] = {
        name: {"status": result["status"]} for name, result in evaluated["acceptance"].items()
    }
    for dimension, detail in (("database_integrity", "databases"), ("peripheral", "devices")):
        values = evaluated["acceptance"][dimension].get(detail)
        if values is not None:
            safe["acceptance"][dimension][detail] = values
    # Aggregate numbers only. Local process labels may identify a user or service.
    for metric in ("rss_peak_bytes", "cpu_peak_sample_pct_of_one_core"):
        safe[metric] = max(evaluated[metric].values(), default=None)
    safe["temperature_peak_c"] = max(evaluated["temperature_high_range_c"], default=None)
    safe["restart_count"] = sum(evaluated["process_restarts"].values())
    safe["missing_service_samples"] = evaluated["missing_service_samples"]
    safe["package"] = identity
    safe["source_sha256"] = digest_file(args.import_report)
    safe["attachments"] = attachments
    safe["started_at"] = datetime.fromisoformat(evaluated["started_at"]).isoformat()
    safe["finished_at"] = datetime.fromisoformat(evaluated["finished_at"]).isoformat()
    safe["model"] = board_name(header["hardware"]["model"])
    with args.output.open("x", encoding="utf-8") as output:
        record(output, safe)
    return safe


def main() -> None:
    cli = argparse.ArgumentParser()
    cli.add_argument("--reference", choices=("3B", "4B"), required=True)
    cli.add_argument("--pid", action="append", type=named_target, default=[])
    cli.add_argument("--unit", action="append", type=named_target, default=[])
    cli.add_argument("--container", action="append", type=named_target, default=[])
    cli.add_argument("--storage", type=Path)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--interval", type=float, default=60)
    cli.add_argument("--smoke-seconds", type=float)
    cli.add_argument("--level", type=int, choices=range(5), default=4)
    cli.add_argument("--short-seconds", type=float, default=300)
    cli.add_argument("--markdown", type=Path)
    cli.add_argument("--bundle", type=Path)
    cli.add_argument("--config", type=Path)
    cli.add_argument("--program", type=Path)
    cli.add_argument("--database", type=named_target, action="append", default=[])
    cli.add_argument("--diagnostics-url")
    cli.add_argument("--token-file", type=Path)
    for component in ("station", "broker", "media"):
        cli.add_argument(f"--{component}", action="append", default=[], metavar="SERVICE_LABEL")
    cli.add_argument(
        "--require-peripheral",
        action="append",
        default=[],
        choices=PERIPHERALS,
    )
    cli.add_argument("--ssd", type=Path)
    cli.add_argument("--import-report", type=Path)
    cli.add_argument("--attachment", action="append", type=named_target, default=[])

    args = cli.parse_args()
    targets = {}
    for kind in ("pid", "unit", "container"):
        for label, spec in getattr(args, kind):
            if label in targets or (kind == "pid" and (not spec.isdigit() or int(spec) <= 0)):
                cli.error("duplicate target label or invalid PID")
            targets[label] = (kind, spec)
    declared = args.station + args.broker + args.media
    if args.import_report and (not args.bundle or not args.config):
        cli.error("Report import requires the expected bundle and configuration")
    if not args.import_report and not args.storage:
        cli.error("Collection requires --storage")
    if (
        (not args.import_report and args.level >= 3 and not targets)
        or set(declared) - targets.keys()
        or len(set(declared)) != len(declared)
        or len(targets) > 16
        or len(args.database) > 14
        or len(dict(args.database)) != len(args.database)
        or len(dict(args.attachment)) != len(args.attachment)
        or ("ssd" in args.require_peripheral and not args.ssd)
        or (args.level == 3 and not args.smoke_seconds and args.short_seconds < 300)
        or bool(args.diagnostics_url) != bool(args.token_file)
        or not 1 <= args.short_seconds <= 3600
        or not 0.25 <= args.interval <= 600
        or (args.smoke_seconds is not None and not 0.25 <= args.smoke_seconds <= 60)
    ):
        cli.error("provide valid targets, sample interval and smoke duration")
    os.umask(0o077)
    try:
        summary = import_evidence(args) if args.import_report else measure(args, targets)
        markdown(args.markdown or args.output.with_suffix(".md"), summary)
        print(json.dumps(summary, indent=2))
        if summary["status"] in {"FAIL", "BLOCKED"}:
            cli.exit(2)
    except EvidenceMismatch as exc:
        cli.exit(2, f"Evidence import rejected: {exc}\n")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        if args.import_report:
            cli.exit(2, "Evidence import rejected: input is unreadable, incomplete or mismatched\n")
        cli.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()

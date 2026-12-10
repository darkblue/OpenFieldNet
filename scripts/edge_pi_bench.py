"""Sample a reference board without changing services or device settings."""

import argparse
import ipaddress
import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import time
from contextlib import closing
from datetime import UTC, datetime
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from edge_install import preflight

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
    return {
        "model": read(Path("/proc/device-tree/model")),
        "architecture": platform.machine(),
        "os_release": platform.freedesktop_os_release(),
        "pi_image": read(Path("/etc/rpi-issue")),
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


def sqlite_sample(path: Path) -> dict:
    result: dict[str, Any] = {"bytes": None, "wal_bytes": None, "tables": {}}
    try:
        result["bytes"] = path.stat().st_size
    except OSError:
        return {**result, "status": "NOT_RUN"}
    try:
        result["wal_bytes"] = path.with_name(path.name + "-wal").stat().st_size
    except OSError:
        result["wal_bytes"] = 0
    try:
        with closing(
            sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=0.075)
        ) as db:
            deadline = time.monotonic() + 0.2
            db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
            names = {
                row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")
            }
            for table in ("events", "receptions", "notices"):
                if table in names:
                    count, pending = db.execute(
                        f"SELECT count(*), count(CASE WHEN NOT confirmed THEN 1 END) FROM {table}"
                    ).fetchone()
                    result["tables"][table] = {"records": count, "pending": pending}
            if "runtime_stats" in names:
                result["counters"] = dict(
                    db.execute(
                        "SELECT name,value FROM runtime_stats WHERE name LIKE 'dropped_%' "
                        "OR name='local_only_oversize'"
                    )
                )
    except sqlite3.Error:
        return {**result, "status": "BLOCKED"}
    return {**result, "status": "PASS" if result["tables"] else "NOT_APPLICABLE"}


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
        view = json.loads(response.read(262_145))
    finally:
        connection.close()
    if view.get("source") != "LINUX" or not isinstance(view.get("hardware"), dict):
        return {}
    serial = view["hardware"].get("serial_input", {})
    camera = view.get("camera_capabilities", {})
    gnss = serial.get("gnss", {})
    return {
        "serial": {
            "state": serial.get("state"),
            "bytes_received": serial.get("bytes", 0),
            "gnss_validity": gnss.get("validity"),
            "gnss_invalid_sentences": gnss.get("invalid_sentences"),
        },
        "camera": {"state": camera.get("state"), "format_count": len(camera.get("formats", []))},
        "hardware_observed_at": view.get("diagnostic_observations", {})
        .get("hardware", {})
        .get("observed_at"),
    }


def assess(args, targets, precheck, reference_matches: bool) -> dict:
    checks = precheck["checks"]
    if args.level == 2 and args.diagnostics_url:
        try:
            precheck["peripherals"] = peripheral_evidence(args.diagnostics_url, args.token_file)
        except (OSError, ValueError, HTTPException, AttributeError, TypeError):
            precheck["peripherals"] = {}
    status, detail = "NOT_RUN", "physical reference did not run"
    if reference_matches:
        if args.level == 0:
            bad = (
                any(c["status"] in {"BLOCKED", "FAIL"} for c in checks.values())
                or checks["configuration"]["status"] != "PASS"
                or checks["bundle"]["status"] != "PASS"
            )
            status, detail = ("BLOCKED" if bad else "PASS"), "deployment checks"
        elif args.level == 1:
            states = [proc_sample(pid_for(kind, spec))["state"] for kind, spec in targets.values()]
            valid = checks["configuration"]["status"] == "PASS" and bool(states)
            status, detail = (
                ("PASS" if valid and all(v == "AVAILABLE" for v in states) else "BLOCKED"),
                "configuration and running services",
            )
        elif args.level == 2:
            evidence = precheck.get("peripherals", {})
            applicable = {
                key for key in ("camera", "serial") if checks.get(key, {}).get("status") == "PASS"
            }
            active = set()
            if evidence.get("serial", {}).get("bytes_received", 0) > 0:
                active.add("serial")
            if evidence.get("camera", {}).get("format_count", 0) > 0:
                active.add("camera")
            if all(
                checks.get(key, {}).get("status") == "NOT_APPLICABLE"
                for key in ("camera", "serial")
            ):
                status = "NOT_APPLICABLE"
            else:
                blocked = any(
                    checks.get(key, {}).get("status") == "BLOCKED" for key in ("camera", "serial")
                )
                status = (
                    "PASS" if applicable and applicable <= active and not blocked else "BLOCKED"
                )
            detail = "selected device evidence; hotplug and physical driver validation recorded separately"
    if args.level >= 3:
        status, detail = "BLOCKED", "reference model or OS did not match"
    result = {
        "kind": "summary",
        "level": args.level,
        "status": status,
        "detail": detail,
        "started_at": datetime.now(UTC).isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "physical_reference_matches": reference_matches,
        "reference_test_complete": False,
        **precheck,
    }
    with args.output.open("x", encoding="utf-8") as output:
        output.write(json.dumps(result) + "\n")
    return result


def markdown(path: Path, report: dict) -> None:
    lines = [
        "# OpenFieldNet edge acceptance",
        "",
        f"Level {report['level']} · **{report['status']}**",
        "",
        f"UTC {report['started_at']} – {report['finished_at']}",
        "",
        "| Check | Result |",
        "| --- | --- |",
    ]
    for name, value in report.get("checks", {}).items():
        lines.append(f"| {name} | {value['status']} |")
    for name in (
        "samples",
        "rss_peak_bytes",
        "cpu_peak_sample_pct_of_one_core",
        "process_restarts",
        "database_changes",
        "pi3_memory_targets_met",
    ):
        if name in report:
            lines.append(f"| {name} | `{json.dumps(report[name])}` |")
    with path.open("x", encoding="utf-8") as output:
        output.write("\n".join(lines) + "\n")


def measure(args, targets) -> dict:
    board = identity()
    memory = board["memory_bytes_visible"] or 0
    memory_range = (
        (700_000_000, 1_100_000_000) if args.reference == "3B" else (7_000_000_000, 9_000_000_000)
    )
    duration = (
        args.smoke_seconds if args.smoke_seconds else (24 if args.reference == "3B" else 72) * 3600
    )
    reference_matches = (
        board_name(board["model"]) == args.reference
        and memory_range[0] <= memory <= memory_range[1]
        and board["architecture"] == "aarch64"
        and bool(board["pi_image"])
    )
    precheck = preflight(args.config, args.bundle, args.storage, args.program)
    if args.level <= 2 or (not reference_matches and not args.smoke_seconds):
        return assess(args, targets, precheck, reference_matches)
    if args.level == 3 and not args.smoke_seconds:
        duration = args.short_seconds
    started_at = datetime.now(UTC).isoformat()
    first_database: dict[str, dict] = {}
    service_counts: dict[str, int] = {}
    instances: dict[str, tuple[int, int]] = {}
    begun = time.monotonic()
    previous: dict[str, dict] = {}
    peaks: dict[str, int] = {}
    cpu_peaks: dict[str, float] = {}
    restarts: dict[str, int] = {}
    rss_samples: dict[str, list[int]] = {}
    cpu_samples: dict[str, list[float]] = {}
    first_disk = shutil.disk_usage(args.storage).used
    aggregate_peak = None
    missing = 0
    samples = 0
    with args.output.open("x", encoding="utf-8") as stream:
        stream.write(
            json.dumps(
                {
                    "kind": "environment",
                    **board,
                    "requested_profile": args.reference,
                    "mode": "CLOUD_SMOKE" if args.smoke_seconds else "PHYSICAL_REFERENCE",
                    "started_at": started_at,
                    "preflight": precheck,
                    "duration_s": duration,
                    "sample_interval_s": args.interval,
                }
            )
            + "\n"
        )
        while True:
            tick = time.monotonic() - begun
            values = {}
            for label, (kind, spec) in targets.items():
                row = proc_sample(pid_for(kind, spec))
                service = service_exit(kind, spec)
                row["service_exit"] = service
                if "NRestarts" in service:
                    service_counts.setdefault(label, service["NRestarts"])
                    restarts[label] = max(
                        restarts.get(label, 0), service["NRestarts"] - service_counts[label]
                    )
                last = previous.get(label)
                if (
                    last
                    and row.get("start_ticks") is not None
                    and row.get("start_ticks") == last.get("start_ticks")
                ):
                    usage = (row["cpu_s"] - last["cpu_s"]) / max(tick - last["tick"], 0.001)
                    row["cpu_pct_of_one_core"] = round(usage * 100, 2)
                    cpu_peaks[label] = max(cpu_peaks.get(label, 0.0), row["cpu_pct_of_one_core"])
                    cpu_samples.setdefault(label, []).append(row["cpu_pct_of_one_core"])
                if row["state"] == "AVAILABLE":
                    instance = (row["pid"], row["start_ticks"])
                    if (
                        label in instances
                        and instances[label] != instance
                        and "NRestarts" not in service
                    ):
                        restarts[label] = restarts.get(label, 0) + 1
                    instances[label] = instance
                    rss_samples.setdefault(label, []).append(row["rss_bytes"])
                    peaks[label] = max(peaks.get(label, 0), row["rss_bytes"])
                values[label] = row
                previous[label] = row | {"tick": tick}
            _, aggregate = totals(values)
            if aggregate is not None:
                aggregate_peak = max(aggregate or 0, aggregate)
            missing += int(
                any(row["state"] != "AVAILABLE" for row in values.values()) or aggregate is None
            )
            disk = shutil.disk_usage(args.storage)
            db_paths = {"runtime": args.storage / "edge.db", **dict(args.database)}
            databases = {label: sqlite_sample(Path(path)) for label, path in db_paths.items()}
            if not first_database:
                first_database = databases
            stream.write(
                json.dumps(
                    {
                        "kind": "sample",
                        "at": datetime.now(UTC).isoformat(),
                        "elapsed_s": round(tick, 3),
                        "services": values,
                        "service_cgroups_bytes": aggregate,
                        "temperature_c": temperatures(),
                        "disk_free_bytes": disk.free,
                        "disk_used_bytes": disk.used,
                        "databases": databases,
                    }
                )
                + "\n"
            )
            stream.flush()
            samples += 1
            if tick >= duration:
                break
            time.sleep(min(args.interval, max(0, duration - (time.monotonic() - begun))))
        complete = (
            not args.smoke_seconds
            and reference_matches
            and not missing
            and not any(restarts.values())
            and any(db["status"] == "PASS" for db in databases.values())
        )
        targets_met = None
        if complete and args.reference == "3B" and peaks and aggregate_peak is not None:
            targets_met = max(peaks.values()) <= 150_000_000 and aggregate_peak <= 350_000_000
        final = {
            "kind": "summary",
            "level": args.level,
            "status": "NOT_RUN"
            if args.smoke_seconds
            else "FAIL"
            if targets_met is False or any(restarts.values())
            else "PASS"
            if complete
            else "BLOCKED",
            "started_at": started_at,
            "finished_at": datetime.now(UTC).isoformat(),
            "mode": "CLOUD_SMOKE" if args.smoke_seconds else "PHYSICAL_REFERENCE",
            "package": precheck["package"],
            "configuration_version": precheck["configuration_version"],
            "samples": samples,
            "duration_s": round(time.monotonic() - begun, 3),
            "physical_reference_matches": reference_matches,
            "reference_test_complete": bool(complete and args.level == 4),
            "database_changes": {
                label: {
                    key: report[key] - first_database[label][key]
                    if report[key] is not None and first_database[label][key] is not None
                    else None
                    for key in ("bytes", "wal_bytes")
                }
                for label, report in databases.items()
            },
            "databases_final": databases,
            "rss_peak_bytes": peaks,
            "cpu_peak_sample_pct_of_one_core": cpu_peaks,
            "rss_mean_bytes": {key: round(sum(seq) / len(seq)) for key, seq in rss_samples.items()},
            "cpu_mean_sample_pct_of_one_core": {
                key: round(sum(seq) / len(seq), 2) for key, seq in cpu_samples.items()
            },
            "filesystem_used_growth_bytes": disk.used - first_disk,
            "process_restarts": restarts,
            "aggregate_cgroups_peak_bytes": aggregate_peak,
            "missing_or_shared_cgroup_samples": missing,
            "pi3_memory_targets_met": targets_met,
        }
        stream.write(json.dumps(final) + "\n")
    return final


def main() -> None:
    cli = argparse.ArgumentParser()
    cli.add_argument("--reference", choices=("3B", "4B"), required=True)
    cli.add_argument("--pid", action="append", type=named_target, default=[])
    cli.add_argument("--unit", action="append", type=named_target, default=[])
    cli.add_argument("--container", action="append", type=named_target, default=[])
    cli.add_argument("--storage", type=Path, required=True)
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

    args = cli.parse_args()
    targets = {}
    for kind in ("pid", "unit", "container"):
        for label, spec in getattr(args, kind):
            if label in targets or (kind == "pid" and (not spec.isdigit() or int(spec) <= 0)):
                cli.error("duplicate target label or invalid PID")
            targets[label] = (kind, spec)
    if (
        (args.level >= 3 and not targets)
        or bool(args.diagnostics_url) != bool(args.token_file)
        or not 1 <= args.short_seconds <= 3600
        or not 0.25 <= args.interval <= 600
        or (args.smoke_seconds is not None and not 0.25 <= args.smoke_seconds <= 60)
    ):
        cli.error("provide valid targets, sample interval and smoke duration")
    os.umask(0o077)
    try:
        summary = measure(args, targets)
        markdown(args.markdown or args.output.with_suffix(".md"), summary)
        print(json.dumps(summary, indent=2))
        if summary["status"] in {"FAIL", "BLOCKED"}:
            cli.exit(2)
    except (OSError, ValueError) as exc:
        cli.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()

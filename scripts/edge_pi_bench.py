"""Sample a reference board without changing services or device settings."""

import argparse
import json
import os
import platform
import re
import shutil
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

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
    if not reference_matches and not args.smoke_seconds:
        raise ValueError("Use --smoke-seconds outside the selected physical Raspberry Pi reference")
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
                    if (
                        last
                        and last["state"] == "AVAILABLE"
                        and row["start_ticks"] != last["start_ticks"]
                    ):
                        restarts[label] = restarts.get(label, 0) + 1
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
                    }
                )
                + "\n"
            )
            stream.flush()
            samples += 1
            if tick >= duration:
                break
            time.sleep(min(args.interval, max(0, duration - (time.monotonic() - begun))))
        complete = not args.smoke_seconds and reference_matches and not missing and not restarts
        targets_met = None
        if complete and args.reference == "3B" and peaks and aggregate_peak is not None:
            targets_met = max(peaks.values()) <= 150_000_000 and aggregate_peak <= 350_000_000
        final = {
            "kind": "summary",
            "samples": samples,
            "duration_s": round(time.monotonic() - begun, 3),
            "physical_reference_matches": reference_matches,
            "reference_test_complete": bool(complete),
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
    args = cli.parse_args()
    targets = {}
    for kind in ("pid", "unit", "container"):
        for label, spec in getattr(args, kind):
            if label in targets or (kind == "pid" and (not spec.isdigit() or int(spec) <= 0)):
                cli.error("duplicate target label or invalid PID")
            targets[label] = (kind, spec)
    if (
        not targets
        or not 0.25 <= args.interval <= 600
        or (args.smoke_seconds is not None and not 0.25 <= args.smoke_seconds <= 60)
    ):
        cli.error("provide valid targets, sample interval and smoke duration")
    os.umask(0o077)
    try:
        print(json.dumps(measure(args, targets), indent=2))
    except (OSError, ValueError) as exc:
        cli.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()

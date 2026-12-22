"""Plan independent passive recorders and report unattended boot evidence."""

import argparse
import json
import os
import pwd
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from . import acquisition as ac
from .config import load as edge_config
from .protocols import SERIAL_PROTOCOLS
from .provenance import PROCESS, config_digest

PRESETS = {"gnss": 115200, "crsf": 420000, "mavlink": 115200}
SESSION_START = "8d45620c1a4348dbb17410da57c60c66"


def allocations(edge, assignments: list[str]) -> dict:
    if edge.node_id in {"pi4-fixed", "node-example", "robot-sample", "station-sample"}:
        raise ValueError("assign an explicit node ID unique to this board")
    result = {}
    devices = {edge.serial.resolve()} if edge.serial else set()
    roots = {edge.state.resolve()}
    for assignment in assignments:
        match = re.fullmatch(r"(gnss|crsf|mavlink)=(/[^,]+)(?:,([0-9]+))?", assignment)
        if not match:
            raise ValueError("use protocol=/dev/serial/by-id/NAME[,baud]")
        protocol, device, baud = match.groups()
        if protocol in result or not ac.valid_path(device):
            raise ValueError("invalid or repeated recorder binding")
        baud = int(baud) if baud else PRESETS[protocol]
        if baud not in (ac.CRSF_BAUD if protocol == "crsf" else ac.BAUD):
            raise ValueError("unsupported recorder baud")
        destination = Path(device).resolve()
        root = ac.default_state(protocol)
        if destination in devices or any(
            root.is_relative_to(p) or p.is_relative_to(root) for p in roots
        ):
            raise ValueError("recorders must have independent serial devices and storage")
        devices.add(destination)
        roots.add(root)
        config = ac.config_path(protocol)
        if config.is_symlink():
            raise ValueError("configuration cannot be a symlink")
        if config.exists():
            existing = ac.load(config, protocol)
            receiver = existing["receiver"]
            if (
                existing["node_id"] != edge.node_id
                or existing["root"] != root
                or receiver["device"] != device
                or receiver["baudrate"] != baud
                or not receiver["enabled"]
            ):
                raise ValueError(f"review existing {protocol} configuration before provisioning")
        result[protocol] = {
            "device": device,
            "baudrate": baud,
            "config": str(config),
            "state": str(root),
            "unit": f"ofn-{protocol}{ac.suffix()}.service",
            "present": destination.exists(),
            "readable": os.access(destination, os.R_OK),
            "existing": config.exists(),
        }
    # Include unselected enabled configs in the physical alias check.
    for protocol in set(SERIAL_PROTOCOLS) - result.keys():
        config = ac.config_path(protocol)
        if config.exists():
            existing = ac.load(config, protocol)
            receiver = existing["receiver"]
            if receiver["enabled"] and Path(receiver["device"]).resolve() in devices:
                raise ValueError(f"serial alias already bound to {protocol}")
    return result


def command(*args) -> str:
    return subprocess.check_output(args, text=True, stderr=subprocess.DEVNULL, timeout=12).strip()


def linger() -> str:
    try:
        return command("loginctl", "show-user", str(os.getuid()), "-p", "Linger", "--value")
    except (OSError, subprocess.SubprocessError):
        return "UNKNOWN"


def first_login_ns() -> int | None:
    try:
        text = command(
            "journalctl",
            "--boot",
            "--no-pager",
            "--output=json",
            f"MESSAGE_ID={SESSION_START}",
            f"USER_ID={pwd.getpwuid(os.getuid()).pw_name}",
            "_UID=0",
            "_SYSTEMD_UNIT=systemd-logind.service",
        )
        return min(
            int(json.loads(line)["__MONOTONIC_TIMESTAMP"]) * 1000 for line in text.splitlines()
        )
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return None


def service_properties(unit: str) -> dict:
    try:
        raw = command(
            "systemctl",
            "--user",
            "show",
            unit,
            "-p",
            "ActiveState,UnitFileState,ExecMainStartTimestampMonotonic,MainPID,FragmentPath,NRestarts",
        )
        return dict(line.split("=", 1) for line in raw.splitlines() if "=" in line)
    except (OSError, subprocess.SubprocessError):
        return {}


def boot_report(assignments: dict) -> dict:
    login = first_login_ns()
    board = PROCESS.model
    physical = (
        os.uname().machine == "aarch64" and isinstance(board, str) and "Raspberry Pi" in board
    )
    lingering = linger()
    uptime = None
    for line in Path("/proc/stat").read_text().splitlines():
        if line.startswith("btime "):
            uptime = datetime.fromtimestamp(int(line.split()[1]), UTC).isoformat()
            break
    evidence = {}
    for name, target in assignments.items():
        properties = service_properties(target["unit"])
        snapshot = ac.snapshot(Path(target["state"]), name)
        launched = int(properties.get("ExecMainStartTimestampMonotonic", 0)) * 1000
        valid = snapshot.get("process_first_valid_frame_ns") or snapshot.get("first_valid_frame_ns")
        durable = snapshot.get("process_first_valid_durable_evidence_ns") or snapshot.get(
            "first_valid_durable_evidence_ns"
        )
        build = PROCESS.observe(name, None)["installed_package"]
        identity = (
            build
            and snapshot.get("build") == build
            and snapshot.get("config_sha256") == config_digest(Path(target["config"]))
            and str(snapshot.get("pid")) == properties.get("MainPID")
        )
        evidence[name] = {
            "service": properties,
            "config_sha256": snapshot.get("config_sha256"),
            "node_id": snapshot.get("node_id"),
            "session_id": snapshot.get("session_id"),
            "running_build": snapshot.get("build"),
            "installed_build": build,
            "fresh": snapshot.get("fresh"),
            "service_started_monotonic_ns": launched or None,
            "first_valid_frame_ns": valid,
            "first_valid_durable_evidence_ns": durable,
            "status": "NOT_RUN"
            if not physical
            else "PASS"
            if (
                identity
                and lingering == "yes"
                and snapshot.get("fresh") is True
                and properties.get("ActiveState") == "active"
                and properties.get("UnitFileState") == "enabled"
                and snapshot.get("boot_id") == ac.BOOT
                and snapshot.get("source")
                == ("LINUX_BLE" if name == "remoteid" else "LINUX_SERIAL")
                and valid
                and durable
                and login
                and 0 < launched <= valid <= durable < login
            )
            else "UNKNOWN",
        }
    return {
        "board": board,
        "boot_id": ac.BOOT,
        "boot_wall_utc": uptime,
        "first_login_monotonic_ns": login,
        "login_evidence": "SYSTEMD_LOGIND_JOURNAL",
        "linger": lingering,
        "recorders": evidence,
    }


def provision(args, selected: dict):
    prefix = PROCESS.root.parent.parent
    if (
        PROCESS.root.parent.name != "releases"
        or PROCESS.observe("setup", None)["verification"] != "MATCH"
        or os.getuid() == 0
        or any(os.path.lexists(prefix / p) for p in ("PROTECTED", "maintenance/bench-active.json"))
    ):
        raise ValueError("use a verified ordinary-user install outside a protected recording")
    if args.mode == "enable" and linger() != "yes":
        raise ValueError("enable Linger explicitly before enabling unattended recording")
    for protocol, unit in selected.items():
        if args.mode == "configure" and not unit["existing"]:
            file = Path(unit["config"])
            file.parent.mkdir(parents=True, exist_ok=True)
            if file.parent.resolve() != file.parent:
                raise ValueError("unsafe config directory")
            dir_fd = os.open(file.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                fd = os.open(
                    file.name,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                    0o600,
                    dir_fd=dir_fd,
                )
                with os.fdopen(fd, "w") as out:
                    out.write(
                        "version = 1\n[node]\n"
                        + "id = "
                        + json.dumps(args.approve)
                        + "\n[receiver]\n"
                        + f'id = "{protocol}-rx"\nread_only = true\nenabled = true\n'
                        + f"device = {json.dumps(unit['device'])}\nbaudrate = {unit['baudrate']}\n"
                        + f"[storage]\ndirectory = {json.dumps(unit['state'])}\nauto_delete = false\n"
                    )
                    out.flush()
                    os.fsync(out.fileno())
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        action = "install" if args.mode == "configure" else "enable"
        result = subprocess.run(
            [prefix / f"current/bin/ofn-{protocol}", "service", action, "--approve", unit["unit"]],
            capture_output=True,
            text=True,
            timeout=65,
            check=False,
        )
        if result.returncode:
            raise ValueError(f"{protocol}: {result.stderr.strip()[:512]}")

    if args.include_edge:
        helper = PROCESS.root / "maintenance-tools/edge_setup.py"
        unit = "ofn-edge" + ac.suffix() + ".service"
        subprocess.run(
            [
                sys.executable,
                "-I",
                str(helper),
                "service",
                "install" if args.mode == "configure" else "enable",
                "--prefix",
                str(prefix),
                "--config",
                str(args.config),
                "--approve",
                unit,
            ],
            check=True,
            timeout=70,
            capture_output=True,
        )
    return {
        "result": "CONFIGURED" if args.mode == "configure" else "ENABLED",
        "recorders": selected,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "configure", "enable", "boot-report"))
    parser.add_argument("--config", type=Path)
    parser.add_argument("--receiver", action="append", default=[])
    parser.add_argument("--include-edge", action="store_true")
    parser.add_argument("--approve")
    args = parser.parse_args(sys.argv[2:])
    try:
        args.config = args.config or Path(ac.layout()["config"])
        edge = edge_config(args.config)
        selected = allocations(edge, args.receiver)
        if not selected and not args.include_edge:
            raise ValueError("select a component")
        if args.mode == "boot-report":
            result = boot_report(selected)
        elif args.mode == "plan":
            result = {
                "node": edge.node_id,
                "edge": args.include_edge,
                "center": edge.center,
                "recorders": selected,
                "linger": linger(),
            }
        else:
            if args.approve != edge.node_id:
                raise ValueError("approve the exact node ID")
            result = provision(args, selected)
        print(json.dumps(result))
        return 0
    except (KeyError, OSError, ValueError, subprocess.SubprocessError) as exc:
        print(json.dumps({"result": "BLOCKED", "reason": str(exc)}), file=sys.stderr)
        return 2

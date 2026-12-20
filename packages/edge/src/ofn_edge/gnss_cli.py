"""Offline acquisition, evidence review and user-service provisioning."""

import argparse
import csv
import fcntl
import gzip
import json
import math
import os
import re
import shutil
import signal
import sqlite3
import statistics
import subprocess
import sys
import threading
import tomllib
from contextlib import ExitStack, closing
from datetime import UTC, datetime
from pathlib import Path

from . import acquisition as ac
from . import gnss_store as store
from .history_cli import ACTIONS, manage
from .history_lifecycle import lease
from .protocols import PROTOCOLS
from .provenance import PROCESS


def service(verb, approve, fmt=store.GNSS):
    protocol = fmt.name
    prefix = PROCESS.root.parent.parent
    bindings = ac.layout()
    suffix = ac.suffix()
    unit = f"ofn-{protocol}{suffix}.service"
    target = ac.home("CONFIG", ".config") / "systemd/user" / unit
    target = Path(bindings.get(protocol, {}).get("unit", target))
    if target.name != unit or target.parent != ac.home("CONFIG", ".config") / "systemd/user":
        raise ValueError("invalid GNSS unit binding")
    cfg = ac.config_path(protocol)
    link = Path.home() / (f".local/bin/ofn-{protocol}" + suffix)
    program = prefix / f"current/bin/ofn-{protocol}"
    ctl = ["systemctl", "--user"]
    if verb == "status":
        result = subprocess.run(
            [
                *ctl,
                "show",
                unit,
                "-p",
                "LoadState,ActiveState,MainPID,UnitFileState,FragmentPath,NRestarts",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=6,
        )
        snap = ac.snapshot(ac.load(cfg, protocol)["root"], protocol) if cfg.exists() else {}
        fields = dict(x.split("=", 1) for x in result.stdout.splitlines() if "=" in x)
        active = not result.returncode and fields.get("ActiveState") == "active"
        build = (
            snap.get("build")
            if active
            and snap.get("fresh")
            and str(snap.get("pid")) == fields.get("MainPID")
            and fields.get("FragmentPath") == str(target)
            else None
        )
        disk = PROCESS.observe("GNSS", None)["installed_package"]
        return {
            "installed": disk,
            "running": build or "UNKNOWN",
            "verification": ("MATCH" if build == disk else "RESTART_REQUIRED")
            if build and disk
            else "UNKNOWN",
            "manager": result.stdout if not result.returncode else "UNKNOWN",
            "file": target.is_file(),
            "snapshot": snap,
        }
    if (
        any(os.path.lexists(prefix / x) for x in ("PROTECTED", "maintenance/bench-active.json"))
        or os.getuid() == 0
        or approve != unit
        or PROCESS.observe("admin", None)["verification"] != "MATCH"
    ):
        raise ValueError(f"verified current release, ordinary user and --approve {unit} required")
    bundle = PROCESS.root / "verified-bundle"
    if store.sha(bundle / "release.json") != PROCESS.running["manifest_sha256"]:
        raise ValueError("manifest mismatch")
    hashes = store.read(bundle / "release.json")["files"]
    config_template = f"configs/edge/{protocol}.toml"
    unit_template = f"deployments/systemd/ofn-{protocol}.service"
    for name in (config_template, unit_template):
        if store.sha(bundle / name) != hashes[name]:
            raise ValueError("template mismatch")
    if not re.fullmatch(r"[/a-zA-Z0-9._+-]+", str(prefix)) or any(
        x.parent.resolve() != x.parent for x in (target, cfg, link)
    ):
        raise ValueError("unsafe service path")
    text = (
        (bundle / unit_template)
        .read_text()
        .replace("%h/.local/share/openfieldnet-edge", str(prefix))
    )
    if verb == "install":
        if (
            link.is_symlink()
            and link.readlink() != program
            or link.exists()
            and not link.is_symlink()
            or target.is_symlink()
            or cfg.is_symlink()
        ):
            raise ValueError("service, config or launcher conflict")
        if target.exists() and target.read_text() != text:
            raise ValueError("existing unit differs")
        if not bindings.get("config"):
            raise ValueError("use the standard Edge installer before recorder service installation")
        for path in (target, cfg, link):
            path.parent.mkdir(parents=True, exist_ok=True)
        if not cfg.exists():
            node = tomllib.loads(Path(bindings["config"]).read_text())["node"]["id"]
            template = (
                (bundle / config_template)
                .read_text()
                .replace('"pi4-fixed"', json.dumps(node))
                .replace(
                    f'"~/.local/state/openfieldnet-{protocol}"',
                    json.dumps(str(ac.default_state(protocol))),
                )
            )
            with cfg.open("x") as f:
                f.write(template)
        root = ac.load(cfg, protocol)["root"]
        edge = Path(bindings["config"])

        state = edge.parent / tomllib.loads(edge.read_text())["storage"]["directory"]
        siblings = (ac.default_state(other) for other in PROTOCOLS if other != protocol)
        if any(
            root.is_relative_to(x) or x.is_relative_to(root) for x in (prefix, state, *siblings)
        ):
            raise ValueError("GNSS state overlaps installation or Edge state")
        binding = {"state": str(root), "cli": str(link), "unit": str(target), "config": str(cfg)}
        if bindings.get(protocol, binding) != binding or bindings.get("state", str(state)) != str(
            state
        ):
            raise ValueError("conflicting state or service")
        with store.exclusive(root, fmt):
            marker = root / ".ofn-instance"
            if marker.is_symlink() or (marker.exists() and marker.read_text() != str(prefix)):
                raise ValueError("GNSS directory belongs to another installation")
            if not marker.exists():
                with marker.open("x") as f:
                    f.write(str(prefix))
            bindings.update({protocol: binding, "state": str(state)})
            store.save(prefix / "maintenance/layout.json", bindings)
        if not link.is_symlink():
            link.symlink_to(program)
        if not target.exists():
            with target.open("x") as f:
                f.write(text)
        return {
            "installed": str(target),
            "review": str(cfg),
            "running": "UNKNOWN",
            "enabled": "UNKNOWN",
            "next": "systemctl --user daemon-reload",
        }
    if (
        target.is_symlink()
        or target.read_text() != text
        or verb not in ("enable", "disable", "start", "stop", "restart")
    ):
        raise ValueError("unknown unit or action")
    info = subprocess.check_output(
        [*ctl, "show", unit, "-p", "FragmentPath,DropInPaths,NeedDaemonReload"],
        text=True,
        timeout=5,
    ).splitlines()
    if (
        f"FragmentPath={target}" not in info
        or "DropInPaths=" not in info
        or "NeedDaemonReload=no" not in info
    ):
        raise ValueError("review service bindings and reload")
    if verb in ("enable", "start", "restart") and not ac.load(cfg, protocol)["receiver"]["enabled"]:
        raise ValueError("recorder configuration is disabled")
    if (
        verb == "enable"
        and subprocess.check_output(
            ["loginctl", "show-user", str(os.getuid()), "-p", "Linger", "--value"],
            text=True,
            timeout=6,
        ).strip()
        != "yes"
    ):
        raise ValueError("enable linger explicitly before boot recording")
    subprocess.run([*ctl, verb, unit], check=True, timeout=55, capture_output=True)
    return service("status", None, fmt)


def rows(folder, limit, start, fmt=store.GNSS):
    meta_path = folder / "session.json"
    meta = store.read(meta_path) if fmt.name != "gnss" or meta_path.exists() else {}
    with closing(
        sqlite3.connect((folder.parent.parent / (fmt.name + ".db")).as_uri() + "?mode=ro", uri=True)
    ) as db:
        for seq, text in db.execute(
            "SELECT seq,data FROM frames WHERE session=? AND seq>=? ORDER BY seq LIMIT ?",
            (folder.name, start, limit),
        ):
            row = json.loads(text)
            if fmt.name != "gnss":
                # The session carries the immutable build once, outside the hot SQLite path.
                wall = row["host_ns"]
                row.update(
                    schema_version=1,
                    node_id=meta["node_id"],
                    receiver_id=meta["receiver_id"],
                    boot_id=meta["boot_id"],
                    build_identity=meta.get("build", {}),
                    session_id=folder.name,
                    sequence_number=seq,
                    connection_generation=row["connection"],
                    host_monotonic_ns=row["monotonic_timestamp_ns"],
                    timestamp_source=(
                        "RECORDED_UTC"
                        if wall and meta.get("source") == "RECORDED"
                        else "LINUX_READ"
                        if wall
                        else "UNKNOWN"
                    ),
                    timestamp_uncertainty=None,
                    frame_type=row.get("frame_type"),
                    host_utc=datetime.fromtimestamp(wall / 1e9, UTC).isoformat() if wall else None,
                )
            if fmt.name == "gnss" and meta.get("compact_index"):
                wall = row["host_ns"]
                row.update(
                    sequence_number=seq,
                    host_utc=datetime.fromtimestamp(wall / 1e9, UTC).isoformat() if wall else None,
                    timestamp_source="LINUX_READ" if wall else "UNKNOWN",
                    timestamp_uncertainty=None,
                )
            yield row


def describe(records):
    positions = [
        r
        for r in records
        if r["checksum_status"] == "OK"
        and not r.get("invalid")
        and r.get("valid")
        and r.get("lat") is not None
        and r.get("lon") is not None
    ]
    out: dict = {
        "rows": len(records),
        "positions": len(positions),
        "absolute_accuracy": "UNKNOWN",
        "checksum_failed": sum(r["checksum_status"] != "OK" for r in records),
    }
    out["checksum_failure_ratio"] = out["checksum_failed"] / len(records) if records else None
    constellations: dict = {}
    last: dict = {}
    spans: dict = {}
    for r in records:
        if r["checksum_status"] != "OK" or r.get("invalid"):
            last.clear()
            continue
        topic = r["topic"]
        if "valid" in r and (ts := r.get("monotonic_timestamp_ns")):
            prev = last.get(topic)
            if (
                prev
                and prev[1] is False
                and prev[2] == r.get("connection")
                and 0 < ts - prev[0] <= 3e9
            ):
                spans[topic] = spans.get(topic, 0) + (ts - prev[0]) / 1e9
            last[topic] = (ts, r["valid"], r.get("connection"))
        for sat in r.get("satellites", []):
            if sat.get("satellite") is None or topic == "NAV-SBAS":
                continue
            name = str(sat.get("constellation") or "UNKNOWN")
            group = constellations.setdefault(
                name, {"listed": set(), "used": set(), "reported": False}
            )
            group["listed"].add(str(sat["satellite"]))
            if "used" in sat:
                group["reported"] = True
                if sat["used"]:
                    group["used"].add(str(sat["satellite"]))
    out["constellations"] = {
        k: {
            "distinct_listed": len(v["listed"]),
            "distinct_used": len(v["used"]) if v["reported"] else None,
        }
        for k, v in constellations.items()
    }
    out["observed_no_fix_seconds_by_topic"] = spans
    if positions:
        x = statistics.median(r["lon"] for r in positions)
        y = statistics.median(r["lat"] for r in positions)
        distances = sorted(
            math.hypot((r["lon"] - x) * math.cos(math.radians(y)), r["lat"] - y) * 111195
            for r in positions
        )
        out["horizontal_repeatability_m"] = {
            f"p{q}": distances[math.ceil(len(distances) * q / 100) - 1] for q in (50, 95, 99)
        }
        for key in ("msl_m", "ellipsoid_m"):
            h = [r[key] for r in positions if r.get(key) is not None]
            if h:
                out[key] = {"sd": statistics.pstdev(h), "range": max(h) - min(h)}
    return out


def export(folder, a, fmt=store.GNSS):
    if not a.output or not (folder / "summary.json").exists():
        raise ValueError("use --output and a closed session")
    store.verify(folder, fmt)
    meta = store.read(folder / "session.json")
    meta["segments"] = [store.read(p.with_suffix(".json")) for p in store.parts(folder, fmt)]
    meta["summary"] = store.read(folder / "summary.json")
    if a.format in ("raw", "raw-gzip"):
        with a.output.open("xb") as file, ExitStack() as stack:
            stream = (
                stack.enter_context(gzip.GzipFile(fileobj=file, mode="wb", mtime=0))
                if a.format == "raw-gzip"
                else file
            )
            for raw in store.parts(folder, fmt):
                with raw.open("rb") as src:
                    shutil.copyfileobj(src, stream)
    elif a.format == "reference":
        with a.output.open("x") as f:
            json.dump(
                {
                    "session_id": folder.name,
                    "sha256": store.sha(folder / "session.json"),
                    "segments": meta["segments"],
                },
                f,
            )
    else:
        data = list(rows(folder, a.limit, a.start, fmt))
        if a.format == "csv":
            with a.output.open("x") as f:
                writer = csv.writer(f)
                writer.writerow(["session_id", "sequence_number", "topic", "data_json"])
                for row in data:
                    writer.writerow(
                        [folder.name, row["sequence_number"], row["topic"], json.dumps(row)]
                    )
        else:
            with (
                (folder / "events.jsonl").open()
                if (folder / "events.jsonl").exists()
                else open(os.devnull) as events
            ):
                meta.update(
                    events=[
                        json.loads(x)
                        for _, x in zip(range(1000), events, strict=False)
                        if x.endswith("\n")
                    ],
                    records=[
                        {
                            k: str(v)
                            if k in ("host_ns", "monotonic_timestamp_ns", "host_monotonic_ns")
                            and v is not None
                            else v
                            for k, v in row.items()
                        }
                        for row in data
                    ],
                    statistics=describe(data) if fmt.name == "gnss" else {"page_rows": len(data)},
                    source_mode="SYNTHETIC"
                    if meta.get("source") in ("SYNTHETIC_PTY", "SYNTHETIC")
                    else "RECORDED",
                    next_start=data[-1]["sequence_number"] + 1 if len(data) == a.limit else None,
                )
            with a.output.open("x") as f:
                json.dump(meta, f, allow_nan=False)
    return {
        "file": str(a.output),
        "sha256": store.sha(a.output),
        "next_start": meta.get("next_start"),
    }


def execute(a):
    if a.action == "devices":
        return list(ac.devices())
    if a.action == "service":
        return service(a.verb, a.approve)
    if a.action in ("self-test", "benchmark"):
        from .gnss_test import run

        return run(a)
    cfg = ac.load(a.config)
    root = cfg["root"]
    if a.action in ACTIONS:
        return manage(a, cfg, store.GNSS)
    if a.action == "validate":
        if root.exists():
            store.private_directory(root)
        return {"valid": True, "root": str(root)}
    if a.action in ("probe", "status", "health") and not cfg["receiver"]["enabled"]:
        return {"state": "DISABLED", "fresh": False}
    if a.action == "probe":
        return ac.probe(cfg["receiver"], a.scan)
    if a.action in ("status", "health"):
        return ac.snapshot(root)
    if a.action == "record":
        stop = threading.Event()
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: stop.set())
        return ac.record(cfg, stop, a.seconds)
    if a.action == "recover":
        with store.exclusive(root):
            return store.recover(root, True)
    store.private_directory(root)
    if a.action == "check-store":
        with closing(sqlite3.connect((root / "gnss.db").as_uri() + "?mode=ro", uri=True)) as db:
            return {
                "integrity": db.execute("PRAGMA integrity_check").fetchmany(10),
                "frames": db.execute("SELECT count(*) FROM frames").fetchone()[0],
            }
    folders = sorted(
        x for x in (root / "sessions").glob("session-*") if x.is_dir() and not x.is_symlink()
    )
    if a.action == "sessions":
        return [
            {
                "session": x.name,
                "state": store.read(x / "summary.json")["state"]
                if (x / "summary.json").exists()
                else "OPEN_OR_INTERRUPTED",
                "recovered": (x / "recovery.json").exists(),
            }
            for x in folders
        ]
    folder = next((x for x in folders if x.name == a.session), None)
    if not folder:
        raise ValueError("select --session from sessions")
    with lease(folder):
        if a.action == "verify":
            return {"verified_segments": store.verify(folder)}
        if a.action == "summary":
            return describe(list(rows(folder, a.limit, a.start)))
        return export(folder, a)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument(
        "action",
        choices=[
            "devices",
            "validate",
            "probe",
            "record",
            "health",
            "status",
            "sessions",
            "summary",
            "verify",
            "recover",
            "check-store",
            "export",
            "benchmark",
            "self-test",
            "service",
            *ACTIONS,
        ],
    )
    parser.add_argument("verb", nargs="?")
    parser.add_argument("--version", action="version", version=PROCESS.version)
    parser.add_argument(
        "--build-info",
        action="version",
        version=json.dumps(PROCESS.observe("GNSS", None)),
        help="show launch identity",
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--config", type=Path, default=ac.config_path())
    parser.add_argument("--scan", action="store_true")
    parser.add_argument("--seconds", type=int)
    parser.add_argument("--session")
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--limit", type=int, default=5000)
    parser.add_argument(
        "--format", choices=["json", "raw", "raw-gzip", "csv", "reference"], default="json"
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--approve")
    parser.add_argument("--profile", choices=["pi3", "pi4"], default="pi4")
    parser.add_argument("--level", type=int, choices=range(1, 6), default=2)
    parser.add_argument("--confirm-long", action="store_true")
    a = parser.parse_args()
    try:
        if not 0 < a.limit <= 20000 or a.start < 0 or a.seconds is not None and a.seconds <= 0:
            raise ValueError("invalid limit or duration")
        with ExitStack() as stack:
            if PROCESS.root.parent.name == "releases" and a.action in (
                "record",
                "recover",
                "self-test",
                "benchmark",
            ):
                prefix = PROCESS.root.parent.parent
                lock = stack.enter_context((prefix / ".install.lock").open("a"))
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
                if PROCESS.current.resolve() != PROCESS.root:
                    raise ValueError("stale installation; retry using current")
            data = execute(a)
        print(json.dumps(data, indent=None if a.json else 2))
        return 2 if isinstance(data, dict) and data.get("result") in ("FAIL", "BLOCKED") else 0
    except (
        ValueError,
        OSError,
        KeyError,
        TypeError,
        sqlite3.Error,
        subprocess.SubprocessError,
        RuntimeError,
    ) as exc:
        print(json.dumps({"result": "BLOCKED", "reason": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

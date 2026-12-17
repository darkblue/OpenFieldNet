"""Run the existing hardware evidence collector and importer from a verified installation."""

import json
import re
import subprocess
import sys
import tomllib
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import edge_install as installer
import edge_layout as layout
import edge_pi_bench as bench
import edge_update as update
from edge_channel import require
from edge_environment import inspect_state

FILES = ("records.jsonl", "records.md", "dashboard.json", "dashboard.md", "result.json")


def reasons(report, model):
    result = {}
    for name, item in report["acceptance"].items():
        status = item["status"]
        if status == "PASS":
            continue
        if (
            name == "peripheral"
            and report.get("level", 0) >= 2
            and not report.get("peripherals_start")
        ):
            code, action = "NOT_CONFIGURED", "review configured peripherals"
        elif status == "NOT_APPLICABLE":
            code, action = "OUT_OF_SCOPE", "select the applicable level"
        elif report.get("mode") in ("NON_REFERENCE", "CLOUD_SMOKE"):
            code, action = (
                ("NON_REFERENCE" if model else "CLOUD_OR_UNKNOWN"),
                "use a reference board and image",
            )
        elif name == "peripheral" and status == "NOT_RUN":
            code, action = "NOT_EXECUTED", "check diagnostic evidence"
        elif status == "FAIL":
            code, action = "CHECK_FAILED", "inspect local measurements"
        else:
            code, action = "MISSING_EVIDENCE", "check prerequisites and repeat"
        result[name] = {"status": status, "reason_code": code, "next_action": action}
    return result


def review(a, base, marker, p):
    require(base.is_dir(), "no observations")
    runs = sorted(
        d
        for d in base.iterdir()
        if re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-[a-f0-9]{32}", d.name)
        and d.is_dir()
        and not d.is_symlink()
        and (not a.run_id or a.run_id == d.name)
    )
    require(runs, "unknown run")
    d = runs[-1]
    require(all(not (d / f).is_symlink() for f in FILES), "unsafe report")
    if a.verb == "ack-interruption":
        with layout.lock(p / ".install.lock"):
            require(
                a.approve == a.run_id == d.name
                and marker.is_file()
                and not marker.is_symlink()
                and json.loads(marker.read_text())["directory"] == str(d),
                "approve interrupted run ID",
            )
            require(not (d / "acknowledged.json").exists(), "already acknowledged")
            layout.atomic(d / "acknowledged.json", json.loads(marker.read_text()))
            marker.unlink()
    if (d / "result.json").exists():
        record = json.loads((d / "result.json").read_text())
    else:
        record = {
            "status": "UNKNOWN",
            "reason_code": "INCOMPLETE_OR_INTERRUPTED",
            "next_action": "check worker and preserve raw evidence before acknowledging",
        }
    if a.verb == "export":
        require("digests" in record, "no completed report")
        for name in FILES[:-1]:
            require(installer.digest_file(d / name) == record["digests"][name], "report changed")
        with zipfile.ZipFile(d / "evidence.zip", "x", zipfile.ZIP_DEFLATED) as z:
            for name in FILES:
                z.write(d / name, name)
        record["archive"] = str(d / "evidence.zip")
    elif a.verb == "report":
        require(
            (d / "dashboard.json").is_file()
            and installer.digest_file(d / "dashboard.json")
            == record.get("digests", {}).get("dashboard.json"),
            "missing or altered import evidence",
        )
        record["dashboard"] = str(d / "dashboard.json")
    elif a.verb not in ("status", "ack-interruption"):
        raise ValueError("choose status, report, export or ack-interruption")
    print(
        json.dumps(
            dict(
                record,
                directory=str(d),
                protected=marker.exists(),
                bytes=(d / "records.jsonl").stat().st_size if (d / "records.jsonl").exists() else 0,
            )
        )
    )
    return 0


def run(a, p, c):
    cfg = tomllib.loads(c.read_text())
    node = cfg["node"]["id"]
    require(re.fullmatch("[a-zA-Z0-9_-]+", node), "invalid node")
    base = Path.home() / "ofn-results" / node
    marker = p / "maintenance/bench-active.json"
    require(base.resolve() == base and marker.resolve() == marker, "unsafe evidence path")
    if a.verb:
        return review(a, base, marker, p)
    require(
        a.level is not None and (a.level != 4 or a.confirm_long),
        "choose --level 0..4, Level 4 requires --confirm-long",
    )
    with layout.lock(p / ".install.lock") as guard:
        require(not update.protected(p, allow_runtime=True), "protected workload")
        receipt = installer.describe(p, "current")
        require(receipt["state"] == "VERIFIED", "verified installation required")
        bundle = installer.linked(p, "current") / "verified-bundle"
        require(
            bundle.resolve() == bundle
            and installer.package_identity(bundle, installer.verify(bundle)) == receipt["package"],
            "candidate mismatch",
        )
        storage = Path(inspect_state(c, p, idle=False)["path"])
        model = bench.board_name(bench.identity()["model"])
        reference = a.reference or model or "4B"
        run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex
        d = base / run_id
        d.mkdir(parents=True, mode=0o700)
        raw = d / "records.jsonl"
        cmd = [
            sys.executable,
            "-I",
            "-B",
            bundle / "scripts/edge_pi_bench.py",
            "--reference",
            reference,
            "--config",
            c,
            "--bundle",
            bundle,
        ]
        flags = [
            "--level",
            str(a.level),
            "--storage",
            storage,
            "--program",
            p / "current/bin/ofn-edge",
            "--output",
            raw,
            "--interval",
            "5" if a.level == 3 else "60",
        ]
        if a.level in (1, 3, 4):
            flags += ["--unit", "edge=" + a.unit.name]
        diag = cfg.get("diagnostics", {})
        if diag.get("port"):
            flags += [
                "--diagnostics-url",
                f"http://{diag.get('listen', '127.0.0.1')}:{diag['port']}",
                "--token-file",
                c.parent / diag["token_file"],
            ]
        if a.level >= 2:
            hw = cfg.get("hardware", {})
            for key, enabled in {
                "serial": hw.get("serial"),
                "camera": hw.get("camera"),
                "gnss": hw.get("serial_protocol") == "nmea",
                "media": cfg.get("media", {}).get("provider", "none") != "none",
            }.items():
                if enabled:
                    flags += ["--require-peripheral", key]
        if a.level == 4:
            layout.atomic(marker, {"directory": str(d), "id": run_id})
        print(
            json.dumps({"directory": str(d), "reference": reference, "level": a.level}), flush=True
        )
        result = subprocess.run(
            cmd + flags, pass_fds=(guard.fileno(),), stdout=subprocess.PIPE, text=True, check=False
        )
        require(
            result.stdout and result.returncode in (0, 2),
            "collection interrupted, preserve evidence",
        )
        report = json.loads(result.stdout)
        output = d / "dashboard.json"
        imported = subprocess.run(
            cmd + ["--import-report", raw, "--output", output],
            stdout=subprocess.DEVNULL,
            check=False,
        )
        require(output.exists() and imported.returncode in (0, 2), "report validation failed")
        meta = {
            "level": a.level,
            "status": report["status"],
            "mode": report.get("mode"),
            "reasons": reasons(report, model),
            "digests": {name: installer.digest_file(d / name) for name in FILES[:-1]},
        }
        layout.atomic(d / "result.json", meta)
        if a.level == 4 and json.loads(marker.read_text()) == {"id": run_id, "directory": str(d)}:
            marker.unlink()
        print(json.dumps(meta))
        return result.returncode or imported.returncode

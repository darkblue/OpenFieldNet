"""Run the existing hardware evidence collector and importer from a verified installation."""

import hashlib
import json
import re
import subprocess
import sys
import time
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
OPTIONAL = "integration.json"


def inventory(prefix, config):
    completed = subprocess.run(
        [prefix / "current/bin/python", "-I", "-m", "ofn_edge.bench_inventory", "--config", config],
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )
    require(completed.returncode == 0, "installed read-only bench inventory unavailable")
    return json.loads(completed.stdout)


def integration(before, after, level, *, physical):
    require(before["node_id"] == after["node_id"], "node identity changed during run")
    same = all(
        before[key] == after[key] and before[key]
        for key in ("boot_id", "configuration_sha256", "build")
    )
    result = {}
    for name, first in before["recorders"].items():
        last = after["recorders"][name]
        start, end = first.get("recording", {}), last.get("recording", {})
        state = "NOT_RUN"
        if first.get("enabled") or last.get("enabled") or first["status"] == "BLOCKED":
            stable = (
                same
                and first.get("service", {}).get("MainPID")
                and first.get("service") == last.get("service")
                and first.get("config_sha256") == last.get("config_sha256")
                and first.get("running_build")
                and first["running_build"] == last.get("running_build")
                and first.get("source") == last.get("source") in ("LINUX_SERIAL", "LINUX_BLE")
            )
            growth = (
                (end.get("bytes_durable") or 0) > (start.get("bytes_durable") or 0)
                if first.get("session") == last.get("session")
                else bool(end.get("bytes_durable"))
            )
            if (
                not same
                or "RESTART_REQUIRED" in (first["status"], last["status"])
                or last.get("index", {}).get("integrity") == "FAIL"
                or (end.get("durability_over_5000_ms") or 0)
                > (start.get("durability_over_5000_ms") or 0)
            ):
                state = "FAIL"
            elif not physical or before["architecture"] != "aarch64":
                state = "NOT_RUN"
            elif (
                stable
                and last.get("index", {}).get("integrity") == "PASS"
                and (
                    level == 1
                    and end.get("first_valid_durable_evidence_ns")
                    or level >= 2
                    and growth
                    and end.get("valid_frames", 0)
                )
            ):
                state = "PASS"
            else:
                state = "BLOCKED"
        result[name] = {"status": state, "before": first, "after": last}
    return {
        "schema": 1,
        "node_id": after["node_id"],
        "boot_id": after["boot_id"],
        "role": after["role"],
        "build": after["build"],
        "same_boot_config_build": bool(same),
        "transport": after["transport"],
        "protocols": result,
        "boot": after["boot"],
        "physical_power_cut": "NOT_RUN",
    }


def verify_zip(path):
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        names = {entry.filename for entry in entries}
        require(
            len(entries) == len(names)
            and names in (set(FILES), set(FILES) | {OPTIONAL, "SHA256SUMS"}),
            "unexpected evidence entries",
        )
        require(
            sum(entry.file_size for entry in entries) <= 128 * 1024**2, "evidence exceeds limit"
        )
        require(archive.getinfo("result.json").file_size <= 65536, "invalid result size")
        report = json.loads(archive.read("result.json"))
        members = set(FILES[:-1]) | ({OPTIONAL} if OPTIONAL in names else set())
        require(set(report["digests"]) == members, "evidence inventory mismatch")
        for name, expected in report["digests"].items():
            with archive.open(name) as stream:
                require(
                    hashlib.file_digest(stream, "sha256").hexdigest() == expected,
                    "changed evidence",
                )
        if "SHA256SUMS" in names:
            require(archive.getinfo("SHA256SUMS").file_size <= 4096, "oversized checksum list")
            expected = checksums(report, hashlib.sha256(archive.read("result.json")).hexdigest())
            require(archive.read("SHA256SUMS") == expected.encode(), "changed checksum list")
        return {
            "status": "PASS",
            "evidence_type": "BYTE_INTEGRITY",
            "members": len(names),
            "sha256": installer.digest_file(path),
        }


def checksums(report, manifest_digest):
    return "".join(
        f"{digest}  {name}\n"
        for name, digest in sorted(report["digests"].items() | {("result.json", manifest_digest)})
    )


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
    require(all(not (d / f).is_symlink() for f in (*FILES, OPTIONAL)), "unsafe report")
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
        sources = set(FILES[:-1]) | ({OPTIONAL} if (d / OPTIONAL).exists() else set())
        require(set(record["digests"]) == sources, "report inventory changed")
        for name in sources:
            require(installer.digest_file(d / name) == record["digests"][name], "report changed")
        with zipfile.ZipFile(d / "evidence.zip", "x", zipfile.ZIP_DEFLATED) as z:
            for name in (*sorted(sources), "result.json"):
                z.write(d / name, name)
            if OPTIONAL in sources:
                z.writestr(
                    "SHA256SUMS", checksums(record, installer.digest_file(d / "result.json"))
                )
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
    if a.verb == "plan":
        print(json.dumps(inventory(p, c)))
        return 0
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
        initial = inventory(p, c)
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
        if (
            a.level == 2
            and initial["architecture"] == "aarch64"
            and any(value.get("enabled") for value in initial["recorders"].values())
        ):
            time.sleep(10)
        supplemental = integration(
            initial, inventory(p, c), a.level, physical=report["mode"] == "PHYSICAL_REFERENCE"
        )
        supplemental["core_status"] = report["status"]
        supplemental["experiment"] = str(a.experiment) if a.experiment else None
        layout.atomic(d / OPTIONAL, supplemental)
        dashboard = json.loads(output.read_text())
        dashboard["phase85"] = {
            "schema": 1,
            "node_id": supplemental["node_id"],
            "boot_id": supplemental["boot_id"],
            "integration_sha256": installer.digest_file(d / OPTIONAL),
            "same_boot_config_build": supplemental["same_boot_config_build"],
            "protocols": {name: row["status"] for name, row in supplemental["protocols"].items()},
        }
        if a.experiment:
            dashboard["experiment"] = str(a.experiment)
        recorder_outcomes = set(dashboard["phase85"]["protocols"].values())
        if report["mode"] == "PHYSICAL_REFERENCE":
            if not supplemental["same_boot_config_build"] or "FAIL" in recorder_outcomes:
                dashboard.update(status="FAIL", reference_test_complete=False)
            elif (
                dashboard["status"] == "PASS"
                and "BLOCKED" in recorder_outcomes
                or (
                    a.level == 2
                    and dashboard["status"] in ("NOT_APPLICABLE", "NOT_RUN")
                    and "PASS" in recorder_outcomes
                )
            ):
                dashboard.update(status="PARTIAL", reference_test_complete=False)
        layout.atomic(output, dashboard)
        meta = {
            "level": a.level,
            "status": dashboard["status"],
            "mode": report.get("mode"),
            "reasons": reasons(report, model),
            "digests": {name: installer.digest_file(d / name) for name in (*FILES[:-1], OPTIONAL)},
            "recorder_status": dashboard["phase85"]["protocols"],
        }
        layout.atomic(d / "result.json", meta)
        if a.level == 4 and json.loads(marker.read_text()) == {"id": run_id, "directory": str(d)}:
            marker.unlink()
        print(json.dumps(meta))
        return (
            result.returncode or imported.returncode or (2 if dashboard["status"] == "FAIL" else 0)
        )

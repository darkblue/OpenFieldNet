"""Immutable experiment index. Retain only allowlisted observations and report hashes."""

import json
import math
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from ofn_protocol.ground import SHA, Label, PublicID
from ofn_protocol.time_evidence import ClockEvidence
from pydantic import AwareDatetime, TypeAdapter

from . import ground, physical_bench

ROLES = ("pi4-mobile", "pi4-fixed", "pi3-observer")
MANUAL = {"camera", "xbox-usb", "xbox-bluetooth", "mission-planner", "qgroundcontrol", "clock"}
STATUSES = {"PASS", "FAIL", "BLOCKED", "PARTIAL", "NOT_RUN"}
identifier = TypeAdapter(PublicID)
digest = TypeAdapter(SHA)


def database(root: Path):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(root / "acceptance.sqlite")
    db.execute(
        "CREATE TABLE IF NOT EXISTS evidence(experiment TEXT,role TEXT,kind TEXT,hash TEXT,summary TEXT,PRIMARY KEY(experiment,role,kind))"
    )
    return db


def package(data):
    version = identifier.validate_python(data["version"])
    commit = str(data["git_commit"])
    if len(commit) not in (40, 64) or any(c not in "0123456789abcdef" for c in commit):
        raise ValueError("commit")
    return {
        "version": version,
        "git_commit": commit,
        "build_id": identifier.validate_python(data["build_id"]),
        "manifest_sha256": digest.validate_python(data["manifest_sha256"]),
    }


def project(data: dict, role: str, exp: UUID):
    if data.get("command") == "inspect":
        data = data["result"]
    if not isinstance(data, dict):
        raise TypeError("document")
    if data.get("experiment") not in (None, str(exp)):
        raise ValueError("other experiment")
    status = data.get("status", "NOT_RUN")
    if status == "NOT_APPLICABLE" and "reference_test_complete" in data and data.get("level") == 2:
        # An unconfigured peripheral set supplies no physical acceptance evidence.
        status = "NOT_RUN"
    if status not in STATUSES:
        raise ValueError("verdict")
    result: dict = {}
    if data.get("kind") == "inventory":
        if data["device"] != role:
            raise ValueError("device mismatch")
        kind = "inventory"
        result.update(
            device=role,
            hardware=TypeAdapter(Label).validate_python(data["hardware"]),
            architecture=identifier.validate_python(data["architecture"]),
            configuration_sha256=digest.validate_python(data["configuration_sha256"]),
        )
        for key in ("process_started_at", "installed_at", "observed_at"):
            result[key] = (
                TypeAdapter(AwareDatetime).validate_python(data[key]).isoformat()
                if data.get(key)
                else None
            )
        result["gnss_recording"] = identifier.validate_python(data.get("gnss_recording", "UNKNOWN"))
        for key in ("running_package", "installed_package"):
            raw = data[key]
            result[key] = (
                package(raw)
                | {
                    "stage": identifier.validate_python(raw["stage"]),
                    "development_phase": identifier.validate_python(
                        raw.get("development_phase", "UNKNOWN")
                    ),
                    "feature_manifest": {
                        name: "INCLUDED"
                        if raw.get("feature_manifest", {}).get(name) == "INCLUDED"
                        else "UNKNOWN"
                        for name in ("gnss_passive", "gnss_auto_record", "gnss_recovery")
                    },
                    "architecture": identifier.validate_python(raw["architecture"]),
                }
                if raw
                else {}
            )
        running = result["running_package"]
        disk = result["installed_package"]
        status = "BLOCKED"
        result["verification"] = "UNKNOWN"
        if running:
            result["package"] = package(running)
        if running and disk:
            if running != disk or data["verification"] == "RESTART_REQUIRED":
                result["verification"] = "RESTART_REQUIRED"
                status = "FAIL"
            elif (
                data["verification"] == "MATCH"
                and running["version"] == data["software_version"]
                and running["architecture"] == result["architecture"]
            ):
                result["verification"] = "MATCH"
                status = "PASS" if result["architecture"] in ("arm64", "aarch64") else "NOT_RUN"
            else:
                result["verification"] = "INTEGRITY_FAILURE"
                status = "FAIL"
    elif data.get("kind") == "capture":
        if data["experiment"] != str(exp) or data["device"] != role:
            raise ValueError("capture mismatch")
        kind = "capture"
        result.update(
            session=str(UUID(data["session"])),
            files={
                identifier.validate_python(k): digest.validate_python(v)
                for k, v in data["files"].items()
            },
        )
        result["boot_session"] = str(UUID(data["boot_session"]))
        for name in (
            "planned",
            "actual",
            "missed",
            "errors",
            "segments",
            "unsealed_samples",
            "clock_count",
        ):
            if type(data[name]) is not int or data[name] < 0:
                raise ValueError("counts")
            result[name] = data[name]
        if (
            data["unclean_exit"]
            or data["errors"]
            or data["missed"]
            or data["unsealed_samples"]
            or data["actual"] != data["planned"]
            or not data["actual"]
            or not data["segments"]
        ):
            status = "FAIL"
        if not {"experiment.json", "events.jsonl", "segments.json"} <= result["files"].keys():
            status = "FAIL"
        if data.get("clock") is not None:
            clock = ClockEvidence.model_validate_json(json.dumps(data["clock"]))
            if clock.device_id != role or str(clock.boot_session) != result["boot_session"]:
                raise ValueError("other clock")
            result["clock"] = clock.model_dump(mode="json")
        if data.get("build") and data["build"].get("build_id"):
            result["package"] = package(data["build"])
            if data["build"].get("architecture") != "aarch64" and status == "PASS":
                status = "NOT_RUN"
        elif status == "PASS":
            status = "BLOCKED"
    elif "reference_test_complete" in data:
        kind = "endurance"
        ref = "3B" if role == "pi3-observer" else "4B"
        result.update(
            package=package(data["package"]),
            source_sha256=digest.validate_python(data["source_sha256"]),
            reference=ref,
        )
        if "phase85" in data:
            extra = data["phase85"]
            protocols = extra["protocols"]
            stable = extra["same_boot_config_build"]
            if (
                extra["schema"] != 1
                or type(stable) is not bool
                or set(protocols) != {"gnss", "crsf", "mavlink", "remoteid"}
                or not set(protocols.values()) <= STATUSES
            ):
                raise ValueError("invalid multi-recorder evidence")
            result["phase85"] = {
                "node_id": identifier.validate_python(extra["node_id"]),
                "boot_id": str(UUID(extra["boot_id"])),
                "integration_sha256": digest.validate_python(extra["integration_sha256"]),
                "protocols": protocols,
                "same_boot_config_build": stable,
            }
            if data["mode"] == "PHYSICAL_REFERENCE":
                if not stable or "FAIL" in protocols.values():
                    status = "FAIL"
                elif status == "PASS" and "BLOCKED" in protocols.values():
                    status = "PARTIAL"
        for name in (
            "samples",
            "duration_s",
            "missing_sample_gaps",
            "restart_count",
            "missing_service_samples",
        ):
            value = data[name]
            if type(value) not in (float, int) or not math.isfinite(value) or value < 0:
                raise ValueError("metrics")
            result[name] = value
        checks = {
            name: data["acceptance"][name]["status"]
            for name in (
                "environment",
                "service_health",
                "database_integrity",
                "configuration",
                "duration",
                "package_provenance",
                "resource_budget",
            )
        }
        if not set(checks.values()) <= STATUSES | {"NOT_APPLICABLE"}:
            raise ValueError("check")
        result["checks"] = checks
        result["configuration_sha256"] = digest.validate_python(data["configuration_sha256"])
        for name in ("rss_peak_bytes", "cpu_peak_sample_pct_of_one_core", "temperature_peak_c"):
            metric = data.get(name)
            if metric is not None and (
                type(metric) not in (int, float) or not math.isfinite(metric)
            ):
                raise ValueError("resource")
            result[name] = metric
        peak = data.get("aggregate_cgroups_peak_bytes")
        if peak is not None:
            if type(peak) is not int or peak < 0:
                raise ValueError("cgroup peak")
            result["aggregate_cgroups_peak_bytes"] = peak
            if ref == "3B" and peak > 350_000_000:
                status = "FAIL"
        if data["mode"] != "PHYSICAL_REFERENCE":
            status = "NOT_RUN"
        elif (
            data["reference"] != ref
            or data["model"] != ref
            or data["package"]["architecture"] != "aarch64"
            or "FAIL" in checks.values()
            or data["restart_count"]
            or data["missing_sample_gaps"]
            or data["missing_service_samples"]
        ):
            status = "FAIL"
        elif status == "PASS" and (
            data["level"] != 4
            or data["reference_test_complete"] is not True
            or not data["samples"]
            or (ref == "3B" and peak is None)
            or data["duration_s"] < (24 if ref == "3B" else 72) * 3600
            or set(checks.values()) != {"PASS"}
        ):
            status = "PARTIAL"
    elif "installed" in data:
        kind = "receipt"
        result["architecture"] = identifier.validate_python(data["package"]["architecture"])
        result["stage"] = identifier.validate_python(data["package"]["stage"])
        result["package"] = package(data["package"])
        status = (
            "PASS"
            if data["installed"].get("ofn-edge") == result["package"]["version"]
            and (
                result["package"]["version"] == "0.1.0"
                or result["package"]["version"] == "0." + result["stage"]
            )
            and data["package"]["architecture"] in {"arm64", "aarch64"}
            else "FAIL"
        )
    else:
        kind = data["kind"]
        if kind not in MANUAL or data["experiment"] != str(exp) or data["device"] != role:
            raise ValueError("identity")
        if data["scope"] != "PHYSICAL_MANUAL":
            status = "NOT_RUN"
        result["source_sha256"] = digest.validate_python(data["source_sha256"])
        result["method"] = identifier.validate_python(data["method"])
        result["attestation"] = "operator_review"
        if data.get("package"):
            result["package"] = package(data["package"])
        elif role in ROLES and status == "PASS":
            status = "PARTIAL"
        if kind == "clock":
            error = data.get("uncertainty_s")
            if error is None and status in {"PASS", "PARTIAL"}:
                status = "BLOCKED"
            if error is not None and (
                type(error) not in (float, int) or error < 0 or not math.isfinite(error)
            ):
                raise ValueError("clock")
            result["uncertainty_s"] = error
    if kind != "clock" and (role == "windows") != (kind in MANUAL - {"clock", "camera"}):
        raise ValueError("role")
    return result | {"kind": kind, "status": status, "role": role}


def store(root: Path, exp: UUID, role: str, raw: bytes):
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise TypeError("JSON")
        item = project(data, role, exp)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError) as exc:
        raise HTTPException(422, "invalid_evidence") from exc
    fingerprint = sha256(raw).hexdigest()
    with closing(database(root)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute(
            "SELECT hash FROM evidence WHERE experiment=? AND role=? AND kind=?",
            (str(exp), role, item["kind"]),
        ).fetchone()
        if old and old[0] != fingerprint:
            raise HTTPException(409, "immutable_evidence")
        if not old:
            if db.execute("SELECT count(*) FROM evidence").fetchone()[0] >= 2048:
                raise HTTPException(409, "report_quota")
            db.execute(
                "INSERT INTO evidence VALUES (?,?,?,?,?)",
                (str(exp), role, item["kind"], fingerprint, json.dumps(item)),
            )
    return {"duplicate": bool(old), "sha256": fingerprint, "item": item}


def manifest(root: Path, exp: UUID):
    with closing(database(root)) as db:
        evidence = [
            json.loads(raw) | {"sha256": h}
            for raw, h in db.execute(
                "SELECT summary,hash FROM evidence WHERE experiment=? ORDER BY role,kind",
                (str(exp),),
            )
        ]
    with closing(ground.connect(root / "ground")) as db:
        volumes = [
            json.loads(m) | {"sha256": h}
            for m, h in db.execute(
                "SELECT meta,digest FROM runs WHERE experiment=? ORDER BY rowid", (str(exp),)
            )
        ]
    media = []
    for path in sorted((root / "media").glob("*/media.json")):
        m = json.loads(path.read_text())
        if m["experiment"] == str(exp):
            media.append(m | {"available": (path.parent / "original").is_file()})
    logs = []
    for path in root.glob("*/report.json"):
        m = json.loads(path.read_bytes())
        if m["experiment_id"] == str(exp):
            logs.append({k: m.get(k) for k in ("file_hash", "log_id", "format", "parsing_status")})
    expected = (
        [(r, k) for r in ROLES for k in ("receipt", "capture", "endurance", "clock")]
        + [("windows", k) for k in sorted(MANUAL - {"camera", "clock"})]
        + [("pi4-mobile", "camera")]
    )
    expected.append(("windows", "clock"))
    checks = {f"{r}/{k}": "NOT_RUN" for r, k in expected}
    stamps = set()
    for item in evidence:
        name = item["role"] + "/" + item["kind"]
        checks[name] = item["status"]
        key = item.get("session") or item.get("source_sha256")
        if key and key in stamps:
            checks[name] = "FAIL"
        if key:
            stamps.add(key)
    for role in ROLES:
        capture = next((r for r in evidence if r["role"] == role and r["kind"] == "capture"), None)
        if capture:
            linked = [v for v in volumes if v.get("original_session") == capture["session"]]
            checks[role + "/archive"] = (
                "NOT_RUN"
                if not linked
                else (
                    "PASS"
                    if all(
                        v.get("source") == role
                        and v.get("boot_session") == capture["boot_session"]
                        and v.get("git_commit") == capture.get("package", {}).get("git_commit")
                        and v.get("build_id") == capture.get("package", {}).get("build_id")
                        and v.get("log_sha256") == capture["files"].get("events.jsonl")
                        and v.get("topic") == "resources"
                        and v.get("evidence_files") == capture["files"]
                        and v.get("kind") in {"STATIC_BENCH", "GROUND_MOBILE_OBSERVATION"}
                        and v.get("evidence_scope") == "PHYSICAL_SENSOR_OBSERVATION"
                        for v in linked
                    )
                    else "FAIL"
                )
            )
            if linked and any(
                not v.get("part_count")
                or v["part_count"]
                != len({l["part"] for l in linked if l["series_id"] == v["series_id"]})
                for v in linked
            ):
                checks[role + "/archive"] = "FAIL"
        matches = [r for r in evidence if r["role"] == role and r.get("package")]
        if len({json.dumps(r["package"], sort_keys=True) for r in matches}) > 1:
            checks[role + "/provenance"] = "FAIL"
    lan = None
    try:
        lan = physical_bench.experiment(root / "bench", exp)
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
    if lan:
        for report in lan["reports"]:
            role = {
                "publisher": "pi4-mobile",
                "receiver-a": "pi4-fixed",
                "receiver-b": "pi3-observer",
            }[report["role"]]
            for r in evidence:
                if (
                    r["role"] == role
                    and r.get("package")
                    and r["package"]["manifest_sha256"] != report["build"]["manifest_sha256"]
                ):
                    checks[role + "/provenance"] = "FAIL"
    checks["physical_lan"] = (
        lan["correlation"]["acceptance"]
        if lan and all(r["source"] == "PHYSICAL_LAN_SYNTHETIC_PAYLOAD" for r in lan["reports"])
        else "NOT_RUN"
    )
    present = set(checks.values())
    status = (
        "FAIL"
        if "FAIL" in present
        else "BLOCKED"
        if "BLOCKED" in present
        else "PASS"
        if present == {"PASS"}
        else "NOT_RUN"
        if present == {"NOT_RUN"}
        else "PARTIAL"
    )
    return {
        "schema": 1,
        "mode": "REPLAY",
        "scope": "submitted_evidence",
        "experiment": str(exp),
        "status": status,
        "checks": checks,
        "missing": [k for k, v in checks.items() if v == "NOT_RUN"],
        "reports": evidence,
        "ground": volumes,
        "media": media,
        "logs": logs,
        "lan": lan and lan["correlation"],
    }


def routes(require, operator, root):
    router = APIRouter(prefix="/acceptance")

    @router.get("")
    def list_ids(request: Request):
        require(request)
        with closing(database(root())) as db:
            return [
                r[0]
                for r in db.execute("SELECT DISTINCT experiment FROM evidence ORDER BY experiment")
            ]

    @router.get("/{experiment}")
    def view(request: Request, experiment: UUID):
        require(request)
        return manifest(root(), experiment)

    @router.post("/{experiment}/{role}")
    async def upload(
        request: Request,
        experiment: UUID,
        role: Literal["pi4-mobile", "pi4-fixed", "pi3-observer", "windows"],
    ):
        import anyio

        require(request)
        operator(request)
        return await anyio.to_thread.run_sync(
            store, root(), experiment, role, await ground.body(request, 128 * 1024)
        )

    return router

"""Evaluate the same versioned evidence during collection and offline review."""

import math
import re
from collections import Counter
from typing import Any

SCHEMA = 2
LIMITS = {"3B": (150_000_000, 350_000_000), "4B": None}
HOURS = {"3B": 24, "4B": 72}
PERIPHERALS = ("serial", "gnss", "camera", "ssd", "media")
STATUS = ("FAIL", "BLOCKED", "NOT_RUN", "PASS", "NOT_APPLICABLE")
DIMENSIONS = (
    "environment",
    "package_provenance",
    "configuration",
    "service_health",
    "database_integrity",
    "resource_budget",
    "duration",
    "peripheral",
)


def combine(statuses) -> str:
    observed = set(statuses)
    return next((status for status in STATUS if status in observed), "NOT_RUN")


def required(status: str) -> str:
    if status not in STATUS:
        raise ValueError("Unknown evidence status")
    return "BLOCKED" if status in {"NOT_APPLICABLE", "NOT_RUN"} else status


def verdict(status: str, detail: str) -> dict:
    return {"status": status, "detail": detail}


class SamplingEvidence:
    def __init__(self, header: dict):
        self.header = header
        self.services = header["required_services"]
        self.databases = header["required_databases"]
        self.interval = header["sample_interval_s"]
        if not 0.25 <= self.interval <= 600 or len(self.services) > 16 or len(self.databases) > 16:
            raise ValueError("Invalid evidence sampling parameters")
        if (
            len(set(self.databases)) != len(self.databases)
            or any(
                not re.fullmatch(r"[A-Za-z0-9_-]{1,24}", name)
                for name in (*self.services, *self.databases)
            )
            or set(self.services.values()) - {"runtime", "station", "broker", "media", "any"}
            or set(header["requested_peripherals"]) - set(PERIPHERALS)
        ):
            raise ValueError("Invalid required service, database or peripheral evidence")
        self.samples = 0
        self.last = 0.0
        self.max_gap = 0.0
        self.gaps = 0
        self.missing_services = 0
        self.missing_resources = 0
        self.restarts: Counter[str] = Counter()
        self.first_restart: dict[str, int] = {}
        self.instances: dict[str, tuple[int, int]] = {}
        self.role_errors: set[str] = set()
        self.roles: dict[str, str] = {}
        self.first_db: dict[str, dict] = {}
        self.final_db: dict[str, dict] = {}
        self.db_state = {name: "PASS" for name in self.databases}
        self.peaks: dict[str, int] = {}
        self.core_peak: int | None = None
        self.cpu_peak: dict[str, float] = {}
        self.rss_totals: Counter[str] = Counter()
        self.rss_counts: Counter[str] = Counter()
        self.cpu_totals: Counter[str] = Counter()
        self.cpu_counts: Counter[str] = Counter()
        self.temperatures: list[float] = []
        self.last_utc: str | None = None
        self.configuration_changed = False
        self.mqtt_samples = 0
        self.first_disk: int | None = None
        self.final_disk: int | None = None

    def add(self, sample: dict) -> None:
        elapsed = sample["elapsed_s"]
        if (
            type(elapsed) not in (int, float)
            or not math.isfinite(elapsed)
            or elapsed < 0
            or elapsed < self.last
            or self.samples
            and elapsed == self.last
            or sample["sequence"] != self.samples
        ):
            raise ValueError("Evidence sample order or elapsed time is invalid")
        gap = elapsed - self.last
        self.max_gap = max(self.max_gap, gap)
        if gap > self.interval + max(0.25, min(self.interval / 2, 5)):
            self.gaps += 1
        self.last = elapsed
        self.last_utc = sample["at"]
        self.samples += 1
        if type(sample.get("disk_used_bytes")) is int:
            self.final_disk = sample["disk_used_bytes"]
            if self.first_disk is None:
                self.first_disk = self.final_disk
        if sample.get("configuration_sha256") != self.header["preflight"]["configuration_sha256"]:
            self.configuration_changed = True
        if sample.get("mqtt_archive_connected") is True:
            self.mqtt_samples += 1
        for label, role in self.services.items():
            row = sample["services"].get(label, {})
            if row.get("state") != "AVAILABLE":
                self.missing_services += 1
                continue
            instance = (row["pid"], row["start_ticks"])
            restarts = row.get("service_exit", {}).get("NRestarts")
            if restarts is not None:
                start = self.first_restart.setdefault(label, restarts)
                self.restarts[label] = max(self.restarts[label], abs(restarts - start))
            if label in self.instances and self.instances[label] != instance:
                self.restarts[label] = max(self.restarts[label], 1)
            self.instances[label] = instance
            self.roles[label] = row.get("role", "unknown")
            if role != "any" and (
                role != self.roles[label]
                or role in {"runtime", "station"}
                and row.get("release_matches") is not True
                or role == "runtime"
                and row.get("config_matches") is not True
            ):
                self.role_errors.add(label)
            self.peaks[label] = max(self.peaks.get(label, 0), row["rss_bytes"])
            self.rss_totals[label] += row["rss_bytes"]
            self.rss_counts[label] += 1
            if (cpu := row.get("cpu_pct_of_one_core")) is not None:
                self.cpu_peak[label] = max(self.cpu_peak.get(label, 0.0), cpu)
                self.cpu_totals[label] += cpu
                self.cpu_counts[label] += 1
        aggregate = sample.get("service_cgroups_bytes")
        if aggregate is not None:
            self.core_peak = max(self.core_peak or 0, aggregate)
        elif self.header["reference"] == "3B":
            self.missing_resources += 1
        thermal = sample.get("temperature_c", {})
        if thermal:
            high = max(thermal.values())
            self.temperatures = [min([high, *self.temperatures]), max([high, *self.temperatures])]
        else:
            self.missing_resources += 1
        instances = {}
        for label in self.databases:
            db = sample["databases"].get(label, {})
            initial = self.first_db.setdefault(label, db)
            self.final_db[label] = db
            status = required(db.get("status", "NOT_RUN"))
            instance = db.get("instance")
            if (
                initial.get("instance") is not None
                and instance is not None
                and initial["instance"] != instance
            ):
                status = "FAIL"
            if instance is not None:
                key = tuple(instance)
                if key in instances:
                    self.db_state[instances[key]] = "FAIL"
                    status = "FAIL"
                instances[key] = label
            self.db_state[label] = combine([self.db_state[label], status])

    def summary(self, ended: dict | None) -> dict[str, Any]:
        header = self.header
        precheck = header["preflight"]
        checks = precheck["checks"]
        level = header["level"]
        dimensions = {name: verdict("NOT_RUN", "outside requested level") for name in DIMENSIONS}
        dimensions["environment"] = verdict(
            combine(
                required(checks.get(name, {}).get("status", "NOT_RUN"))
                for name in (*header["environment_checks"], "reference")
            ),
            "reference model, OS, architecture and deployment prerequisites",
        )
        dimensions["package_provenance"] = verdict(
            combine(
                required(checks.get(name, {}).get("status", "NOT_RUN"))
                for name in ("bundle", "installed_provenance")
            ),
            "candidate manifest and installed package receipt",
        )
        config_status = required(checks["configuration"]["status"])
        final_recorded = ended is not None
        package_status = dimensions["package_provenance"]["status"]
        if ended is None:
            package_status = combine([package_status, "BLOCKED"])
            config_status = combine([config_status, "BLOCKED"])
        else:
            package_status = combine(
                [package_status, required(ended.get("package_status", "NOT_RUN"))]
            )
            config_status = combine(
                [config_status, required(ended.get("configuration_status", "NOT_RUN"))]
            )
        dimensions["package_provenance"]["status"] = package_status
        if self.configuration_changed or (
            ended is not None
            and ended.get("configuration_sha256") != precheck["configuration_sha256"]
        ):
            config_status = "FAIL"
        dimensions["configuration"] = verdict(
            config_status, "schema and unchanged configuration SHA-256"
        )
        if ended is not None and ended.get("package") != precheck["package"]:
            dimensions["package_provenance"] = verdict(
                "FAIL", "package evidence changed during run"
            )

        peripherals = header["requested_peripherals"]
        final_peripherals = ended.get("peripherals", {}) if ended else {}
        peripheral_results = dict.fromkeys(PERIPHERALS, "NOT_RUN")
        if level == 2 or level >= 3:
            for name in peripherals:
                peripheral_results[name] = combine(
                    required(rows.get(name, {}).get("status", "NOT_RUN"))
                    for rows in (header["peripherals"], final_peripherals)
                )
            dimensions["peripheral"] = verdict(
                combine(peripheral_results[name] for name in peripherals)
                if peripherals
                else "NOT_APPLICABLE",
                "requested USB serial, GNSS, UVC, SSD or media evidence",
            )
        dimensions["peripheral"]["devices"] = peripheral_results
        if level == 1 or level >= 3:
            service_failed = any(self.restarts.values()) or bool(self.role_errors)
            health = (
                "FAIL"
                if service_failed
                else (
                    "BLOCKED"
                    if self.missing_services or not self.services or not self.samples
                    else "PASS"
                )
            )
            dimensions["service_health"] = verdict(
                health, "process identity, software and restart continuity"
            )
            required_roles = set(self.services.values()) & {"station", "runtime"}
            database_results = {name: "BLOCKED" for name in required_roles - set(self.databases)}
            for name, state in self.db_state.items():
                initial, final = self.first_db.get(name, {}), self.final_db.get(name, {})
                if not final_recorded:
                    state = combine([state, "BLOCKED"])
                if initial.get("integrity") != "PASS" or final.get("integrity") != "PASS":
                    state = combine([state, "BLOCKED"])
                if level >= 3 and final.get("last_record", 0) <= initial.get("last_record", 0):
                    state = combine([state, "BLOCKED"])
                database_results[name] = state
            dimensions["database_integrity"] = verdict(
                combine(database_results.values()) if database_results else "BLOCKED",
                "every required SQLite journal, including integrity and write progress",
            ) | {"databases": database_results}

        if level >= 3:
            flags = LIMITS[header["reference"]]
            agent_rss = [
                peak
                for name, peak in self.peaks.items()
                if self.services[name] in {"runtime", "station"}
            ]
            exceeds = bool(
                flags and (max(agent_rss, default=0) > flags[0] or (self.core_peak or 0) > flags[1])
            )
            resource_missing = (
                self.missing_resources
                or not agent_rss
                or set(self.services) - self.cpu_counts.keys()
                or flags
                and self.core_peak is None
            )
            resource = "FAIL" if exceeds else "BLOCKED" if resource_missing else "PASS"
            dimensions["resource_budget"] = verdict(
                resource, "measured RSS, cgroups, CPU and temperature"
            )
            minimum = HOURS[header["reference"]] * 3600 if level == 4 else 300
            target = max(minimum, header["required_duration_s"])
            duration = (
                "BLOCKED" if not final_recorded or self.gaps or self.last < target else "PASS"
            )
            dimensions["duration"] = verdict(
                duration, f"at least {target:g} s with continuous samples"
            )

        workload = {
            "systemd_units_sampled": list(header.get("service_kinds", {}).values()).count("unit"),
            "local_runtime_observed": "runtime" in self.roles.values(),
            "phase52_station_agent_observed": "station" in self.roles.values(),
            "mqtt_archive_configured": precheck["configuration_features"].get(
                "mqtt_archive", False
            ),
            "mqtt_archive_connected_samples": self.mqtt_samples,
            "local_broker_process_observed": "broker" in self.roles.values(),
            "database_observed": any(
                row.get("bytes") is not None for row in self.final_db.values()
            ),
            "media_configured": precheck["configuration_features"].get("media_configured", False),
            "media_service_process_observed": "media" in self.roles.values(),
            "media_probe_status": final_peripherals.get("media", {}).get("status", "NOT_RUN"),
            "phase52_network_acceptance": "NOT_RUN",
        }
        active = ["environment", "package_provenance", "configuration"]
        if level == 1 or level >= 3:
            active += ["service_health", "database_integrity"]
        if peripherals and level >= 2:
            active.append("peripheral")
        if level >= 3:
            active += ["resource_budget", "duration"]
        if header["mode"] in {"CLOUD_SMOKE", "NON_REFERENCE"}:
            # Keep diagnostic details, but evidence from this run is not physical.
            status = "NOT_RUN"
            for name, check in dimensions.items():
                if check["status"] != "NOT_APPLICABLE":
                    if name == "peripheral":
                        check = {**check, "devices": dict.fromkeys(PERIPHERALS, "NOT_RUN")}
                    dimensions[name] = {
                        **check,
                        "diagnostic_status": check["status"],
                        "status": "NOT_RUN",
                    }
        else:
            status = combine(required(dimensions[name]["status"]) for name in active)
            if level == 2 and not peripherals and status == "PASS":
                status = "NOT_APPLICABLE"
        dimensions["overall_result"] = verdict(
            status, "all applicable dimensions for the requested level"
        )
        return {
            "schema": SCHEMA,
            "kind": "summary",
            "level": level,
            "status": status,
            "acceptance": dimensions,
            "mode": header["mode"],
            "reference": header["reference"],
            "reference_test_complete": level == 4 and status == "PASS",
            "physical_reference_matches": checks["reference"]["status"] == "PASS",
            "started_at": header["started_at"],
            "finished_at": (ended or {}).get("at") or self.last_utc or header["started_at"],
            "hardware": header["hardware"],
            "package": precheck["package"],
            "configuration_version": precheck["configuration_version"],
            "configuration_sha256": precheck["configuration_sha256"],
            "checks": checks,
            "workload": workload,
            "peripherals_start": header["peripherals"],
            "peripherals_end": final_peripherals,
            "samples": self.samples,
            "duration_s": self.last,
            "missing_sample_gaps": self.gaps,
            "max_sample_gap_s": round(self.max_gap, 3),
            "missing_service_samples": self.missing_services,
            "missing_resource_samples": self.missing_resources,
            "process_restarts": dict(self.restarts),
            "rss_peak_bytes": self.peaks,
            "rss_mean_bytes": {
                key: round(total / self.rss_counts[key]) for key, total in self.rss_totals.items()
            },
            "cpu_peak_sample_pct_of_one_core": self.cpu_peak,
            "cpu_mean_sample_pct_of_one_core": {
                key: round(total / self.cpu_counts[key], 2)
                for key, total in self.cpu_totals.items()
            },
            "aggregate_cgroups_peak_bytes": self.core_peak,
            "temperature_high_range_c": self.temperatures,
            "filesystem_used_growth_bytes": self.final_disk - self.first_disk
            if self.first_disk is not None and self.final_disk is not None
            else None,
            "databases_final": self.final_db,
            "database_changes": {
                name: {
                    key: end[key] - self.first_db[name][key]
                    if end.get(key) is not None and self.first_db[name].get(key) is not None
                    else None
                    for key in ("bytes", "wal_bytes")
                }
                for name, end in self.final_db.items()
            },
        }

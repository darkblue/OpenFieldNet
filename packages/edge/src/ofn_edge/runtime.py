"""Run local observations, health and archival recording without a cloud service."""

import json
import logging
import os
import re
import resource
import sqlite3
import time
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
from http.client import HTTPException, HTTPSConnection
from logging.handlers import RotatingFileHandler
from pathlib import Path
from threading import Event
from typing import Any
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from . import gnss, media, uvc
from .acquisition import snapshot as gnss_snapshot
from .clock import observe as clock_sample
from .config import Config
from .diagnostic_probe import DiagnosticProbe, utc_now
from .hardware import provider_for, resources
from .history import MAX_WIRE_BYTES, HistorySync
from .journal import MAX_RECORD_BYTES, Journal, RuntimeJournal
from .lifecycle import RuntimeIdentity
from .link_health import build_report
from .modem_health import read_modem
from .observatory import registry, storage_summary
from .provenance import PROCESS


def center_health(address: str | None) -> dict[str, Any]:
    if address is None:
        return {"state": "NOT_CONFIGURED"}
    url = urlsplit(address)
    assert url.hostname
    connection = HTTPSConnection(url.hostname, url.port, timeout=1)
    try:
        start = time.monotonic()
        connection.request("GET", url.path or "/health")
        status = connection.getresponse().status
        return {
            "state": "REACHABLE" if 200 <= status < 300 else "DEGRADED",
            "rtt_ms": round((time.monotonic() - start) * 1000, 2),
        }
    except (OSError, HTTPException):
        return {"state": "UNREACHABLE"}
    finally:
        connection.close()


class Runtime:
    def __init__(self, config: Config, stopped: Event):
        self.config = config
        self.configuration_digest: str | None = None
        self.id = RuntimeIdentity(config.node_id)
        self.stop = stopped
        self.hardware = provider_for(config)
        self.journal = RuntimeJournal(
            config.state / "edge.db", config.quota, config.min_retention_seconds
        )
        self.log = logging.getLogger(f"ofn_edge.runtime.{self.id.session}")
        self.log.setLevel(logging.INFO)
        self.log.propagate = False
        self.log_file = RotatingFileHandler(
            config.state / "runtime.log", maxBytes=config.log_bytes, backupCount=2, encoding="utf-8"
        )
        self.log.addHandler(self.log_file)
        self.view: dict[str, Any] = {}
        self.recent: list[dict[str, Any]] = []
        self.collectors: dict[str, dict] = {}
        self.last_collectors = float("-inf")
        self.last_link_report = float("-inf")
        self.collector_cursors: dict[str, tuple[str, int]] = {}
        self.written = 0
        self.storage_error: str | None = None
        self.last_successful_write: str | None = None
        self.quota_blocked = False
        self.disk: dict[str, Any] = {}
        self.archive: dict[str, Any] = {}
        self.next_archive_stats = 0.0
        self.last_valid_disk_at: str | None = None
        self.unflushed: Counter[str] = Counter()
        self.cpu_start = time.process_time()
        self.sync: HistorySync | None = None
        self.history_journal: Journal | None = None
        self.link = "UNKNOWN"
        self.previous_hardware: dict[str, Any] | None = None
        self.hardware_probe = DiagnosticProbe(
            "hardware",
            self.observe_hardware,
            interval=config.seconds,
            deadline=1,
            start=self.hardware.start,
            close=self.hardware.close,
            log=self.log,
        )
        self.clock_probe = DiagnosticProbe(
            "clock",
            self.read_clock,
            interval=60,
            deadline=3,
            log=self.log,
        )
        self.center_probe = DiagnosticProbe(
            "center",
            lambda: center_health(config.center),
            interval=10,
            deadline=2,
            initial="NOT_CONFIGURED" if not config.center else "UNKNOWN",
            log=self.log,
        )
        modem_id = os.getenv("OFN_OBSERVE_MODEM")
        self.modem_probe = (
            DiagnosticProbe(
                "modem", lambda: read_modem(modem_id), interval=30, deadline=6, log=self.log
            )
            if modem_id is not None and self.hardware.source == "LINUX"
            else None
        )
        self.media_probe = DiagnosticProbe(
            "media",
            lambda: media.inspect(config),
            interval=10,
            deadline=4,
            initial="DISABLED" if config.media == "none" else "UNKNOWN",
            log=self.log,
        )
        self.integrity_probe = DiagnosticProbe(
            "sqlite_integrity",
            self.check_integrity,
            interval=300,
            deadline=1,
            log=self.log,
        )
        self.camera_probe = DiagnosticProbe(
            "camera",
            lambda: uvc.inspect(config.camera) if config.camera else {"state": "DISABLED"},
            interval=10,
            deadline=2,
            initial="DISABLED" if not config.camera else "UNKNOWN",
            log=self.log,
        )
        self.history_probe: DiagnosticProbe | None = None
        if config.mqtt_host and config.mqtt_certs:
            try:
                from ofn_transport.mqtt import MqttTransport
            except ImportError as error:
                raise ValueError("Install the ofn-edge network extra to use MQTT") from error
            transport = MqttTransport(
                config.node_id,
                host=config.mqtt_host,
                port=config.mqtt_port,
                certs=str(config.mqtt_certs),
            )

            def start_history() -> None:
                journal = Journal(config.state / "edge.db", {"events": config.quota}, timeout=0.075)
                sync = HistorySync(transport, config.node_id, journal)
                try:
                    sync.start()
                except Exception:
                    journal.close()
                    raise
                self.history_journal, self.sync = journal, sync

            self.history_probe = DiagnosticProbe(
                "history",
                self.exchange_history,
                interval=min(config.seconds, 1),
                deadline=1,
                start=start_history,
                close=self.close_history,
                log=self.log,
            )

    def expire_history(self) -> dict[str, Any]:
        journal = RuntimeJournal(
            self.config.state / "edge.db", self.config.quota, self.config.min_retention_seconds
        )
        try:
            return {
                "state": "AVAILABLE",
                "expired": journal.expire_confirmed(
                    self.config.history_retention_days, datetime.now(UTC)
                ),
            }
        finally:
            journal.close()

    def exchange_history(self) -> dict[str, Any]:
        assert self.sync is not None
        self.sync.exchange()
        return {
            "state": "AVAILABLE" if self.sync.ready else "NOT_AVAILABLE",
            "tls_protocol": getattr(self.sync.transport, "tls_version", None),
            "transport_counts": dict(getattr(self.sync.transport, "errors", {})),
        }

    def close_history(self) -> None:
        if self.sync and self.history_journal:
            try:
                self.sync.stop()
            finally:
                self.history_journal.close()

    def read_clock(self):
        method = os.getenv("OFN_CLOCK_DIAGNOSTIC", "local")
        if method not in {"system", "chrony", "ptp", "local"}:
            return {"state": "NOT_AVAILABLE"}
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        sample = clock_sample(self.id.node_id, boot, method)
        return {
            "state": "NOT_AVAILABLE" if sample["state"] == "UNAVAILABLE" else "AVAILABLE",
            "value": sample,
        }

    def observe_hardware(self) -> dict[str, Any]:
        value = self.hardware.sample()
        navigation: dict[str, Any] = {"quality": "UNKNOWN", "source": self.hardware.source}
        if self.config.gnss_replay:
            try:
                navigation = gnss.recorded(self.config.gnss_replay)
                navigation["integrity"] = gnss.assess_recorded(navigation, datetime.now(UTC))
            except (OSError, KeyError, TypeError, ValueError) as exc:
                navigation["reason"] = "recorded_gnss_unavailable"
                self.log.warning("gnss_replay_unavailable %s", type(exc).__name__)
        live_navigation = value.get("serial_input", {}).get("gnss")
        if live_navigation:
            navigation = live_navigation
        return {"state": "AVAILABLE", "value": value, "navigation": navigation}

    def check_integrity(self) -> dict[str, Any]:
        path = (self.config.state / "edge.db").absolute().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(path, uri=True, timeout=0.075)) as db:
            deadline = time.monotonic() + 0.25
            db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
            good = db.execute("PRAGMA quick_check(1)").fetchall() == [("ok",)]
        return {
            "state": "AVAILABLE" if good else "DEGRADED",
            "sqlite_check": "OK" if good else "FAILED",
        }

    @property
    def disk_state(self) -> str:
        free = self.disk.get("disk_free_bytes")
        if free is None:
            return "UNKNOWN"
        return "LOW_DISK" if free < self.config.reserve_bytes else "AVAILABLE"

    @property
    def storage_state(self) -> str:
        if self.disk_state != "AVAILABLE":
            return self.disk_state
        if self.storage_error or self.quota_blocked:
            return "DEGRADED"
        return "AVAILABLE"

    def event(self, kind: str, data: dict[str, Any], *, key: str | None = None) -> None:
        if self.disk_state != "AVAILABLE":
            reason = "low_disk" if self.disk_state == "LOW_DISK" else "disk_unknown"
            self.unflushed[f"dropped_{reason}"] += 1
            return
        identifier = key or str(uuid4())
        if self.history_probe and (
            kind == "hardware_or_network_change" or kind == "observation" and "hardware" in data
        ):
            hardware = dict(data.get("hardware", {})) if kind == "observation" else dict(data)
            if isinstance(net := hardware.get("network"), dict) and isinstance(
                net.get("value"), list
            ):
                hardware["network"] = net | {
                    "value": [
                        {key: value for key, value in row.items() if key not in ("ipv4", "ipv6")}
                        for row in net["value"]
                        if isinstance(row, dict)
                    ]
                }
            serial = hardware.get("serial_input")
            if isinstance(serial, dict):
                # Legacy one-port diagnostics can include raw bytes. Only the local
                # provider and the explicit passive recorder retain those bytes.
                health = {
                    key: serial[key] for key in ("state", "bytes", "observed_at") if key in serial
                }
                hardware["serial_input"] = health
            data = data | {"hardware": hardware} if kind == "observation" else hardware
        record: dict[str, Any] = {
            "id": identifier,
            "node_id": self.id.node_id,
            "session_id": str(UUID(data["collector_session"].removeprefix("session-")))
            if key
            else str(self.id.session),
            "at": data["host_utc"] if key else utc_now(),
            "source": self.hardware.source,
            "kind": kind,
            "data": data,
        }
        try:
            payload = json.dumps(record, allow_nan=False)
            size = len(payload.encode())
        except (TypeError, ValueError):
            self.unflushed["dropped_invalid_record"] += 1
            return
        if size > MAX_RECORD_BYTES:
            self.unflushed["dropped_oversize"] += 1
            return
        route = "mqtt" if self.history_probe else "local"
        if route == "mqtt" and size > MAX_WIRE_BYTES:
            route = "oversize"
        try:
            if not self.journal.write(identifier, payload, route, utc_now()):
                self.unflushed["dropped_protected_quota"] += 1
                self.quota_blocked = True
                return
        except sqlite3.Error as exc:
            self.unflushed["dropped_sqlite"] += 1
            self.storage_error = type(exc).__name__
            return
        if route == "oversize":
            self.unflushed["local_only_oversize"] += 1
        self.quota_blocked = False
        self.storage_error = None
        self.last_successful_write = record["at"]
        self.written += 1
        self.recent = (self.recent + [record])[-8:]

    def read_disk(self) -> None:
        try:
            values = resources(self.config.state)
            self.last_valid_disk_at = utc_now()
            self.disk = {**values, "observed_at": self.last_valid_disk_at}
        except OSError as exc:
            self.disk = {
                "source": "LINUX_PROCESS",
                "observed_at": utc_now(),
                "reason": type(exc).__name__,
            }

    def refresh_archive(self, *, force: bool = False) -> None:
        now = time.monotonic()
        if now < self.next_archive_stats and not force:
            return
        self.next_archive_stats = now + 1
        try:
            if self.unflushed and self.disk_state == "AVAILABLE":
                self.journal.add_counts(dict(self.unflushed))
                self.unflushed.clear()
            self.archive = {**self.journal.stats(), "observed_at": utc_now()}
        except (sqlite3.Error, OSError) as exc:
            self.archive = {"observed_at": utc_now(), "reason": type(exc).__name__}
            self.storage_error = type(exc).__name__

    def tick(self, *, force_stats: bool = False) -> None:
        old = self.storage_state
        self.read_disk()
        center = self.center_probe.view()
        link = center["state"]
        if link != self.link:
            self.event("backhaul_state", center)
        self.link = link
        hardware = self.hardware_probe.view()
        observed = hardware.get("value", {"state": hardware["state"]})
        if hardware["state"] == "AVAILABLE":
            topology = {key: observed.get(key) for key in ("serial", "usb", "camera", "network")}
            if topology != self.previous_hardware:
                self.event("hardware_or_network_change", topology)
                self.previous_hardware = topology
        navigation = hardware.get(
            "navigation", {"quality": "UNKNOWN", "source": self.hardware.source}
        )
        media_status = self.media_probe.view()
        self.event(
            "observation",
            {
                "hardware": observed,
                "hardware_observed_at": hardware["observed_at"],
                "navigation": navigation,
                "media": media_status,
            },
        )
        self.scan_collectors()
        self.refresh_archive(force=force_stats)
        if old != self.storage_state:
            self.log.warning("storage_transition %s", self.storage_state)
        self.publish_view(center, hardware, observed, navigation, media_status)

    def scan_collectors(self) -> None:
        self.collectors = registry()
        now = time.monotonic()
        if now - self.last_collectors < 10:
            return
        self.last_collectors = now
        for protocol, status in self.collectors.items():
            if status.get("node_id") != self.id.node_id or not status["configured"]:
                continue
            common = {
                "schema_version": 1,
                "protocol": protocol,
                "collector_session": status.get("collector_session"),
                "boot_id": status.get("boot_id"),
                "source_mode": status.get("source_mode", "UNKNOWN"),
            }
            running = status.get("build")
            self.event(
                "protocol_summary",
                common
                | {
                    k: status.get(k)
                    for k in (
                        "enabled",
                        "state",
                        "fresh",
                        "running",
                        "software",
                        "bytes_received",
                        "valid_frames",
                        "checksum_failures",
                        "sqlite",
                        "free_bytes",
                    )
                }
                | (
                    {"build_id": running.get("build_id")}
                    if protocol == "remoteid" and isinstance(running, dict)
                    else {}
                )
                | storage_summary(status),
            )
            sample = status.get("sample")
            session = common["collector_session"]
            if (
                not status.get("fresh")
                or not sample
                or not isinstance(session, str)
                or not re.fullmatch(r"session-[a-f0-9]{32}", session)
            ):
                continue
            cursor = (session, sample["sequence"])
            if self.collector_cursors.get(protocol) == cursor:
                continue
            key = uuid5(
                NAMESPACE_URL, f"openfieldnet/{self.id.node_id}/{protocol}/{session}/{cursor[1]}"
            )
            before = self.written
            self.event("protocol_observation", common | sample, key=str(key))
            if self.written > before:
                self.collector_cursors[protocol] = cursor

    def publish_view(self, center, hardware, observed, navigation, media_status) -> None:
        counters = Counter(self.archive.get("counters", {})) + self.unflushed
        history = self.history_probe.view() if self.history_probe else {"state": "NOT_CONFIGURED"}
        acquisition = gnss_snapshot()
        mqtt = (
            ("CONNECTED" if self.sync and self.sync.ready else "DISCONNECTED")
            if self.history_probe
            else "NOT_CONFIGURED"
        )
        collectors = {
            name: value
            for name, value in self.collectors.items()
            if value.get("node_id") == self.id.node_id
        }
        try:
            links = build_report(
                collectors,
                hardware,
                center,
                mqtt,
                media_status,
                self.modem_probe.view() if self.modem_probe else None,
            ).model_dump(mode="json")
        except (ValueError, TypeError, AttributeError):
            links = build_report({}, {}, {}, "NOT_CONFIGURED", {}).model_dump(mode="json")
        now = time.monotonic()
        if now - self.last_link_report >= 10:
            self.last_link_report = now
            self.event("observation", {"link_health": links})
        self.view = {
            "link_health": links,
            "gnss_acquisition": acquisition,
            "crsf_acquisition": self.collectors.get("crsf", {})
            | {"session_id": self.collectors.get("crsf", {}).get("collector_session")},
            "collectors": self.collectors,
            "node_id": self.id.node_id,
            "session_id": str(self.id.session),
            "profile": self.config.profile,
            "source": self.hardware.source,
            "observed_at": utc_now(),
            "uptime_s": self.id.uptime_s,
            "hardware": observed,
            "resources": self.disk,
            "media": media_status,
            "clock_evidence": self.clock_probe.view(),
            "camera_capabilities": self.camera_probe.view(),
            "navigation": navigation,
            "storage": self.storage_state,
            "storage_details": {
                **self.archive,
                "counters": dict(counters),
                "unpersisted_counters": dict(self.unflushed),
                "disk_state": self.disk_state,
                "disk_free_bytes": self.disk.get("disk_free_bytes"),
                "last_persisted_at": self.last_successful_write
                or self.archive.get("last_persisted_at"),
                "sqlite_state": "DEGRADED"
                if self.storage_error
                else (
                    "AVAILABLE"
                    if self.last_successful_write or self.archive.get("last_persisted_at")
                    else "UNKNOWN"
                ),
                "write_error": self.storage_error,
                "quota_blocked": self.quota_blocked,
                "integrity": self.integrity_probe.view(),
                "disk_last_valid_at": self.last_valid_disk_at,
                "record_limit": self.config.quota,
                "minimum_retention_seconds": self.config.min_retention_seconds,
                "age_cleanup_enabled": self.config.history_auto_delete,
                "retention_days": self.config.history_retention_days,
                "wire_limit_bytes": MAX_WIRE_BYTES if self.history_probe else None,
                "record_limit_bytes": MAX_RECORD_BYTES,
            },
            "diagnostic_observations": {
                "hardware": {
                    key: hardware.get(key)
                    for key in (
                        "state",
                        "observed_at",
                        "last_valid_at",
                        "reason",
                        "diagnostic_event",
                        "in_flight",
                    )
                },
                "center_https": center,
                "history": history,
            },
            "connectivity": {
                "center_https": self.link,
                "mqtt": mqtt,
                "zenoh": "NOT_CONFIGURED",
            },
            "configuration": "VALID",
            "version": PROCESS.version,
            "inventory": PROCESS.observe(self.config.node_id, self.configuration_digest)
            | {
                "gnss_recording": acquisition.get("state", "UNKNOWN")
                if acquisition.get("fresh")
                else "UNKNOWN",
            },
            "historical": {
                "service": "MQTT_ARCHIVE" if self.history_probe else "LOCAL_ARCHIVE",
                "remote_pending": self.archive.get("pending") if self.history_probe else None,
                "oldest_pending_at": self.archive.get("oldest_pending_at")
                if self.history_probe
                else None,
                "local_only_oversize": counters["local_only_oversize"],
            },
            "events_written": self.written,
            "process": {
                "cpu_s": round(time.process_time() - self.cpu_start, 5),
                "peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024,
            },
        }

    def run(self, samples: int | None) -> None:
        probes = [
            self.hardware_probe,
            self.center_probe,
            self.media_probe,
            self.integrity_probe,
            self.camera_probe,
            self.clock_probe,
        ]
        if self.modem_probe:
            probes.append(self.modem_probe)
        if self.history_probe:
            probes.append(self.history_probe)
        if self.config.history_auto_delete:
            probes.append(
                DiagnosticProbe(
                    "retention",
                    self.expire_history,
                    interval=self.config.history_cleanup_interval,
                    deadline=2,
                    log=self.log,
                )
            )
        try:
            for probe in probes:
                probe.thread.start()
            # A shared and small startup allowance for fast local probes. An external
            # service cannot extend it or keep the runtime from starting.
            warmup = time.monotonic() + 0.05
            for probe in probes:
                probe.first.wait(max(0, warmup - time.monotonic()))
            self.read_disk()
            self.log.info("runtime_started %s %s", self.id.node_id, self.hardware.source)
            self.event("session_started", {"profile": self.config.profile})
            tick = 0
            while not self.stop.is_set() and (samples is None or tick < samples):
                self.tick(force_stats=samples is not None and tick + 1 == samples)
                tick += 1
                if samples is None or tick < samples:
                    self.stop.wait(self.config.seconds)
        finally:
            for probe in probes:
                probe.stop.set()
            self.event("session_stopped", {})
            self.refresh_archive(force=True)
            self.log.info("runtime_stopped %s", self.id.node_id)
            shutdown = time.monotonic() + 0.25
            shutdown_failures = {}
            for probe in probes:
                final = probe.finish(max(0, shutdown - time.monotonic()))
                if final.get("diagnostic_event") == "WORKER_SHUTDOWN_FAILURE":
                    shutdown_failures[probe.name] = final
            if shutdown_failures and self.view:
                self.view["diagnostic_shutdown_failures"] = shutdown_failures
            self.journal.close()
            self.log.removeHandler(self.log_file)
            self.log_file.close()

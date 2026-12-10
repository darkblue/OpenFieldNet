"""Run local observations, health and archival recording without a cloud service."""

import json
import logging
import resource
import sqlite3
import time
from datetime import UTC, datetime
from http.client import HTTPException, HTTPSConnection
from logging.handlers import RotatingFileHandler
from threading import Event
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from . import gnss, media
from .config import Config
from .hardware import provider_for, resources
from .journal import Journal
from .lifecycle import RuntimeIdentity


def center_health(address: str | None) -> str:
    if address is None:
        return "NOT_CONFIGURED"
    url = urlsplit(address)
    assert url.hostname
    connection = HTTPSConnection(url.hostname, url.port, timeout=1)
    try:
        connection.request("GET", url.path or "/health")
        return "REACHABLE" if 200 <= connection.getresponse().status < 300 else "DEGRADED"
    except (OSError, HTTPException):
        return "UNREACHABLE"
    finally:
        connection.close()


class Runtime:
    def __init__(self, config: Config, stopped: Event):
        self.config = config
        self.id = RuntimeIdentity(config.node_id)
        self.stop = stopped
        self.hardware = provider_for(config)
        self.journal = Journal(config.state / "edge.db", {"events": config.quota})
        self.log = logging.getLogger(f"ofn_edge.runtime.{self.id.session}")
        self.log.setLevel(logging.INFO)
        self.log.propagate = False
        self.log_file = RotatingFileHandler(
            config.state / "runtime.log", maxBytes=config.log_bytes, backupCount=2, encoding="utf-8"
        )
        self.log.addHandler(self.log_file)
        self.view: dict[str, Any] = {}
        self.recent: list[dict[str, Any]] = []
        self.written = 0
        self.storage_state = "AVAILABLE"
        self.link = "UNKNOWN"
        self.media_status: dict[str, Any] = {"state": "UNKNOWN"}
        self.next_probe = 0.0
        self.cpu_start = time.process_time()
        self.previous_hardware: dict[str, Any] | None = None

    def event(self, kind: str, data: dict[str, Any]) -> None:
        identifier = str(uuid4())
        record = {
            "id": identifier,
            "node_id": self.id.node_id,
            "session_id": str(self.id.session),
            "at": datetime.now(UTC).isoformat(),
            "source": self.hardware.source,
            "kind": kind,
            "data": data,
        }
        if self.storage_state == "LOW_DISK":
            return
        try:
            # Local archive retention is independent of any cloud confirmation.
            self.journal.append(
                "events", identifier, json.dumps(record, allow_nan=False), confirmed=True
            )
            self.written += 1
            self.recent = (self.recent + [record])[-8:]
        except (sqlite3.Error, ValueError) as exc:
            self.storage_state = "DEGRADED"
            self.log.warning("%s %s", "journal_append_failed", type(exc).__name__)

    def tick(self) -> None:
        host = resources(self.config.state)
        old = self.storage_state
        self.storage_state = (
            "LOW_DISK" if host["disk_free_bytes"] < self.config.reserve_bytes else "AVAILABLE"
        )
        if old != self.storage_state:
            # Diagnostics remain available even when recording is suspended.
            self.log.warning("storage_transition %s", self.storage_state)
        now = time.monotonic()
        if now >= self.next_probe:
            self.next_probe = now + 10
            link = center_health(self.config.center)
            if link != self.link:
                self.event("backhaul_state", {"state": link})
            self.link = link
            self.media_status = media.inspect(self.config)
        try:
            observed = self.hardware.sample()
        except (OSError, ValueError, TypeError) as exc:
            self.log.warning("hardware_observation_unavailable %s", type(exc).__name__)
            observed = {"state": "NOT_AVAILABLE"}
        topology = {key: observed.get(key) for key in ("serial", "usb", "camera", "network")}
        if topology != self.previous_hardware:
            self.event("hardware_or_network_change", topology)
            self.previous_hardware = topology
        navigation: dict[str, Any] = {"quality": "UNKNOWN", "source": self.hardware.source}
        if self.config.gnss_replay:
            try:
                navigation = gnss.recorded(self.config.gnss_replay)
            except (OSError, KeyError, TypeError, ValueError) as exc:
                self.log.warning("gnss_replay_unavailable %s", type(exc).__name__)
        self.event(
            "observation",
            {"hardware": observed, "navigation": navigation, "media": self.media_status},
        )
        self.view = {
            "node_id": self.id.node_id,
            "session_id": str(self.id.session),
            "profile": self.config.profile,
            "source": self.hardware.source,
            "observed_at": datetime.now(UTC).isoformat(),
            "uptime_s": self.id.uptime_s,
            "hardware": observed,
            "resources": host,
            "media": self.media_status,
            "navigation": navigation,
            "storage": self.storage_state,
            "connectivity": {
                "center_https": self.link,
                "mqtt": "NOT_CONFIGURED",
                "zenoh": "NOT_CONFIGURED",
            },
            "configuration": "VALID",
            "historical": {"service": "LOCAL_ARCHIVE", "remote_pending": None},
            "events_written": self.written,
            "process": {
                "cpu_s": round(time.process_time() - self.cpu_start, 5),
                "peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024,
            },
        }

    def run(self, samples: int | None) -> None:
        try:
            self.hardware.start()
            self.log.info("runtime_started %s %s", self.id.node_id, self.hardware.source)
            self.event("session_started", {"profile": self.config.profile})
            tick = 0
            while not self.stop.is_set() and (samples is None or tick < samples):
                self.tick()
                tick += 1
                if samples is None or tick < samples:
                    self.stop.wait(self.config.seconds)
        finally:
            self.event("session_stopped", {})
            self.log.info("runtime_stopped %s", self.id.node_id)
            self.hardware.close()
            self.journal.close()
            self.log.removeHandler(self.log_file)
            self.log_file.close()

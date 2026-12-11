"""Single-flight diagnostics with separate clocks and failure boundaries."""

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from threading import Event, Thread
from typing import Any


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


class DiagnosticProbe:
    def __init__(
        self,
        name: str,
        sample: Callable[[], dict[str, Any]],
        *,
        interval: float,
        deadline: float,
        initial: str = "UNKNOWN",
        start: Callable[[], None] | None = None,
        close: Callable[[], None] | None = None,
        log: logging.Logger,
    ):
        self.name = name
        self.sample = sample
        self.interval = interval
        self.deadline = deadline
        self.initial = initial
        self.start_service = start
        self.close_service = close
        self.log = log
        self.stop = Event()
        self.first = Event()
        self.snapshot: tuple[dict[str, Any], float] = ({}, 0)
        self.in_flight: tuple[float, str] | None = None
        self.shutdown_failure: str | None = None
        self.thread = Thread(target=self.run, name=f"edge-{name}", daemon=True)

    def run(self) -> None:
        last_valid = None
        started = False
        try:
            while not self.stop.is_set():
                begin = time.monotonic()
                self.in_flight = (begin, utc_now())
                try:
                    if not started and self.start_service:
                        self.start_service()
                        started = True
                    result = self.sample()
                    if result["state"] in {"NOT_AVAILABLE", "UNREACHABLE"}:
                        result = {**result, "diagnostic_event": "PROVIDER_UNAVAILABLE"}
                except Exception as exc:  # noqa: BLE001 (provider boundary)
                    if not self.stop.is_set():
                        self.log.warning("%s_probe_failed %s", self.name, type(exc).__name__)
                    result = {
                        "state": "DEGRADED",
                        "reason": type(exc).__name__,
                        "diagnostic_event": "PROVIDER_EXCEPTION",
                    }
                now = time.monotonic()
                if now - begin > self.deadline:
                    result = {
                        "state": "UNKNOWN",
                        "reason": "deadline_exceeded",
                        "diagnostic_event": "PROBE_TIMEOUT",
                        "in_flight": False,
                    }
                observed_at = utc_now()
                if result["state"] in {"AVAILABLE", "REACHABLE"}:
                    last_valid = observed_at
                self.snapshot = (
                    {**result, "observed_at": observed_at, "last_valid_at": last_valid},
                    now,
                )
                self.in_flight = None
                self.first.set()
                self.stop.wait(max(0.0, begin + self.interval - now))
        finally:
            if self.close_service:
                try:
                    self.close_service()
                except Exception as exc:  # noqa: BLE001 (provider boundary)
                    self.shutdown_failure = type(exc).__name__
                    self.log.warning("%s_close_failed %s", self.name, self.shutdown_failure)

    def finish(self, timeout: float) -> dict[str, Any]:
        """Report a bounded shutdown wait while preserving single-worker semantics."""
        self.stop.set()
        if self.thread.ident is not None:
            self.thread.join(timeout)
        if self.thread.is_alive():
            self.shutdown_failure = "worker_still_running"
            self.log.warning("%s_shutdown_timeout", self.name)
        return self.view()

    def view(self) -> dict[str, Any]:
        snapshot, sampled = self.snapshot
        active = self.in_flight
        now = time.monotonic()
        last = {
            "observed_at": snapshot.get("observed_at"),
            "last_valid_at": snapshot.get("last_valid_at"),
        }
        if self.shutdown_failure:
            return {
                **last,
                "state": "DEGRADED",
                "reason": self.shutdown_failure,
                "diagnostic_event": "WORKER_SHUTDOWN_FAILURE",
                "worker_alive": self.thread.is_alive(),
            }
        if active and now - active[0] >= self.deadline:
            # The deadline invalidates this observation. The provider still owns its
            # thread and may remain in a system call until the OS returns.
            return {
                **last,
                "state": "UNKNOWN",
                "reason": "deadline_exceeded",
                "diagnostic_event": "PROBE_TIMEOUT",
                "in_flight": True,
                "attempt_started_at": active[1],
            }
        if self.thread.ident is not None and not self.thread.is_alive() and not self.stop.is_set():
            return {**last, "state": "DEGRADED", "diagnostic_event": "WORKER_EXITED"}
        if not sampled:
            return {**last, "state": self.initial}
        if now - sampled > self.interval + self.deadline:
            return {
                **last,
                "state": "UNKNOWN",
                "reason": "observation_stale",
                "diagnostic_event": "PROBE_STALE",
            }
        return snapshot

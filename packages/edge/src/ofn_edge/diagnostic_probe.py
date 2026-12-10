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
        self.thread = Thread(target=self.run, name=f"edge-{name}", daemon=True)

    def run(self) -> None:
        last_valid = None
        started = False
        try:
            while not self.stop.is_set():
                begin = time.monotonic()
                try:
                    if not started and self.start_service:
                        self.start_service()
                        started = True
                    result = self.sample()
                except Exception as exc:  # noqa: BLE001 (provider boundary)
                    if not self.stop.is_set():
                        self.log.warning("%s_probe_failed %s", self.name, type(exc).__name__)
                    result = {"state": "DEGRADED", "reason": type(exc).__name__}
                now = time.monotonic()
                if now - begin > self.deadline:
                    result = {"state": "UNKNOWN", "reason": "deadline_exceeded"}
                observed_at = utc_now()
                if result["state"] in {"AVAILABLE", "REACHABLE"}:
                    last_valid = observed_at
                self.snapshot = (
                    {**result, "observed_at": observed_at, "last_valid_at": last_valid},
                    now,
                )
                self.first.set()
                self.stop.wait(max(0.0, begin + self.interval - now))
        finally:
            if self.close_service:
                try:
                    self.close_service()
                except Exception as exc:  # noqa: BLE001 (provider boundary)
                    self.log.warning("%s_close_failed %s", self.name, type(exc).__name__)

    def view(self) -> dict[str, Any]:
        snapshot, sampled = self.snapshot
        if not sampled:
            return {"state": self.initial, "observed_at": None, "last_valid_at": None}
        if time.monotonic() - sampled > self.interval + self.deadline:
            return {
                "state": "UNKNOWN",
                "reason": "observation_stale",
                "observed_at": snapshot["observed_at"],
                "last_valid_at": snapshot["last_valid_at"],
            }
        return snapshot

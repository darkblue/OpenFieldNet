"""Common process-local identity and shutdown state."""

import signal
import time
from dataclasses import dataclass, field
from threading import Event
from uuid import UUID, uuid4


@dataclass(frozen=True, slots=True)
class RuntimeIdentity:
    node_id: str
    session: UUID = field(default_factory=uuid4)
    began: float = field(default_factory=time.monotonic)

    @property
    def uptime_s(self) -> float:
        return round(time.monotonic() - self.began, 3)


def signal_stop() -> Event:
    stop = Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    return stop

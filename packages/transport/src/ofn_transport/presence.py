"""Transport presence signals describe reachability only."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True, slots=True)
class PresenceEvent:
    key: str
    present: bool
    observed_at: datetime
    source: str


PresenceListener = Callable[[PresenceEvent], None]


class PresenceProvider(Protocol):
    def declare(self, key: str): ...
    def watch(self, selector: str, listener: PresenceListener): ...


@dataclass(frozen=True, slots=True)
class LastWill:
    key: str
    payload: bytes
    expiry_s: int

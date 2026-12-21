"""Bounded admission for observations and replaceable simulation snapshots."""

from collections import Counter, OrderedDict
from datetime import datetime
from itertools import count
from queue import Empty
from threading import Lock

from ofn_protocol import Sample, Station, Telemetry

from .store import ObservationArrival, SampleArrival


def newer(event: Sample, pending: Sample) -> bool:
    return event.message_id != pending.message_id and (
        event.generation > pending.generation
        or (
            event.generation == pending.generation
            and event.session_id == pending.session_id
            and event.sequence > pending.sequence
        )
    )


class PendingTelemetry:
    def __init__(self, capacity: int):
        self.capacity = capacity
        self.items: OrderedDict[int, SampleArrival | ObservationArrival] = OrderedDict()
        self.samples: dict[str, dict[int, Sample]] = {}
        self.sources: OrderedDict[str, Counter[str]] = OrderedDict()
        self.positions = count()
        self.lock = Lock()

    def _count(self, device_id: str, outcome: str) -> None:
        counts = self.sources.setdefault(device_id, Counter())
        counts[outcome] += 1
        self.sources.move_to_end(device_id)
        if len(self.sources) > self.capacity:
            self.sources.popitem(last=False)

    def note_expired(self, event: Sample) -> None:
        with self.lock:
            self._count(event.device_id, "expired_snapshot")

    def counters(self, device_id: str) -> dict[str, int] | None:
        with self.lock:
            counts = self.sources.get(device_id)
            return dict(counts) if counts is not None else None

    def offer(self, item: SampleArrival | ObservationArrival) -> str:
        event = item[0]
        with self.lock:
            outcome = "queued"
            if isinstance(event, (Telemetry, Station)):
                pending = self.samples.get(event.device_id, {})
                if len(self.items) >= self.capacity:
                    if not pending or not all(newer(event, old) for old in pending.values()):
                        self._count(event.device_id, "queue_full")
                        return "queue_full"
                    oldest = next(iter(pending))
                    del pending[oldest]
                    del self.items[oldest]
                    outcome = "snapshot_replaced"
                position = next(self.positions)
                pending[position] = event
                self.samples[event.device_id] = pending
                self._count(event.device_id, outcome)
            elif len(self.items) >= self.capacity:
                return "queue_full"
            else:
                position = next(self.positions)
            self.items[position] = item
            return outcome

    def get_nowait(self) -> SampleArrival | ObservationArrival:
        with self.lock:
            if not self.items:
                raise Empty
            position, item = self.items.popitem(last=False)
            event = item[0]
            if isinstance(event, (Telemetry, Station)):
                pending = self.samples[event.device_id]
                del pending[position]
                if not pending:
                    del self.samples[event.device_id]
            return item

    def qsize(self) -> int:
        with self.lock:
            return len(self.items)

    def empty(self) -> bool:
        return self.qsize() == 0

    def oldest(self) -> datetime | None:
        with self.lock:
            item = next(iter(self.items.values()), None)
            return item[1] if item else None

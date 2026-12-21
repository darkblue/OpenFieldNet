"""Bounded admission for observations and replaceable simulation snapshots."""

from collections import deque
from datetime import datetime
from queue import Empty
from threading import Lock

from ofn_protocol import Sample, Station, Telemetry

from .store import ObservationArrival, SampleArrival


def newer(event: Sample, pending: Sample) -> bool:
    return event.generation > pending.generation or (
        event.generation == pending.generation
        and event.session_id == pending.session_id
        and event.sequence > pending.sequence
        and event.message_id != pending.message_id
    )


class PendingTelemetry:
    def __init__(self, capacity: int):
        self.capacity = capacity
        self.items: deque[SampleArrival | ObservationArrival] = deque()
        self.lock = Lock()

    def offer(self, item: SampleArrival | ObservationArrival) -> str:
        event = item[0]
        with self.lock:
            if len(self.items) < self.capacity:
                self.items.append(item)
                return "queued"
            if not isinstance(event, (Telemetry, Station)):
                return "queue_full"
            oldest = None
            for i, (pending, _) in enumerate(self.items):
                if (
                    not isinstance(pending, (Telemetry, Station))
                    or pending.device_id != event.device_id
                ):
                    continue
                if not newer(event, pending):
                    return "queue_full"
                if oldest is None:
                    oldest = i
            if oldest is None:
                return "queue_full"
            del self.items[oldest]
            self.items.append(item)
            return "snapshot_replaced"

    def get_nowait(self) -> SampleArrival | ObservationArrival:
        with self.lock:
            if not self.items:
                raise Empty
            return self.items.popleft()

    def qsize(self) -> int:
        with self.lock:
            return len(self.items)

    def empty(self) -> bool:
        return self.qsize() == 0

    def oldest(self) -> datetime | None:
        with self.lock:
            return self.items[0][1] if self.items else None

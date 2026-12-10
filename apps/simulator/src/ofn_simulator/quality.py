"""Packet-identity metrics measured on the simulated clock."""

from dataclasses import asdict, dataclass
from itertools import pairwise
from math import ceil
from statistics import mean


def percentiles(values: list[float]) -> dict:
    ordered = sorted(values)
    return {
        f"p{p}": round(ordered[ceil(len(ordered) * p / 100) - 1], 4) if ordered else None
        for p in (50, 95, 99)
    }


@dataclass(frozen=True)
class Delivery:
    sequence: int
    sent_s: float
    received_s: float
    size: int


class CommunicationQuality:
    def __init__(self):
        self.deliveries: list[Delivery] = []
        self.unique: set[int] = set()
        self.good_bytes = 0
        self.latest: float | None = None
        self.arrival_gaps: list[float] = []
        self.reordered = 0

    def accept(self, packet: Delivery) -> None:
        self.deliveries.append(packet)
        if packet.sequence not in self.unique:
            if self.latest is not None and packet.sent_s < self.latest:
                self.reordered += 1
            self.latest = max(
                packet.sent_s, self.latest if self.latest is not None else packet.sent_s
            )
            self.unique.add(packet.sequence)
            self.good_bytes += packet.size

    def age(self, at: float) -> float | None:
        return None if self.latest is None else round(max(0, at - self.latest), 4)

    def report(self, offered: int, duration: float, pending: int, outages) -> dict:
        received = len(self.deliveries)
        duplicate = received - len(self.unique)
        delays = [(x.received_s - x.sent_s) * 1000 for x in self.deliveries]
        variation = [abs(b - a) for a, b in pairwise(delays)]
        # Group deliveries by observation window to expose reception rate and AoI.
        width = max(1, ceil(duration / 30))
        trace = []
        newest = None
        offset = 0
        for start in range(0, ceil(duration), width):
            end = min(start + width, duration)
            batch = []
            while offset < received and self.deliveries[offset].received_s < end:
                row = self.deliveries[offset]
                batch.append(row)
                newest = max(row.sent_s, newest if newest is not None else row.sent_s)
                offset += 1
            trace.append(
                {
                    "end_s": end,
                    "message_rate_hz": round(len(batch) / (end - start), 4),
                    "aoi_s": None if newest is None else round(end - newest, 4),
                    "delay_ms": percentiles([(x.received_s - x.sent_s) * 1000 for x in batch]),
                }
            )
        recovery = []
        for outage in outages:
            end = outage.start_s + outage.duration_s
            first = next((x.received_s for x in self.deliveries if x.received_s >= end), None)
            recovery.append(
                {
                    "scheduled_resume_s": end,
                    "first_delivery_after_resume_s": None
                    if first is None
                    else round(first - end, 4),
                }
            )
        return {
            "provenance": "measured_in_simulation",
            "one_way_clock": "shared_virtual_clock",
            "offered_original": offered,
            "received": received,
            "received_unique": len(self.unique),
            "pending_copies": pending,
            "not_received_fraction": round((offered - len(self.unique)) / offered, 5)
            if offered
            else None,
            "duplicate_rate": round(duplicate / received, 5) if received else None,
            "out_of_order_rate": round(self.reordered / len(self.unique), 5)
            if self.unique
            else None,
            "delay_ms": percentiles(delays),
            "jitter_mean_absolute_delay_change_ms": round(mean(variation), 4)
            if variation
            else None,
            "goodput_bytes_per_s": round(self.good_bytes / duration, 4) if duration else None,
            "message_rate_hz": round(received / duration, 4) if duration else None,
            "aoi_s": self.age(duration),
            "simulated_recovery": recovery,
            "rtt_ms": None,
            "operation_response_ms": None,
            "connection_availability": None,
            "windows": trace,
            "delivery_sample": [asdict(row) for row in self.deliveries[-32:]],
        }

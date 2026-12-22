"""Compare prior FIFO admission with the candidate under the same stalled synthetic workload."""

import json
import resource
from collections import Counter
from datetime import UTC, datetime
from queue import Empty, Full, Queue
from time import perf_counter
from uuid import UUID

from ofn_center.pending_telemetry import PendingTelemetry
from ofn_protocol import Station
from ofn_simulator.station import observation

CAPACITY = 512
SOURCES = 8
PER_SOURCE = 512


def measure(items, candidate):
    fifo = PendingTelemetry(CAPACITY) if candidate else Queue(CAPACITY)
    counts: Counter[str] = Counter()
    latest = {}
    started = perf_counter()
    cpu_start = resource.getrusage(resource.RUSAGE_SELF)

    for arrival in items:
        if candidate:
            counts[fifo.offer(arrival)] += 1
        else:
            try:
                fifo.put_nowait(arrival)
                counts["queued"] += 1
            except Full:
                counts["queue_full"] += 1

    pending = fifo.qsize()
    while True:
        try:
            event, _ = fifo.get_nowait()
        except Empty:
            break
        latest[event.device_id] = event.sequence

    cpu_end = resource.getrusage(resource.RUSAGE_SELF)
    return {
        "counts": dict(counts),
        "drained": pending,
        "final_sequence_by_source": latest,
        "admission_and_drain_ms": round(1e3 * (perf_counter() - started), 3),
        "process_cpu_ms": round(
            1e3 * (cpu_end.ru_utime + cpu_end.ru_stime - cpu_start.ru_utime - cpu_start.ru_stime), 3
        ),
        "process_high_water_rss_kib": cpu_end.ru_maxrss,
    }


if __name__ == "__main__":
    now = datetime.now(UTC)
    arrivals = [
        (
            Station.model_validate(
                observation("station-fixed-01", seq, 1, UUID(int=node + 1), now).model_dump()
                | {"device_id": f"station-fixed-{node + 1:02}"}
            ),
            now,
        )
        for seq in range(1, PER_SOURCE + 1)
        for node in range(SOURCES)
    ]
    prior = measure(arrivals, False)
    candidate = measure(arrivals, True)
    assert prior["drained"] == candidate["drained"] == CAPACITY
    assert set(candidate["final_sequence_by_source"].values()) == {PER_SOURCE}
    print(
        json.dumps(
            {
                "source": "SYNTHETIC_SOFTWARE_ONLY",
                "clock": "process local monotonic elapsed and OS resource usage",
                "scenario": "consumer stalled until all interleaved inputs offered",
                "generated": len(arrivals),
                "queue_limit": CAPACITY,
                "trials": [{"baseline": prior, "candidate": candidate}],
            },
            indent=2,
        )
    )

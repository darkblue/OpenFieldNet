"""Deterministic impairment of replaceable synthetic telemetry only."""

import heapq
import random
from collections import Counter
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Outage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    start_s: float = Field(ge=0, allow_inf_nan=False)
    duration_s: float = Field(gt=0, allow_inf_nan=False)


class NetworkProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    seed: int = 0
    fixed_delay_ms: int = Field(default=0, ge=0, le=60000)
    random_delay_ms: int = Field(default=0, ge=0, le=60000)
    jitter_ms: int = Field(default=0, ge=0, le=60000)
    loss: float = Field(default=0, ge=0, le=1)
    duplicate: float = Field(default=0, ge=0, le=1)
    reorder: float = Field(default=0, ge=0, le=1)
    reorder_hold_ms: int = Field(default=1000, ge=1, le=60000)
    outages: tuple[Outage, ...] = Field(default=(), max_length=64)
    capacity: int = Field(default=256, ge=1, le=4096)

    @model_validator(mode="after")
    def ordered_windows(self):
        end = 0.0
        for outage in self.outages:
            if outage.start_s < end:
                raise ValueError("outage windows must be ordered and non-overlapping")
            end = outage.start_s + outage.duration_s
        return self


Count = Literal[
    "offered",
    "dropped_loss",
    "dropped_outage",
    "dropped_capacity",
    "duplicates",
    "reordered",
    "published",
    "unavailable",
]


class NetworkSimulation:
    def __init__(self, profile: NetworkProfile):
        self.profile = profile
        self.rng = random.Random(profile.seed)
        self.queue: list[tuple[float, int, bytes]] = []
        self.ordinal = 0
        self.counts: Counter[Count] = Counter()
        self.last_delivered = -1
        self.previous_time = 0.0

    def submit(self, payload: bytes, simulated_at: float, publish: Callable[[bytes], bool]) -> None:
        if simulated_at < self.previous_time:
            raise ValueError("scenario time moved backwards")
        self.previous_time = simulated_at
        p = self.profile
        self.counts["offered"] += 1
        if any(
            outage.start_s <= simulated_at < outage.start_s + outage.duration_s
            for outage in p.outages
        ):
            self.counts["dropped_outage"] += len(self.queue) + 1
            self.queue.clear()
            return
        if self.rng.random() < p.loss:
            self.counts["dropped_loss"] += 1
        else:
            hold_ms = p.reorder_hold_ms if self.rng.random() < p.reorder else 0
            offset = (
                p.fixed_delay_ms
                + self.rng.randint(0, p.random_delay_ms)
                + self.rng.randint(-p.jitter_ms, p.jitter_ms)
                + hold_ms
            )
            copies = 2 if self.rng.random() < p.duplicate else 1
            self.counts["duplicates"] += copies - 1
            for i in range(copies):
                if len(self.queue) >= p.capacity:
                    self.counts["dropped_capacity"] += 1
                    continue
                heapq.heappush(
                    self.queue, (simulated_at + max(0, offset) / 1000, self.ordinal + i, payload)
                )
            self.ordinal += copies
        self.advance(simulated_at, publish)

    def advance(self, simulated_at: float, publish: Callable[[bytes], bool]) -> None:
        """Deliver due packets without offering another sample."""
        if simulated_at < self.previous_time:
            raise ValueError("scenario time moved backwards")
        self.previous_time = simulated_at
        while self.queue and self.queue[0][0] <= simulated_at:
            _, ordinal, packet = heapq.heappop(self.queue)
            if publish(packet):
                if ordinal < self.last_delivered:
                    self.counts["reordered"] += 1
                self.last_delivered = max(self.last_delivered, ordinal)
                self.counts["published"] += 1
            else:
                self.counts["unavailable"] += 1

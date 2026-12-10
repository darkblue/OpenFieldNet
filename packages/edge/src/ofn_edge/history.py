"""The standalone history topic is independent of state and operation topics."""

import sqlite3
import time
from queue import Empty, Full, Queue
from typing import TYPE_CHECKING
from uuid import UUID

from .journal import Journal

if TYPE_CHECKING:
    from ofn_transport import Frame, Transport

PREFIX = "ofn/v1/edge-history"
MAX_WIRE_BYTES = 8192


def topic(node: str, kind: str) -> str:
    return f"{PREFIX}/{node}/{kind}"


class HistorySync:
    def __init__(self, transport: "Transport", node: str, journal: Journal):
        self.transport = transport
        self.node = node
        self.journal = journal
        self.acks: Queue[str] = Queue(maxsize=64)
        self.ready = False
        self.sent: dict[str, float] = {}

    def connection(self, ready: bool) -> None:
        self.ready = ready

    def receive(self, frame: "Frame") -> None:
        if (
            frame.retained
            or frame.replayed
            or len(frame.payload) != 36
            or frame.topic != topic(self.node, "ack")
        ):
            return
        try:
            self.acks.put_nowait(str(UUID(frame.payload.decode("ascii"))))
        except (ValueError, Full):
            pass

    def start(self) -> None:
        self.transport.start([(topic(self.node, "ack"), 1)], self.receive, self.connection)

    def exchange(self) -> None:
        for _ in range(64):
            try:
                key = self.acks.get_nowait()
            except Empty:
                break
            try:
                self.journal.confirm(key)
            except sqlite3.Error:
                # If arrivals refill the queue, the record remains pending and is resent.
                try:
                    self.acks.put_nowait(key)
                except Full:
                    pass
                raise
            self.sent.pop(key, None)
        if not self.ready:
            return
        now = time.monotonic()
        for key, payload in self.journal.records("events", 8, pending=True):
            if now - self.sent.get(key, float("-inf")) >= 2 and self.transport.publish(
                topic(self.node, "record"), payload.encode(), qos=1
            ):
                self.sent[key] = now

    def stop(self) -> None:
        self.transport.stop()
        self.ready = False
        self.exchange()

"""A standalone simulated station with SQLite reception journal and durable acknowledgement."""

import logging
import os
import signal
import sqlite3
import time
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event
from uuid import UUID, uuid4

from ofn_transport import Frame
from ofn_transport.mqtt import MqttTransport

from .backends import ARDU
from .evidence import ReceptionRecord, StationMetadata, TelemetryEvent, ack_topic, receipt_topic

LOG = logging.getLogger(__name__)
MAX_RECORDS = 20000


class Journal:
    def __init__(self, path: Path):
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS receptions ("
            "id TEXT PRIMARY KEY, payload TEXT NOT NULL, confirmed INT NOT NULL DEFAULT 0)"
        )
        self.db.execute("CREATE INDEX IF NOT EXISTS pending ON receptions(confirmed)")

    def store(self, record: ReceptionRecord) -> bool:
        with self.db:
            if self.db.execute("SELECT count(*) FROM receptions").fetchone()[0] >= MAX_RECORDS:
                return False
            self.db.execute(
                "INSERT INTO receptions(id,payload) VALUES (?,?)",
                (str(record.record_id), record.model_dump_json()),
            )
        return True

    def confirm(self, identifier: UUID) -> None:
        with self.db:
            self.db.execute("UPDATE receptions SET confirmed=1 WHERE id=?", (str(identifier),))

    def pending(self, limit: int) -> list[tuple[str, str]]:
        return self.db.execute(
            "SELECT id,payload FROM receptions WHERE confirmed=0 ORDER BY rowid LIMIT ?", (limit,)
        ).fetchall()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    station = StationMetadata.model_validate_json(
        Path(os.environ["OFN_STATION_CONFIG"]).read_bytes()
    )
    state = Path(os.environ["OFN_STATION_STATE"])
    journal = Journal(state / "station.db")
    destination, ack = receipt_topic(station.station_id), ack_topic(station.station_id)
    client = MqttTransport(station.station_id)
    incoming: Queue[Frame] = Queue(maxsize=256)
    stop = Event()
    session = uuid4()
    began = time.monotonic()

    def receive(frame: Frame) -> None:
        if frame.retained or frame.replayed or frame.topic not in (ARDU.evidence_topic, ack):
            return
        try:
            incoming.put_nowait(frame)
        except Full:
            LOG.warning("Station reception queue full identity=%s", station.station_id)

    def process(frame: Frame) -> None:
        if frame.topic == ack:
            journal.confirm(UUID(frame.payload.decode()))
            return
        event = TelemetryEvent.model_validate_json(frame.payload)
        east, north, up = station.position_enu_m
        elapsed = min(time.monotonic() - began, 60)
        pose = station.model_copy(
            update={"position_enu_m": (east + station.east_velocity_mps * elapsed, north, up)}
        )
        record = ReceptionRecord(
            station=pose,
            station_session=session,
            event=event,
            observed_at=frame.received_at,
        )
        if not journal.store(record):
            LOG.warning("Station journal quota reached identity=%s", station.station_id)

    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    client.start([(ARDU.evidence_topic, 0), (ack, 1)], receive, lambda _: None)
    last_sent: dict[str, float] = {}
    try:
        while not stop.is_set():
            try:
                packet = incoming.get(timeout=0.1)
                process(packet)
                if packet.topic == ack:
                    last_sent.pop(packet.payload.decode(), None)
            except Empty:
                pass
            except ValueError:
                LOG.warning("Rejected invalid station reception or acknowledgement")
            if client.connected:
                now = time.monotonic()
                for key, body in journal.pending(16):
                    if now - last_sent.get(key, float("-inf")) > 1 and client.publish(
                        destination, body.encode(), qos=1
                    ):
                        last_sent[key] = now
    finally:
        client.stop()
        journal.db.close()


if __name__ == "__main__":
    main()

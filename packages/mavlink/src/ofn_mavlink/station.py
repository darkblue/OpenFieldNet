"""Independent observation, local durability and an interruptible SITL backhaul."""

import json
import logging
import os
import signal
import sqlite3
import time
from datetime import UTC, datetime
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event
from uuid import UUID, uuid4

from ofn_transport import Frame, QoS
from ofn_transport.mqtt import MqttTransport
from ofn_transport.presence import LastWill

from .backends import ARDU
from .evidence import ReceptionRecord, StationMetadata, TelemetryEvent
from .membership import (
    PRESENCE_LEASE_S,
    Presence,
    StationConfig,
    StationNotice,
    station_topic,
)

LOG = logging.getLogger(__name__)
MAX_RECORDS = 20000
MAX_NOTICES = 2000


class Journal:
    def __init__(self, path: Path):
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        for table in ("receptions", "notices"):
            self.db.execute(
                f"CREATE TABLE IF NOT EXISTS {table} ("
                "id TEXT PRIMARY KEY, payload TEXT NOT NULL, confirmed INT NOT NULL DEFAULT 0)"
            )
            self.db.execute(f"CREATE INDEX IF NOT EXISTS {table}_pending ON {table}(confirmed)")
        self.db.execute("CREATE TABLE IF NOT EXISTS incarnation (counter INTEGER NOT NULL)")

    def next_incarnation(self) -> int:
        with self.db:
            self.db.execute(
                "INSERT INTO incarnation SELECT 0 WHERE NOT EXISTS (SELECT 1 FROM incarnation)"
            )
            return int(
                self.db.execute(
                    "UPDATE incarnation SET counter=counter+1 RETURNING counter"
                ).fetchone()[0]
            )

    def append(self, table, identifier, payload, limit) -> bool:
        with self.db:
            if self.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] >= limit:
                removed = self.db.execute(
                    f"DELETE FROM {table} WHERE rowid=(SELECT rowid FROM {table} "
                    "WHERE confirmed=1 ORDER BY rowid LIMIT 1)"
                )
                if not removed.rowcount:
                    return False
            self.db.execute(
                f"INSERT INTO {table}(id,payload) VALUES (?,?)", (str(identifier), payload)
            )
        return True

    def store(self, record: ReceptionRecord) -> bool:
        return self.append("receptions", record.record_id, record.model_dump_json(), MAX_RECORDS)

    def store_notice(self, record: StationNotice) -> bool:
        return self.append("notices", record.id, record.model_dump_json(), MAX_NOTICES)

    def confirm(self, identifier: UUID) -> None:
        with self.db:
            for table in ("receptions", "notices"):
                self.db.execute(f"UPDATE {table} SET confirmed=1 WHERE id=?", (str(identifier),))

    def pending(self, limit: int, table: str = "receptions") -> list[tuple[str, str]]:
        return self.db.execute(
            f"SELECT id,payload FROM {table} WHERE confirmed=0 ORDER BY rowid LIMIT ?", (limit,)
        ).fetchall()

    def backlog(self) -> int:
        return sum(
            self.db.execute(f"SELECT count(*) FROM {table} WHERE confirmed=0").fetchone()[0]
            for table in ("receptions", "notices")
        )


class StationAgent:
    def __init__(self, station: StationConfig, state: Path, split: bool):
        self.station = station
        self.identity = station.station_id
        self.state = state
        self.journal = Journal(state / "station.db")
        self.split = split
        self.incoming: Queue[Frame] = Queue(maxsize=256)
        self.session = uuid4()
        self.incarnation = self.journal.next_incarnation()
        self.connection = 0
        self.sequence = 0
        self.began = time.monotonic()
        self.latest: datetime | None = None
        self.full = False
        self.ack = station_topic(self.identity, "ack")
        self.presence = station_topic(self.identity, "presence")
        self.last_sent: dict[str, float] = {}
        self.backhaul: MqttTransport | None = None
        self.observation: MqttTransport | None = None
        self.ready = Event()
        self.retry_at = self.began
        self.next_heartbeat = self.began
        self.next_health = self.began
        self.was_ready = False
        self.was_observing = False

    def cursor(self):
        return {
            "station_id": self.identity,
            "session_id": self.session,
            "incarnation": self.incarnation,
            "connection": self.connection,
        }

    def notice(self, event) -> None:
        record = StationNotice(
            station_id=self.identity,
            session_id=self.session,
            at=datetime.now(UTC),
            event=event,
            pending=self.journal.backlog(),
        )
        if not self.journal.store_notice(record):
            LOG.warning("Station notice quota exhausted identity=%s", self.identity)

    def receive(self, frame: Frame) -> None:
        if frame.retained or frame.replayed or frame.topic not in (ARDU.evidence_topic, self.ack):
            return
        try:
            self.incoming.put_nowait(frame)
        except Full:
            LOG.warning("Station reception queue full identity=%s", self.identity)

    def pose(self, now: float) -> StationConfig:
        east, north, up = self.station.position_enu_m
        elapsed = min(now - self.began, 60)
        return self.station.model_copy(
            update={"position_enu_m": (east + self.station.east_velocity_mps * elapsed, north, up)}
        )

    def process(self, frame: Frame) -> None:
        if frame.topic == self.ack:
            identifier = UUID(frame.payload.decode())
            self.journal.confirm(identifier)
            self.last_sent.pop(str(identifier), None)
            return
        event = TelemetryEvent.model_validate_json(frame.payload)
        pose = StationMetadata.model_validate(
            self.pose(time.monotonic()).model_dump(exclude={"capabilities"})
        )
        self.latest = frame.received_at
        full = not self.journal.store(
            ReceptionRecord(
                station=pose,
                station_session=self.session,
                event=event,
                observed_at=frame.received_at,
            )
        )
        if full and not self.full:
            self.notice("storage_full")
        self.full = full

    def control(self) -> tuple[bool, bool]:
        try:
            control = json.loads((self.state / "simulation-links.json").read_text())
            return control.get("backhaul", True) is True, control.get("observation", True) is True
        except FileNotFoundError:
            return True, True
        except (OSError, ValueError, AttributeError):
            LOG.warning("Invalid simulation link selection identity=%s", self.identity)
            return False, False

    def start_backhaul(self, now: float) -> None:
        self.connection += 1
        self.retry_at = now + 5
        self.ready.clear()
        will = Presence(**self.cursor(), event="will")
        client = MqttTransport(
            self.identity, will=LastWill(self.presence, will.model_dump_json().encode(), 10)
        )
        subs: list[tuple[str, QoS]] = [(self.ack, 1)]
        if not self.split and self.station.capabilities.observation != "none":
            subs.append((ARDU.evidence_topic, 0))
        client.start(
            subs, self.receive, lambda value: self.ready.set() if value else self.ready.clear()
        )
        self.backhaul = client

    def links(self, now: float) -> tuple[bool, bool]:
        send, observe = self.control()
        observe &= self.station.capabilities.observation != "none"
        if self.split and observe and self.observation is None:
            self.observation = MqttTransport("observe-" + self.identity)
            self.observation.start([(ARDU.evidence_topic, 0)], self.receive, lambda _: None)
        if not observe and self.observation is not None:
            self.observation.stop()
            self.observation = None
        client = self.backhaul
        if client and (
            not send or (not self.ready.is_set() and (self.was_ready or now >= self.retry_at))
        ):
            if not send and client.connected:
                client.interrupt()
            else:
                client.stop()
            self.ready.clear()
            self.backhaul = None
            self.retry_at = now + 0.3
        if send and self.backhaul is None and now >= self.retry_at:
            self.start_backhaul(now)
        observing = observe and bool(
            self.observation.connected
            if self.split and self.observation
            else not self.split and self.ready.is_set()
        )
        return self.ready.is_set(), observing

    def publish(self, now: float, observing: bool) -> None:
        assert self.backhaul is not None
        if now >= self.next_heartbeat:
            self.sequence += 1
            at = datetime.now(UTC)
            recent = self.latest and (at - self.latest).total_seconds() < PRESENCE_LEASE_S
            report = Presence(
                **self.cursor(),
                event="heartbeat",
                sequence=self.sequence,
                at=at,
                station=self.pose(now),
                observation="observed"
                if observing and recent
                else "unknown"
                if observing
                else "unavailable",
                storage="full" if self.full else "available",
                pending=self.journal.backlog(),
                last_observed_at=self.latest,
            )
            self.backhaul.send_presence(
                self.presence, report.model_dump_json().encode(), PRESENCE_LEASE_S
            )
            self.next_heartbeat = now + 2
        for table, feed in (("receptions", "receive"), ("notices", "journal")):
            destination = station_topic(self.identity, feed)
            for key, payload in self.journal.pending(8, table):
                if now - self.last_sent.get(key, float("-inf")) > 1 and self.backhaul.publish(
                    destination, payload.encode(), qos=1
                ):
                    self.last_sent[key] = now

    def run(self, stop: Event) -> None:
        self.notice("started")
        try:
            while not stop.is_set():
                now = time.monotonic()
                ready, observing = self.links(now)
                if ready != self.was_ready:
                    self.notice("backhaul_connected" if ready else "backhaul_interrupted")
                    self.next_heartbeat = now
                    self.was_ready = ready
                if observing != self.was_observing:
                    self.notice("observation_connected" if observing else "observation_interrupted")
                    self.next_heartbeat = now
                    self.was_observing = observing
                if now >= self.next_health:
                    self.notice("health")
                    self.next_health = now + 15
                try:
                    frame = self.incoming.get(timeout=0.1)
                    if frame.topic == self.ack or observing:
                        self.process(frame)
                except Empty:
                    pass
                except ValueError:
                    LOG.warning("Rejected invalid station reception or acknowledgement")
                if ready:
                    self.publish(now, observing)
        finally:
            self.notice("leaving")
            if self.backhaul:
                if self.ready.is_set():
                    leave = Presence(**self.cursor(), event="leave", at=datetime.now(UTC))
                    self.backhaul.send_presence(
                        self.presence, leave.model_dump_json().encode(), 10, wait=True
                    )
                self.backhaul.stop()
            if self.observation:
                self.observation.stop()
            self.journal.db.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    station = StationConfig.model_validate_json(Path(os.environ["OFN_STATION_CONFIG"]).read_bytes())
    state = Path(os.environ["OFN_STATION_STATE"])
    stop = Event()
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, lambda *_: stop.set())
    StationAgent(station, state, os.getenv("OFN_STATION_SPLIT_LINKS") == "1").run(stop)


if __name__ == "__main__":
    main()

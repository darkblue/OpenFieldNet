import asyncio
import json
from datetime import UTC, datetime
from queue import Empty, Full, Queue
from threading import Event
from uuid import uuid4

from ofn_edge.history import topic as edge_topic
from ofn_protocol import STALE_SECONDS, Sample, decoder
from ofn_protocol.observation import StationObservation, observation_topic
from ofn_protocol.operations import PREFIX, Command, Receipt, SafetyNotice, Status, channel
from ofn_transport import Frame, QoS, Transport, topic
from ofn_transport.mqtt import MqttTransport
from prometheus_client import Counter, Gauge, Histogram
from sqlalchemy.exc import SQLAlchemyError

from .edge_history import EdgeArchive, is_history
from .operations import Operations
from .pending_telemetry import PendingTelemetry
from .store import EventStore, ObservationArrival, SampleArrival

SAMPLES = Counter("ofn_samples", "Telemetry processing outcomes", ["outcome"])
DEPTH = Gauge("ofn_queue_depth", "Pending state and station observations")
LATENCY = Histogram("ofn_commit_seconds", "Ingestion queue and database commit duration")
BROKER = Gauge("ofn_broker_connected", "Center subscription acknowledged")
BATCH_SIZE = Histogram(
    "ofn_ingest_batch_size",
    "Telemetry frames drained per write batch",
    buckets=(1, 4, 8, 16, 24, 32),
)
TELEMETRY_CAPACITY = 512
TELEMETRY_BATCH_SIZE = 32
CONFIRMATION_BURST = 8


def expired(event: Sample, received: datetime, now: datetime) -> bool:
    if (now - received).total_seconds() > STALE_SECONDS:
        return True
    if event.clock_quality == "simulated":
        return not -1 <= (now - event.captured_at).total_seconds() <= STALE_SECONDS
    return False


def log(event: str, **fields: object) -> None:
    print(json.dumps({"event": event, **fields}), flush=True)


class Ingest:
    def __init__(
        self,
        store: EventStore,
        operations: Operations | None = None,
        transport: Transport | None = None,
    ):
        self.operations = operations
        self.connection = uuid4()
        self.store = store
        self.queue = PendingTelemetry(TELEMETRY_CAPACITY)
        self.pending = Event()
        self.confirmations: Queue[tuple[str, bytes, datetime]] = Queue(maxsize=64)
        self.ready = False
        self.edge_history: EdgeArchive | None = None
        self.transport = transport if transport is not None else MqttTransport("center")

    def connection_changed(self, ready: bool) -> None:
        self.connection = uuid4()
        self.ready = ready
        BROKER.set(ready)
        if not ready and self.operations:
            self.operations.disconnect()
        log("broker_subscription", ready=ready)

    def message(self, msg: Frame) -> None:
        if self.edge_history and is_history(msg.topic):
            self.edge_history.offer(msg)
            return
        if msg.retained or msg.replayed or len(msg.payload) > 8192:
            SAMPLES.labels("rejected").inc()
            return
        if msg.topic.startswith(PREFIX + "/") and msg.topic.endswith("/status"):
            try:
                status = Status.model_validate_json(msg.payload)
                if (
                    self.operations
                    and msg.topic == channel(status.device_id, "status")
                    and status.fresh(datetime.now(UTC))
                ):
                    self.operations.observe(status)
                    self.transport.publish(channel(status.device_id, "lease"), msg.payload, qos=0)
            except ValueError:
                SAMPLES.labels("rejected").inc()
            return
        if msg.topic.startswith(PREFIX + "/"):
            try:
                self.confirmations.put_nowait((msg.topic, msg.payload, msg.received_at))
                self.pending.set()
            except Full:
                SAMPLES.labels("confirmation_queue_full").inc()
            return
        try:
            if msg.topic.startswith(observation_topic("")):
                observation = StationObservation.model_validate_json(msg.payload)
                if (
                    observation.source != "synthetic_telemetry_reception"
                    or msg.topic != observation_topic(observation.station_id)
                ):
                    raise ValueError("observation source mismatch")
                outcome = self.queue.offer((observation, msg.received_at))
            else:
                event = decoder.validate_json(msg.payload)
                if msg.topic != topic(event.device_id):
                    raise ValueError("topic identity mismatch")
                if expired(event, msg.received_at, datetime.now(UTC)):
                    self.queue.note_expired(event)
                    outcome = "expired_snapshot"
                else:
                    outcome = self.queue.offer((event, msg.received_at))
        except ValueError:
            outcome = "rejected"
        SAMPLES.labels(outcome).inc()
        DEPTH.set(self.queue.qsize())
        if outcome in ("queued", "snapshot_replaced"):
            self.pending.set()

    def process_batch(self) -> None:
        self.pending.clear()
        handled = False
        for _ in range(CONFIRMATION_BURST):
            try:
                destination, raw, _ = self.confirmations.get_nowait()
            except Empty:
                break
            self._confirm(destination, raw)
            handled = True
        telemetry: list[SampleArrival] = []
        observations: list[ObservationArrival] = []
        drained = 0
        for _ in range(TELEMETRY_BATCH_SIZE):
            try:
                event, received = self.queue.get_nowait()
            except Empty:
                break
            drained += 1
            if isinstance(event, StationObservation):
                observations.append((event, received))
            elif expired(event, received, datetime.now(UTC)):
                self.queue.note_expired(event)
                SAMPLES.labels("expired_snapshot").inc()
            else:
                telemetry.append((event, received))
        if drained:
            DEPTH.set(self.queue.qsize())
            BATCH_SIZE.observe(drained)
            self._persist(telemetry, observations)
        elif not handled:
            self.pending.wait(0.25)

    def _persist(
        self, telemetry: list[SampleArrival], observations: list[ObservationArrival]
    ) -> None:
        if telemetry:
            try:
                outcomes = self.store.save_many(telemetry)
            except SQLAlchemyError as exc:
                SAMPLES.labels("database_error").inc(len(telemetry))
                log("database_write_failed", error=type(exc).__name__, frames=len(telemetry))
            else:
                committed_at = datetime.now(UTC)
                committed = sum(outcomes)
                SAMPLES.labels("committed").inc(committed)
                SAMPLES.labels("duplicate").inc(len(outcomes) - committed)
                for _, received in telemetry:
                    LATENCY.observe(max(0, (committed_at - received).total_seconds()))
        if observations:
            try:
                outcomes = self.store.save_observations(observations)
            except SQLAlchemyError as exc:
                SAMPLES.labels("observation_database_error").inc(len(observations))
                log("observation_write_failed", error=type(exc).__name__, frames=len(observations))
            else:
                committed = sum(outcomes)
                SAMPLES.labels("observation_committed").inc(committed)
                SAMPLES.labels("observation_duplicate").inc(len(outcomes) - committed)

    def _confirm(self, destination: str, raw: bytes) -> None:
        if self.operations is None:
            return
        try:
            if destination.endswith("/notice"):
                notice = SafetyNotice.model_validate_json(raw)
                if destination == channel(notice.device_id, "notice"):
                    self.operations.notice(notice)
                    self.transport.publish(
                        channel(notice.device_id, "settled"), str(notice.event_id).encode(), qos=0
                    )
                return
            result = Receipt.model_validate_json(raw)
            if destination == channel(result.device_id, "receipt") and self.operations.confirm(
                result
            ):
                self.transport.publish(
                    channel(result.device_id, "settled"), str(result.request_id).encode(), qos=0
                )
        except ValueError:
            SAMPLES.labels("rejected").inc()
        except SQLAlchemyError as exc:
            SAMPLES.labels("confirmation_database_error").inc()
            log("confirmation_write_failed", error=type(exc).__name__)

    def dispatcher(self):
        connection = self.connection

        def publish(command: Command) -> bool:
            if (
                not self.ready
                or connection != self.connection
                or not command.valid_at(datetime.now(UTC))
            ):
                return False
            return self.transport.publish(
                channel(command.device_id, "request"), command.model_dump_json().encode()
            )

        return publish

    async def run(self) -> None:
        subscriptions: list[tuple[str, QoS]] = [
            (topic("+"), 0),
            (observation_topic("+"), 0),
            (channel("+", "status"), 0),
            (channel("+", "receipt"), 1),
            (channel("+", "notice"), 1),
        ]
        if self.edge_history:
            subscriptions.append((edge_topic("+", "record"), 1))
        self.transport.start(subscriptions, self.message, self.connection_changed)
        try:
            while True:
                await asyncio.to_thread(self.process_batch)
        finally:
            await asyncio.to_thread(self.transport.stop)

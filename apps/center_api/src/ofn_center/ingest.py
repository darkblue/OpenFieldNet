import asyncio
import json
from datetime import UTC, datetime
from queue import Empty, Full, Queue
from uuid import uuid4

from ofn_protocol import decoder
from ofn_protocol.observation import StationObservation, observation_topic
from ofn_protocol.operations import PREFIX, Command, Receipt, SafetyNotice, Status, channel
from ofn_transport import Frame, Transport, topic
from ofn_transport.mqtt import MqttTransport
from prometheus_client import Counter, Gauge, Histogram
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from .operations import Operations
from .store import EventStore

SAMPLES = Counter("ofn_samples", "Telemetry processing outcomes", ["outcome"])
DEPTH = Gauge("ofn_queue_depth", "Pending replaceable state samples")
LATENCY = Histogram("ofn_commit_seconds", "Ingestion queue and database commit duration")
BROKER = Gauge("ofn_broker_connected", "Center subscription acknowledged")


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
        self.queue: Queue[tuple[str, bytes, datetime]] = Queue(maxsize=128)
        self.confirmations: Queue[tuple[str, bytes, datetime]] = Queue(maxsize=64)
        self.ready = False
        self.transport = transport if transport is not None else MqttTransport("center")

    def connection_changed(self, ready: bool) -> None:
        self.connection = uuid4()
        self.ready = ready
        BROKER.set(ready)
        if not ready and self.operations:
            self.operations.disconnect()
        log("broker_subscription", ready=ready)

    def message(self, msg: Frame) -> None:
        if msg.retained or len(msg.payload) > 8192:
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
        try:
            pending = self.confirmations if msg.topic.startswith(PREFIX + "/") else self.queue
            pending.put_nowait((msg.topic, msg.payload, msg.received_at))
            DEPTH.set(self.queue.qsize())
        except Full:
            SAMPLES.labels(
                "confirmation_queue_full" if pending is self.confirmations else "queue_full"
            ).inc()

    def process_one(self) -> None:
        try:
            channel, raw, received = self.confirmations.get_nowait()
        except Empty:
            try:
                channel, raw, received = self.queue.get(timeout=0.25)
            except Empty:
                return
        DEPTH.set(self.queue.qsize())
        try:
            if channel.startswith(observation_topic("")):
                observation = StationObservation.model_validate_json(raw)
                if (
                    observation.source != "synthetic_telemetry_reception"
                    or observation_topic(observation.station_id) != channel
                ):
                    raise ValueError("observation source mismatch")
                self.store.save_observation(observation)
                return
            if channel.startswith(PREFIX + "/"):
                if channel.endswith("/notice") and self.operations:
                    notice = SafetyNotice.model_validate_json(raw)
                    if channel == f"{PREFIX}/{notice.device_id}/notice":
                        self.operations.notice(notice)
                        self.transport.publish(
                            f"{PREFIX}/{notice.device_id}/settled",
                            str(notice.event_id).encode(),
                            qos=0,
                        )
                    return
                result = Receipt.model_validate_json(raw)
                if (
                    self.operations
                    and channel == f"{PREFIX}/{result.device_id}/receipt"
                    and self.operations.confirm(result)
                ):
                    self.transport.publish(
                        f"{PREFIX}/{result.device_id}/settled",
                        str(result.request_id).encode(),
                        qos=0,
                    )
                return
            event = decoder.validate_json(raw)
            if channel != topic(event.device_id):
                raise ValueError("topic identity mismatch")
            inserted = self.store.save(event, received)
            LATENCY.observe(max(0, (datetime.now(UTC) - received).total_seconds()))
            SAMPLES.labels("committed" if inserted else "duplicate").inc()
        except (ValidationError, ValueError):
            SAMPLES.labels("rejected").inc()
        except SQLAlchemyError as exc:
            SAMPLES.labels("database_error").inc()
            log("database_write_failed", error=type(exc).__name__)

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
        self.transport.start(
            [
                (topic("+"), 0),
                (observation_topic("+"), 0),
                (channel("+", "status"), 0),
                (channel("+", "receipt"), 1),
                (channel("+", "notice"), 1),
            ],
            self.message,
            self.connection_changed,
        )
        try:
            while True:
                await asyncio.to_thread(self.process_one)
        finally:
            await asyncio.to_thread(self.transport.stop)

import asyncio
import json
from datetime import UTC, datetime
from queue import Empty, Full, Queue
from uuid import uuid4

import paho.mqtt.client as mqtt
from ofn_protocol import decoder
from ofn_protocol.operations import PREFIX, Command, Receipt, SafetyNotice, Status, channel
from ofn_transport import client, start, stop, topic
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
    def __init__(self, store: EventStore, operations: Operations | None = None):
        self.operations = operations
        self.connection = uuid4()
        self.store = store
        self.queue: Queue[tuple[str, bytes, datetime]] = Queue(maxsize=128)
        self.ready = False
        self.client = client("center")
        self.client.on_connect = self.connected
        self.client.on_disconnect = self.disconnected
        self.client.on_subscribe = self.subscribed
        self.client.on_message = self.message

    def connected(self, c, userdata, flags, reason, props):
        if not reason.is_failure:
            self.connection = uuid4()
            c.subscribe(
                [
                    (topic("+"), 0),
                    (channel("+", "status"), 0),
                    (channel("+", "receipt"), 1),
                    (channel("+", "notice"), 1),
                ]
            )

    def subscribed(self, c, userdata, mid, reasons, props):
        self.ready = bool(reasons) and all(not reason.is_failure for reason in reasons)
        BROKER.set(self.ready)
        log("broker_subscription", ready=self.ready)

    def disconnected(self, *args):
        self.ready = False
        self.connection = uuid4()
        if self.operations:
            self.operations.disconnect()
        BROKER.set(0)
        log("broker_disconnected")

    def message(self, c: mqtt.Client, userdata, msg: mqtt.MQTTMessage) -> None:
        if msg.retain or len(msg.payload) > 8192:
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
                    c.publish(channel(status.device_id, "lease"), msg.payload, qos=0, retain=False)
            except ValueError:
                SAMPLES.labels("rejected").inc()
            return
        try:
            self.queue.put_nowait((msg.topic, msg.payload, datetime.now(UTC)))
            DEPTH.set(self.queue.qsize())
        except Full:
            SAMPLES.labels("queue_full").inc()

    def process_one(self) -> None:
        try:
            channel, raw, received = self.queue.get(timeout=0.25)
        except Empty:
            return
        DEPTH.set(self.queue.qsize())
        try:
            if channel.startswith(PREFIX + "/"):
                if channel.endswith("/notice") and self.operations:
                    notice = SafetyNotice.model_validate_json(raw)
                    if channel == f"{PREFIX}/{notice.device_id}/notice":
                        self.operations.notice(notice)
                        self.client.publish(
                            f"{PREFIX}/{notice.device_id}/settled",
                            str(notice.event_id),
                            qos=0,
                            retain=False,
                        )
                    return
                result = Receipt.model_validate_json(raw)
                if (
                    self.operations
                    and channel == f"{PREFIX}/{result.device_id}/receipt"
                    and self.operations.confirm(result)
                ):
                    self.client.publish(
                        f"{PREFIX}/{result.device_id}/settled",
                        str(result.request_id),
                        qos=0,
                        retain=False,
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
            return (
                self.client.publish(
                    channel(command.device_id, "request"),
                    command.model_dump_json(),
                    qos=0,
                    retain=False,
                ).rc
                == mqtt.MQTT_ERR_SUCCESS
            )

        return publish

    async def run(self) -> None:
        start(self.client)
        try:
            while True:
                await asyncio.to_thread(self.process_one)
        finally:
            await asyncio.to_thread(stop, self.client)

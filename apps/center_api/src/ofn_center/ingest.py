import asyncio
import json
from datetime import UTC, datetime
from queue import Empty, Full, Queue

import paho.mqtt.client as mqtt
from ofn_protocol import decoder
from ofn_transport import client, start, stop, topic
from prometheus_client import Counter, Gauge, Histogram
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from .store import EventStore

SAMPLES = Counter("ofn_samples", "Telemetry processing outcomes", ["outcome"])
DEPTH = Gauge("ofn_queue_depth", "Pending replaceable state samples")
LATENCY = Histogram("ofn_commit_seconds", "Ingestion queue and database commit duration")
BROKER = Gauge("ofn_broker_connected", "Center subscription acknowledged")


def log(event: str, **fields: object) -> None:
    print(json.dumps({"event": event, **fields}), flush=True)


class Ingest:
    def __init__(self, store: EventStore):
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
            c.subscribe(topic("+"), qos=0)

    def subscribed(self, c, userdata, mid, reasons, props):
        self.ready = bool(reasons) and all(not reason.is_failure for reason in reasons)
        BROKER.set(self.ready)
        log("broker_subscription", ready=self.ready)

    def disconnected(self, *args):
        self.ready = False
        BROKER.set(0)
        log("broker_disconnected")

    def message(self, c: mqtt.Client, userdata, msg: mqtt.MQTTMessage) -> None:
        if msg.retain or len(msg.payload) > 8192:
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

    async def run(self) -> None:
        start(self.client)
        try:
            while True:
                await asyncio.to_thread(self.process_one)
        finally:
            await asyncio.to_thread(stop, self.client)

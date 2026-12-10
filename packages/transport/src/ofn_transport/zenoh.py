"""Optional official Zenoh 1.10 mTLS client for isolated lab telemetry."""

import json
from collections import Counter
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Thread

import zenoh

from . import Capabilities, ConnectionListener, Frame, QoS, Receiver
from .presence import PresenceEvent, PresenceListener

PREFIX = "ofn/lab/phase05/"
MAX_PAYLOAD = 8192


def client_config(endpoint: str, certs: Path, identity: str) -> zenoh.Config:
    if not endpoint.startswith("tls/"):
        raise ValueError("The Zenoh lab requires a TLS endpoint")
    return zenoh.Config.from_json5(
        json.dumps(
            {
                "mode": "client",
                "scouting": {"multicast": {"enabled": False}, "gossip": {"enabled": False}},
                "connect": {"endpoints": [endpoint], "timeout_ms": 2500},
                "transport": {
                    "link": {
                        "rx": {"max_message_size": 65536},
                        "tls": {
                            "enable_mtls": True,
                            "root_ca_certificate": str(certs / "ca.crt"),
                            "connect_certificate": str(certs / identity / "tls.crt"),
                            "connect_private_key": str(certs / identity / "tls.key"),
                        },
                    },
                },
            }
        )
    )


class ZenohTransport:
    capabilities = Capabilities(
        "zenoh", "1.10.2", "router pub/sub and query", "mutual TLS", query=True
    )

    def __init__(self, identity: str, endpoint: str, certs: Path):
        self.config = client_config(endpoint, certs, identity)
        self.session: zenoh.Session | None = None
        self.errors: Counter[str] = Counter()
        self.stats: Counter[str] = Counter()
        self.stop_event = Event()
        self.watcher: Thread | None = None

    @property
    def connected(self) -> bool:
        session = self.session
        return bool(session and not session.is_closed() and session.info.routers_zid())

    def start(
        self,
        subscriptions: Iterable[tuple[str, QoS]],
        receive: Receiver,
        on_ready: ConnectionListener,
    ) -> None:
        if self.session is not None:
            raise RuntimeError("Zenoh transport already started")
        subscriptions = list(subscriptions)
        if any(qos != 0 or not topic.startswith(PREFIX) for topic, qos in subscriptions):
            raise ValueError("Zenoh subscriptions require a lab key expression and no MQTT QoS")
        self.stop_event.clear()
        try:
            self.session = zenoh.open(self.config)
        except zenoh.ZError:
            self.errors["connect_failed"] += 1
            on_ready(False)
            return

        def deliver(sample: zenoh.Sample) -> None:
            payload = sample.payload.to_bytes()
            if len(payload) > MAX_PAYLOAD or sample.kind != zenoh.SampleKind.PUT:
                self.errors["ingress_rejected"] += 1
                return
            self.stats["received"] += 1
            self.stats["received_bytes"] += len(payload)
            receive(Frame(str(sample.key_expr), payload, datetime.now(UTC), qos=None))

        try:
            self.subscribers = [
                self.session.declare_subscriber(key, deliver, allowed_origin=zenoh.Locality.REMOTE)
                for key, _ in subscriptions
            ]
        except zenoh.ZError:
            self.errors["subscribe_failed"] += 1
            self.session.close()
            self.session = None
            on_ready(False)
            return

        def watch() -> None:
            previous = None
            while not self.stop_event.is_set():
                ready = self.connected
                if previous != ready:
                    on_ready(ready)
                    if previous is not None and not ready:
                        self.errors["disconnected"] += 1
                    previous = ready
                self.stop_event.wait(0.2)
            if previous:
                on_ready(False)

        self.watcher = Thread(target=watch, name="zenoh-link", daemon=True)
        self.watcher.start()

    def stop(self) -> None:
        self.stop_event.set()
        if self.watcher is not None:
            self.watcher.join()
            self.watcher = None
        if self.session is not None:
            self.session.close()
            self.session = None

    def publish(self, destination: str, payload: bytes, qos: QoS = 0) -> bool:
        session = self.session
        if (
            not session
            or not self.connected
            or qos != 0
            or not destination.startswith(PREFIX)
            or len(payload) > MAX_PAYLOAD
        ):
            self.errors["publish_rejected"] += 1
            return False
        try:
            session.put(
                destination,
                payload,
                congestion_control=zenoh.CongestionControl.DROP,
                allowed_destination=zenoh.Locality.REMOTE,
            )
        except zenoh.ZError:
            self.errors["publish_failed"] += 1
            return False
        self.stats["accepted"] += 1
        self.stats["accepted_bytes"] += len(payload)
        return True

    def serve_snapshot(self, key: str, snapshot: Callable[[], bytes]):
        if self.session is None or not key.startswith(PREFIX):
            raise ValueError("Snapshots require a connected lab transport")

        def respond(query: zenoh.Query) -> None:
            data = snapshot()
            if len(data) <= MAX_PAYLOAD:
                query.reply(key, data)

        return self.session.declare_queryable(key, respond, complete=True)

    def query(self, key: str) -> list[bytes]:
        if self.session is None or not key.startswith(PREFIX):
            raise ValueError("Queries require a connected lab transport")
        results: list[bytes] = []
        for item in self.session.get(key, timeout=1):
            if item.ok and len(results) < 16:
                data = item.ok.payload.to_bytes()
                if len(data) <= MAX_PAYLOAD:
                    results.append(data)
        return results


class ZenohPresenceProvider:
    """Observe native Liveliness in the private experimental router."""

    prefix = "ofn/lab/phase52/presence/"

    def __init__(self, session: zenoh.Session):
        self.liveliness = session.liveliness()

    def declare(self, key: str):
        if not key.startswith(self.prefix):
            raise ValueError("Use the isolated presence namespace")
        return self.liveliness.declare_token(key)

    def watch(self, selector: str, listener: PresenceListener):
        if not selector.startswith(self.prefix):
            raise ValueError("Use the isolated presence namespace")

        def deliver(sample: zenoh.Sample):
            listener(
                PresenceEvent(
                    str(sample.key_expr),
                    sample.kind == zenoh.SampleKind.PUT,
                    datetime.now(UTC),
                    "zenoh_liveliness",
                )
            )

        return self.liveliness.declare_subscriber(selector, deliver, history=True)

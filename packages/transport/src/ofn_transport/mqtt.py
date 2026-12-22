import json
import os
import ssl
from collections import Counter
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock

import paho.mqtt.client as mqtt

from . import PREFIX, Capabilities, ConnectionListener, Frame, QoS, Receiver
from .presence import LastWill, PresenceEvent, PresenceListener


def client_context(base: Path, identity: str) -> ssl.SSLContext:
    context = ssl.create_default_context(cafile=str(base / "ca.crt"))
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(str(base / identity / "tls.crt"), str(base / identity / "tls.key"))
    return context


class MqttTransport:
    capabilities = Capabilities(
        "mqtt", "5", "brokered topic pub/sub", "mutual TLS", mqtt_qos=(0, 1, 2)
    )

    def __init__(
        self,
        identity: str,
        *,
        host: str | None = None,
        port: int | None = None,
        certs: str | None = None,
        will: LastWill | None = None,
    ):
        base = Path(certs or os.environ["OFN_CERTS"])
        self.host = host if host is not None else os.environ.get("MQTT_HOST", "broker")
        self.port = port if port is not None else int(os.getenv("MQTT_PORT", "8883"))
        self.identity = identity
        self.errors: Counter[str] = Counter()
        self.tls_version: str | None = None
        self._state_lock = Lock()
        self._state_inflight: mqtt.MQTTMessageInfo | None = None
        self.will = will
        self._client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=identity,
            protocol=mqtt.MQTTv5,
            reconnect_on_failure=will is None,
        )
        if will:
            props = mqtt.Properties(mqtt.PacketTypes.WILLMESSAGE)
            props.MessageExpiryInterval = will.expiry_s
            self._client.will_set(will.key, will.payload, qos=1, retain=False, properties=props)
        self._client.tls_set_context(client_context(base, identity))
        self._client.reconnect_delay_set(1, 8)
        self._client.max_queued_messages_set(16)

    @property
    def connected(self) -> bool:
        return self._client.is_connected()

    def start(
        self,
        subscriptions: Iterable[tuple[str, QoS]],
        receive: Receiver,
        on_ready: ConnectionListener,
    ) -> None:
        topics = list(subscriptions)

        def connected(c, userdata, flags, reason, props):
            if reason.is_failure:
                self.errors["connection_rejected"] += 1
                return
            sock = c.socket()
            self.tls_version = sock.version() if isinstance(sock, ssl.SSLSocket) else None
            with self._state_lock:
                self._state_inflight = None
            if topics:
                c.subscribe(topics)
            else:
                on_ready(True)

        def subscribed(c, userdata, mid, reasons, props):
            ready = bool(reasons) and all(not reason.is_failure for reason in reasons)
            if not ready:
                self.errors["subscription_rejected"] += 1
            on_ready(ready)

        def disconnected(c, userdata, flags, reason, props):
            self.tls_version = None
            if reason.is_failure:
                self.errors["disconnect"] += 1
            on_ready(False)

        def message(c, userdata, msg):
            receive(Frame(msg.topic, msg.payload, datetime.now(UTC), msg.qos, msg.retain))

        self._client.on_connect = connected
        self._client.on_connect_fail = lambda *_: self.errors.update(["connection_failed"])
        self._client.on_subscribe = subscribed
        self._client.on_disconnect = disconnected
        self._client.on_message = message
        props = mqtt.Properties(mqtt.PacketTypes.CONNECT)
        props.SessionExpiryInterval = 0
        self._client.connect_async(
            self.host,
            self.port,
            keepalive=5 if self.will else 15,
            clean_start=True,
            properties=props,
        )
        self._client.loop_start()

    def stop(self) -> None:
        self._client.disconnect()
        self._client.loop_stop()

    def publish(self, destination: str, payload: bytes, qos: QoS = 0) -> bool:
        if qos == 0 and destination.startswith(PREFIX + "/") and destination.endswith("/telemetry"):
            with self._state_lock:
                # Accept at most one simulated snapshot that Paho has yet to hand
                # to the socket. The source offers a new snapshot at the next tick.
                if not self.connected:
                    self.errors["publish_unavailable"] += 1
                    return False
                if self._state_inflight is not None and not self._state_inflight.is_published():
                    self.errors["snapshot_send_busy"] += 1
                    return False
                props = mqtt.Properties(mqtt.PacketTypes.PUBLISH)
                props.MessageExpiryInterval = 5
                queued = self._client.publish(
                    destination, payload, qos=qos, retain=False, properties=props
                )
                if queued.rc == mqtt.MQTT_ERR_SUCCESS:
                    self._state_inflight = queued
                    return True
                self.errors["publish_unavailable"] += 1
                return False
        if (
            self.connected
            and self._client.publish(destination, payload, qos=qos, retain=False).rc
            == mqtt.MQTT_ERR_SUCCESS
        ):
            return True
        self.errors["publish_unavailable"] += 1
        return False

    def send_presence(self, destination: str, payload: bytes, expiry_s: int, wait=False) -> bool:
        if not self.connected:
            return False
        props = mqtt.Properties(mqtt.PacketTypes.PUBLISH)
        props.MessageExpiryInterval = expiry_s
        published = self._client.publish(destination, payload, qos=1, properties=props)
        if published.rc != mqtt.MQTT_ERR_SUCCESS:
            return False
        if wait:
            published.wait_for_publish(timeout=2)
            return published.is_published()
        return True

    def interrupt(self) -> None:
        """Drop the scoped simulation link and have the broker publish its Will."""
        reason = mqtt.ReasonCode(mqtt.PacketTypes.DISCONNECT, "Disconnect with will message")
        self._client.disconnect(reasoncode=reason)
        self._client.loop_stop()

    def probe_denial(self, destinations: Iterable[str]) -> list[int]:
        """Inspect actual MQTT acknowledgements for the deployment ACL test."""
        from threading import Event

        ready = Event()
        response = Event()
        codes: list[int] = []

        def acknowledged(c, userdata, mid, reason, props):
            codes.append(reason.value)
            response.set()

        self._client.on_publish = acknowledged
        self.start([], lambda _: None, lambda active: ready.set() if active else ready.clear())
        try:
            if not ready.wait(5):
                raise TimeoutError("MQTT TLS handshake")
            for destination in destinations:
                response.clear()
                if not self.publish(destination, b"{}", 1) or not response.wait(4):
                    raise TimeoutError("MQTT PUBACK")
        finally:
            self.stop()
        return codes


class MqttPresenceProvider:
    """Decode expiring station announcements from a shared MQTT subscription."""

    def __init__(self):
        self.listeners: list[tuple[str, PresenceListener]] = []

    def watch(self, selector: str, listener: PresenceListener):
        subscription = (selector, listener)
        self.listeners.append(subscription)

        def stop():
            self.listeners.remove(subscription)

        return stop

    def deliver(self, frame: Frame) -> None:
        if frame.retained or frame.replayed:
            return
        if not any(mqtt.topic_matches_sub(selector, frame.topic) for selector, _ in self.listeners):
            return
        document = json.loads(frame.payload)
        if not isinstance(document, dict) or document.get("event") not in (
            "heartbeat",
            "will",
            "leave",
        ):
            raise ValueError("Invalid MQTT presence announcement")
        event = PresenceEvent(
            frame.topic, document["event"] == "heartbeat", frame.received_at, "mqtt5", frame.payload
        )
        for selector, listener in self.listeners:
            if mqtt.topic_matches_sub(selector, event.key):
                listener(event)

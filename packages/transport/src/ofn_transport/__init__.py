import os
from pathlib import Path
from typing import Protocol

import paho.mqtt.client as mqtt

PREFIX = "ofn/v1/sim"


def topic(identity: str) -> str:
    return f"{PREFIX}/{identity}/telemetry"


class Transport(Protocol):
    def publish_state(self, identity: str, payload: bytes) -> bool: ...


def client(identity: str) -> mqtt.Client:
    base = Path(os.environ["OFN_CERTS"])
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=identity, protocol=mqtt.MQTTv5)
    c.tls_set(
        str(base / "ca.crt"), str(base / identity / "tls.crt"), str(base / identity / "tls.key")
    )
    c.reconnect_delay_set(1, 8)
    c.max_queued_messages_set(16)
    return c


def start(c: mqtt.Client) -> None:
    c.connect_async(
        os.getenv("MQTT_HOST", "broker"),
        int(os.getenv("MQTT_PORT", "8883")),
        keepalive=15,
        clean_start=True,
    )
    c.loop_start()


def stop(c: mqtt.Client) -> None:
    c.disconnect()
    c.loop_stop()


class Publisher:
    def __init__(self, identity: str):
        self.identity = identity
        self.client = client(identity)

    def publish_state(self, identity: str, payload: bytes) -> bool:
        if identity != self.identity or not self.client.is_connected():
            return False
        info = self.client.publish(topic(identity), payload, qos=0, retain=False)
        return info.rc == mqtt.MQTT_ERR_SUCCESS

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Literal, Protocol

PREFIX = "ofn/v1/sim"
QoS = Literal[0, 1, 2]


def topic(identity: str) -> str:
    return f"{PREFIX}/{identity}/telemetry"


@dataclass(frozen=True, slots=True)
class Capabilities:
    protocol: str
    version: str
    model: str
    authentication: str
    binary: bool = True
    query: bool = False
    mqtt_qos: tuple[QoS, ...] = ()
    durable_ack: bool = False


@dataclass(frozen=True, slots=True)
class Frame:
    topic: str
    payload: bytes
    received_at: datetime
    qos: int | None = 0
    retained: bool = False
    replayed: bool = False

    @property
    def source(self) -> str:
        return self.topic.rsplit("/", 2)[-2]


Receiver = Callable[[Frame], None]
ConnectionListener = Callable[[bool], None]


class Transport(Protocol):
    @property
    def capabilities(self) -> Capabilities: ...
    @property
    def connected(self) -> bool: ...
    def start(
        self,
        subscriptions: Iterable[tuple[str, QoS]],
        receive: Receiver,
        on_ready: ConnectionListener,
    ) -> None: ...
    def stop(self) -> None: ...
    def publish(self, destination: str, payload: bytes, qos: QoS = 0) -> bool: ...


class MockTransport:
    """Deterministic transport for fixture injection and policy tests."""

    capabilities = Capabilities("mock", "1", "fixture callbacks", "none")

    def __init__(self) -> None:
        self.connected = False
        self.sent: list[Frame] = []

    def start(self, subscriptions, receive, on_ready):
        self.receive = receive
        self.on_ready = on_ready
        self.connected = True
        on_ready(True)

    def stop(self):
        self.connected = False
        self.on_ready(False)

    def publish(self, destination, payload, qos=0):
        if self.connected:
            self.sent.append(Frame(destination, payload, datetime.now(UTC), qos))
        return self.connected

    def inject(self, frame: Frame) -> None:
        if self.connected:
            self.receive(frame)


class ReplayTransport(MockTransport):
    """Explicitly advance archived telemetry through normal receive callbacks."""

    capabilities = Capabilities("replay", "1", "archived local frames", "none")

    def replay(self, frames: Iterable[Frame]) -> int:
        count = 0
        for frame in frames:
            if (
                self.connected
                and frame.topic.startswith(PREFIX + "/")
                and frame.topic.endswith("/telemetry")
            ):
                self.inject(replace(frame, replayed=True))
                count += 1
        return count

import time
from datetime import UTC, datetime, timedelta
from threading import RLock
from uuid import UUID, uuid4

from ofn_protocol import ReceiverQuality, Telemetry
from ofn_protocol.operations import Aircraft, Command, Status, channel
from ofn_transport import Frame, Transport, topic
from ofn_transport.mqtt import MqttTransport

from .network import NetworkProfile, NetworkSimulation
from .patrol import Ledger


class VirtualPatrol:
    """The MQTT receiver can change only this process's synthetic animation."""

    def __init__(
        self,
        device: Aircraft,
        ledger: Ledger,
        transport: Transport | None = None,
        network: NetworkProfile | None = None,
    ):
        self.device = device
        self.ledger = ledger
        self.transport = transport if transport is not None else MqttTransport(device)
        self.network = NetworkSimulation(network) if network else None
        self.lock = RLock()
        self.epoch = uuid4()
        self.lease_until: float | None = time.monotonic() + 6
        self.lease_received = False
        self.muted_until = 0.0
        self.tick = 0.0

    def start(self) -> None:
        self.transport.start(
            [(channel(self.device, k), 0) for k in ("request", "lease", "settled")],
            self.message,
            self.connection_changed,
        )

    def connection_changed(self, ready: bool) -> None:
        with self.lock:
            if ready:
                self.epoch = uuid4()
            else:
                self.expire_link()

    def expire_link(self):
        self.epoch = uuid4()
        self.lease_until = None
        self.lease_received = False
        self.ledger.hold(self.device)

    def check_link(self, instant: float):
        if self.lease_until is not None and instant >= self.lease_until:
            self.expire_link()

    def message(self, msg: Frame) -> None:
        if msg.retained or len(msg.payload) > 4096:
            return
        now = datetime.now(UTC)
        with self.lock:
            try:
                if msg.topic == channel(self.device, "settled"):
                    self.ledger.settle(self.device, UUID(msg.payload.decode("ascii")))
                    return
                self.check_link(time.monotonic())
                if time.monotonic() < self.muted_until:
                    return
                if msg.topic == channel(self.device, "lease"):
                    status = Status.model_validate_json(msg.payload)
                    if (
                        status.device_id == self.device
                        and status.epoch == self.epoch
                        and status.fresh(now)
                    ):
                        self.lease_received = True
                        self.lease_until = time.monotonic() + 5
                    return
                if msg.topic != channel(self.device, "request") or msg.qos != 0:
                    return
                command = Command.model_validate_json(msg.payload)
                if command.device_id != self.device or not self.lease_received:
                    return
                receipt = self.ledger.apply(command, self.epoch, now)
                if (
                    command.action == "link_outage"
                    and receipt.outcome == "applied"
                    and receipt.at == now
                ):
                    self.expire_link()
                    self.muted_until = time.monotonic() + 8
                self.transport.publish(
                    channel(self.device, "receipt"), receipt.model_dump_json().encode(), qos=1
                )
            except (ValueError, UnicodeError):
                return

    def step(
        self, sample_at, now: datetime, interval: float = 1, simulation_time: float = 0
    ) -> bool:
        with self.lock:
            instant = time.monotonic()
            self.check_link(instant)
            state = self.ledger.state(self.device)
            if state.phase == "running":
                self.tick += interval if state.mode == "survey" else interval / 2
            if instant < self.muted_until:
                return self.transport.connected
            event: Telemetry = sample_at(self.tick)
            if state.phase != "running":
                event = event.model_copy(update={"speed_mps": 0})
            elif state.mode == "inspection":
                event = event.model_copy(update={"speed_mps": event.speed_mps / 2})
            if state.fault == "missing_position":
                event = event.model_copy(
                    update={
                        "position_valid": False,
                        "position": None,
                        "navigation": ReceiverQuality(
                            fix="none", receiver_health="unknown", sensor_health="normal"
                        ),
                    }
                )
            elif state.fault == "position_jump" and event.position:
                jump = event.position.model_copy(
                    update={"longitude_deg": event.position.longitude_deg + 0.02}
                )
                event = event.model_copy(update={"position_valid": False, "position": jump})
            elif state.fault == "gnss_degraded" and event.position:
                event = event.model_copy(
                    update={
                        "position": event.position.model_copy(update={"accuracy_m": 25}),
                        "navigation": ReceiverQuality(
                            fix="2d", receiver_health="degraded", sensor_health="normal"
                        ),
                    }
                )
            elif state.fault == "sensor_inconsistent":
                event = event.model_copy(
                    update={
                        "navigation": ReceiverQuality(
                            fix="3d", receiver_health="normal", sensor_health="inconsistent"
                        )
                    }
                )
            elif state.fault == "time_discontinuity":
                event = event.model_copy(
                    update={"clock_quality": "unknown", "captured_at": now - timedelta(seconds=90)}
                )
            status = Status(**state.model_dump(), device_id=self.device, epoch=self.epoch, at=now)
            if self.transport.connected:
                self.transport.publish(
                    channel(self.device, "status"), status.model_dump_json().encode(), qos=0
                )
                for notice in self.ledger.pending_notices(self.device):
                    self.transport.publish(channel(self.device, "notice"), notice.encode(), qos=1)
                for result in self.ledger.pending(self.device):
                    self.transport.publish(channel(self.device, "receipt"), result.encode(), qos=1)
            event = event.model_copy(
                update={"sent_at": datetime.now(UTC), "simulation_time_s": simulation_time}
            )
            payload = event.model_dump_json().encode()
            if self.network:
                self.network.submit(payload, simulation_time, self.publish_telemetry)
                return self.transport.connected
            return self.publish_telemetry(payload)

    def publish_telemetry(self, payload: bytes) -> bool:
        return self.transport.publish(topic(self.device), payload)

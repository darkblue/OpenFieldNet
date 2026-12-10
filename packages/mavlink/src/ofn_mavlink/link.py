"""Two independent ends of the simulation-only link. UDP stays on loopback."""

import argparse
import json
import logging
import os
import signal
import socket
import threading
import time
from collections import Counter, OrderedDict
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from ofn_transport import Frame, Transport
from ofn_transport.mqtt import MqttTransport

from .backends import ARDU, LOOPBACK, PX4, SOURCES, SimulationProcess, SITLSource
from .evidence import TelemetryEvent
from .frames import decode_datagram, decode_frame

LOG = logging.getLogger(__name__)
GCS_PORT = PX4.gcs_port
CAPABILITIES = PX4.capabilities
MAX_DATAGRAM = 4096


def broker_status(
    transport: Transport,
    session: str,
    state: str,
    counts: Counter[str],
    source: SITLSource,
) -> bool:
    status = {
        "session_id": session,
        "state": state,
        "firmware_version": source.version,
        "px4_version": source.version if source == PX4 else None,
        "capabilities": source.capabilities,
        "counts": dict(counts),
    }
    return transport.publish(source.status_topic, json.dumps(status).encode(), qos=0)


def run_ingress(
    transport: Transport, installation: Path, stop: threading.Event, source: SITLSource = PX4
) -> None:
    identifier = uuid4()
    session = str(identifier)
    observed: OrderedDict[bytes, tuple[float, TelemetryEvent]] = OrderedDict()
    ordinal = 0
    counts: Counter[str] = Counter()
    last_status = last_heartbeat = float("-inf")
    announced = False
    ready = threading.Event()
    health = Path(value) if (value := os.getenv("OFN_SITL_READY_FILE")) else None
    if health:
        health.unlink(missing_ok=True)

    def connected(active: bool) -> None:
        if active:
            ready.set()
        else:
            ready.clear()

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
        receiver.bind((LOOPBACK, source.udp_port))
        receiver.settimeout(0.2)
        transport.start([], lambda _: None, connected)
        try:
            LOG.info("Opening simulation ingress source=%s session=%s", source.identity, session)
            with SimulationProcess(source, installation) as backend:
                start = time.monotonic()
                while not stop.is_set():
                    now = time.monotonic()
                    if backend.process is None or backend.process.poll() is not None:
                        broker_status(transport, session, "FAILED", counts, source)
                        raise RuntimeError(f"{source.firmware} process exited")
                    if now - start > 25 and last_heartbeat == float("-inf"):
                        broker_status(transport, session, "FAILED", counts, source)
                        raise TimeoutError(
                            f"{source.firmware} supplied no heartbeat during startup"
                        )
                    state = (
                        "RUNNING"
                        if now - last_heartbeat <= 5
                        else ("STARTING" if last_heartbeat == float("-inf") else "STALE")
                    )
                    if not ready.is_set():
                        announced = False
                    if ready.is_set() and (not announced or now - last_status >= 1):
                        announced = broker_status(transport, session, state, counts, source)
                        last_status = now
                        if health and announced and state == "RUNNING":
                            health.touch()
                    try:
                        data, peer = receiver.recvfrom(MAX_DATAGRAM + 1)
                    except TimeoutError:
                        continue
                    if peer[0] != LOOPBACK or len(data) > MAX_DATAGRAM:
                        counts["rejected_datagrams"] += 1
                        continue
                    frames, errors = decode_datagram(data)
                    counts["parse_errors"] += errors
                    for frame in frames:
                        if not frame.allowed:
                            counts["filtered"] += 1
                            continue
                        if frame.name == "HEARTBEAT":
                            last_heartbeat = time.monotonic()
                        if announced and transport.publish(source.raw_topic, frame.raw):
                            counts["published"] += 1
                            if source == ARDU:
                                previous = observed.get(frame.raw)
                                if previous and now - previous[0] <= 0.5:
                                    event = previous[1]
                                else:
                                    event = TelemetryEvent.create(
                                        identifier, ordinal, frame, datetime.now(UTC)
                                    )
                                    ordinal += 1
                                    observed[frame.raw] = (now, event)
                                    observed.move_to_end(frame.raw)
                                    if len(observed) > 1024:
                                        observed.popitem(last=False)
                                if not transport.publish(
                                    source.evidence_topic, event.model_dump_json().encode()
                                ):
                                    counts["evidence_unavailable"] += 1
                        else:
                            counts["mqtt_unavailable"] += 1
                broker_status(transport, session, "STOPPING", counts, source)
            broker_status(transport, session, "STOPPED", counts, source)
        finally:
            if health:
                health.unlink(missing_ok=True)
            transport.stop()
            LOG.info("Closed simulation ingress session=%s outcomes=%s", session, dict(counts))


def outbound(frame: Frame, send: socket.socket, source: SITLSource = PX4) -> bool:
    if frame.topic != source.raw_topic or frame.retained or frame.replayed:
        return False
    try:
        decoded = decode_frame(frame.payload)
    except ValueError:
        return False
    if not decoded.allowed:
        return False
    send.sendto(frame.payload, (LOOPBACK, source.gcs_port))
    return True


def run_gateway(transport: Transport, stop: threading.Event, source: SITLSource = PX4) -> None:
    counts: Counter[str] = Counter()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        sender.setblocking(False)

        def receive(frame: Frame) -> None:
            try:
                counts["forwarded" if outbound(frame, sender, source) else "rejected"] += 1
            except OSError:
                counts["output_unavailable"] += 1

        transport.start(
            [(source.raw_topic, 0)], receive, lambda ready: LOG.info("GCS MQTT ready=%s", ready)
        )
        try:
            stop.wait()
        finally:
            transport.stop()
            LOG.info("GCS gateway stopped outcomes=%s", dict(counts))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=("ingress", "gateway"))
    parser.add_argument("--px4-build", type=Path)
    parser.add_argument("--source", choices=tuple(SOURCES), default=PX4.identity)
    parser.add_argument("--ardu-build", type=Path)
    args = parser.parse_args()
    source = SOURCES[args.source]
    installation = args.ardu_build if source == ARDU else args.px4_build
    if args.role == "ingress" and not installation:
        parser.error("ingress requires --px4-build or --ardu-build for the selected source")
    logging.basicConfig(level=logging.INFO)
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    if args.role == "ingress":
        run_ingress(MqttTransport(source.identity), installation, stop, source)
    else:
        run_gateway(MqttTransport("gcs-gateway"), stop, source)


if __name__ == "__main__":
    main()

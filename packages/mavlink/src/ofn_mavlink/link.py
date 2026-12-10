"""Two independent ends of the simulation-only link. UDP stays on loopback."""

import argparse
import json
import logging
import os
import signal
import socket
import subprocess
import threading
import time
from collections import Counter
from pathlib import Path
from uuid import uuid4

from ofn_transport import Frame, Transport
from ofn_transport.mqtt import MqttTransport

from .frames import RAW_TOPIC, SOURCE, STATUS_TOPIC, decode_datagram, decode_frame

LOG = logging.getLogger(__name__)
LOOPBACK = "127.0.0.1"
PX4_PORT = 14550
GCS_PORT = 14651
MAX_DATAGRAM = 4096
PX4_VERSION = "1.16.0"
CAPABILITIES = {
    "backend": "SITL",
    "vehicle_type": "multirotor",
    "telemetry": True,
    "ground_truth": False,
    "start_stop": True,
    "pause_resume": False,
    "simulation_clock": False,
    "flight_log_export": True,
}


class Px4Process:
    """Own a pinned external build and reap it on graceful shutdown."""

    def __init__(self, build_dir: Path):
        build_dir = build_dir.resolve()
        self.rootfs = build_dir / "rootfs"
        self.airframes = build_dir / "etc"
        self.binary = build_dir / "bin" / "px4"
        self.process: subprocess.Popen | None = None
        if not os.access(self.binary, os.X_OK) or not (
            self.rootfs.is_dir() and self.airframes.is_dir()
        ):
            raise FileNotFoundError("Expected a built px4_sitl_default bin/px4, etc and rootfs")

    def __enter__(self):
        self.process = subprocess.Popen(
            [str(self.binary), "-d", "-w", str(self.rootfs), str(self.airframes)],
            cwd=self.rootfs,
            env=os.environ | {"PX4_SIM_MODEL": "sihsim_quadx", "PX4_SIMULATOR": "sihsim"},
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        return self

    def __exit__(self, *_):
        process = self.process
        if process is None:
            return
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()


def broker_status(transport: Transport, session: str, state: str, counts: Counter[str]) -> bool:
    status = {
        "session_id": session,
        "state": state,
        "px4_version": PX4_VERSION,
        "capabilities": CAPABILITIES,
        "counts": dict(counts),
    }
    return transport.publish(STATUS_TOPIC, json.dumps(status).encode(), qos=0)


def run_ingress(transport: Transport, px4_root: Path, stop: threading.Event) -> None:
    session = str(uuid4())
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
        receiver.bind((LOOPBACK, PX4_PORT))
        receiver.settimeout(0.2)
        transport.start([], lambda _: None, connected)
        try:
            LOG.info("Opening simulation ingress source=%s session=%s", SOURCE, session)
            with Px4Process(px4_root) as backend:
                start = time.monotonic()
                while not stop.is_set():
                    now = time.monotonic()
                    if backend.process is None or backend.process.poll() is not None:
                        broker_status(transport, session, "FAILED", counts)
                        raise RuntimeError("PX4 process exited")
                    if now - start > 25 and last_heartbeat == float("-inf"):
                        broker_status(transport, session, "FAILED", counts)
                        raise TimeoutError("PX4 supplied no telemetry heartbeat during startup")
                    state = (
                        "RUNNING"
                        if now - last_heartbeat <= 5
                        else ("STARTING" if last_heartbeat == float("-inf") else "STALE")
                    )
                    if not ready.is_set():
                        announced = False
                    if ready.is_set() and (not announced or now - last_status >= 1):
                        announced = broker_status(transport, session, state, counts)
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
                        if announced and transport.publish(RAW_TOPIC, frame.raw):
                            counts["published"] += 1
                        else:
                            counts["mqtt_unavailable"] += 1
                broker_status(transport, session, "STOPPING", counts)
            broker_status(transport, session, "STOPPED", counts)
        finally:
            if health:
                health.unlink(missing_ok=True)
            transport.stop()
            LOG.info("Closed simulation ingress session=%s outcomes=%s", session, dict(counts))


def outbound(frame: Frame, send: socket.socket) -> bool:
    if frame.topic != RAW_TOPIC or frame.retained or frame.replayed:
        return False
    try:
        decoded = decode_frame(frame.payload)
    except ValueError:
        return False
    if not decoded.allowed:
        return False
    send.sendto(frame.payload, (LOOPBACK, GCS_PORT))
    return True


def run_gateway(transport: Transport, stop: threading.Event) -> None:
    counts: Counter[str] = Counter()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        sender.setblocking(False)

        def receive(frame: Frame) -> None:
            try:
                counts["forwarded" if outbound(frame, sender) else "rejected"] += 1
            except OSError:
                counts["output_unavailable"] += 1

        transport.start(
            [(RAW_TOPIC, 0)], receive, lambda ready: LOG.info("GCS MQTT ready=%s", ready)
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
    args = parser.parse_args()
    if args.role == "ingress" and not args.px4_build:
        parser.error("ingress requires --px4-build")
    logging.basicConfig(level=logging.INFO)
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    if args.role == "ingress":
        run_ingress(MqttTransport(SOURCE), args.px4_build, stop)
    else:
        run_gateway(MqttTransport("gcs-gateway"), stop)


if __name__ == "__main__":
    main()

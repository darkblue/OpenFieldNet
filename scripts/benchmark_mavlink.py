"""Compare identical synthetic telemetry over real loopback software transports."""

import argparse
import json
import os
import platform
import resource
import socket
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from importlib.metadata import version
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event, Thread
from typing import Literal

from ofn_mavlink.frames import decode_frame, normalize
from ofn_simulator.network import NetworkProfile, NetworkSimulation, Outage
from ofn_simulator.quality import CommunicationQuality, Delivery, percentiles
from ofn_transport.mqtt import MqttTransport
from pymavlink.dialects.v20 import common
from sitl_support import loopback_broker

Mode = Literal["udp", "tcp", "mqtt-binary", "mqtt-structured"]
TOPIC = "ofn/lab/mavlink"
Receive = Callable[[bytes], None]
Publish = Callable[[bytes], bool]


@contextmanager
def native(mode: Mode, receive: Receive) -> Iterator[Publish]:
    stream = mode == "tcp"
    kind = socket.SOCK_STREAM if stream else socket.SOCK_DGRAM
    with (
        socket.socket(socket.AF_INET, kind) as listener,
        socket.socket(socket.AF_INET, kind) as sender,
    ):
        listener.bind(("127.0.0.1", 0))
        if stream:
            listener.listen(1)
            sender.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sender.connect(listener.getsockname())
        receiver = listener.accept()[0] if stream else listener
        receiver.settimeout(0.1)
        parser = common.MAVLink(None)
        stop = Event()

        def read():
            while not stop.is_set():
                try:
                    data = receiver.recv(65536)
                except TimeoutError:
                    continue
                if not data:
                    break
                if stream:
                    for frame in parser.parse_buffer(data) or []:
                        receive(bytes(frame.get_msgbuf()))
                else:
                    receive(data)

        task = Thread(target=read, daemon=True)
        task.start()

        def publish(payload: bytes) -> bool:
            sender.sendall(payload)
            return True

        try:
            yield publish
        finally:
            stop.set()
            task.join()
            receiver.close()


@contextmanager
def mqtt(certs: str, port: int, receive: Receive) -> Iterator[Publish]:
    pub = MqttTransport("bench-pub", host="localhost", port=port, certs=certs)
    sub = MqttTransport("bench-sub", host="localhost", port=port, certs=certs)
    pub_ready, sub_ready = Event(), Event()

    def set_ready(event: Event, state: bool):
        event.set() if state else event.clear()

    sub.start(
        [(TOPIC, 0)],
        lambda frame: receive(frame.payload),
        lambda state: set_ready(sub_ready, state),
    )
    pub.start([], lambda _: None, lambda state: set_ready(pub_ready, state))
    try:
        if not (sub_ready.wait(5) and pub_ready.wait(5)):
            raise TimeoutError("benchmark MQTT subscriptions unavailable")
        yield lambda payload: pub.publish(TOPIC, payload)
    finally:
        pub.stop()
        sub.stop()


def declared_overhead(mode: Mode, size: int) -> int:
    if mode in ("udp", "tcp"):
        # MAVLink is self-delimiting in the TCP stream. UDP has an 8-byte header.
        return 8 if mode == "udp" else 0
    # Fixed header, variable-length remaining length, 2-byte topic length,
    # topic bytes, and one MQTT v5 property-length byte. QoS 0, no properties.
    remaining = 2 + len(TOPIC.encode()) + 1 + size
    return 1 + (remaining.bit_length() + 6) // 7 + remaining - size


def capture(mode: Mode, profile: NetworkProfile, seconds: float, hz: int, certs: str, port: int):
    frames = {}
    queue: SimpleQueue[tuple[bytes, float]] = SimpleQueue()
    quality = CommunicationQuality()
    simulation = NetworkSimulation(profile)
    sender = common.MAVLink(None, srcSystem=1, srcComponent=1)
    source_sizes = {}
    for sequence in range(int(seconds * hz)):
        sender.seq = sequence % 256
        packet = sender.attitude_encode(sequence, 0.12, 0.34, 0.56, 0.0, 0.0, 0.0).pack(sender)
        payload = (
            json.dumps(normalize(decode_frame(packet)), separators=(",", ":")).encode()
            if mode == "mqtt-structured"
            else packet
        )
        frames[payload] = (sequence, len(packet))
        source_sizes[sequence] = payload
    started_at: dict[int, float] = {}
    packet_bytes = overhead_bytes = 0
    aoi, rss = [], []

    def read(payload: bytes) -> None:
        queue.put((payload, time.perf_counter()))

    def collect(at: float, sample: bool):
        while True:
            try:
                payload, received = queue.get_nowait()
            except Empty:
                break
            if payload not in frames:
                raise AssertionError("transport changed the payload")
            sequence, raw_size = frames[payload]
            quality.accept(Delivery(sequence, started_at[sequence], received - t0, raw_size))
        if sample:
            age = quality.age(at)
            if age is not None:
                aoi.append(age * 1000)
            for line in Path("/proc/self/status").read_text().splitlines():
                if line.startswith("VmRSS:"):
                    rss.append(int(line.split()[1]))
                    break

    with native(mode, read) if mode in ("udp", "tcp") else mqtt(certs, port, read) as transmit:
        t0 = time.perf_counter()
        cpu0 = time.process_time()

        def publish(payload: bytes):
            nonlocal packet_bytes, overhead_bytes
            sent = transmit(payload)
            if sent:
                packet_bytes += len(payload)
                overhead_bytes += declared_overhead(mode, len(payload))
            return sent

        for seq, payload in source_sizes.items():
            target = seq / hz
            time.sleep(max(0, t0 + target - time.perf_counter()))
            now = time.perf_counter() - t0
            started_at[seq] = now
            simulation.submit(payload, target, publish)
            collect(time.perf_counter() - t0, seq % max(1, hz // 20) == 0)
        # Advance the same virtual dispatcher to its last due packet or the drain bound.
        while simulation.queue:
            due = simulation.queue[0][0]
            if due > seconds + 0.5:
                break
            time.sleep(max(0, t0 + due - time.perf_counter()))
            simulation.advance(due, publish)
        time.sleep(0.15)
        elapsed = time.perf_counter() - t0
        cpu = time.process_time() - cpu0
        collect(elapsed, False)
    return {
        "mode": mode,
        "parameter_profile": profile.model_dump(mode="json"),
        "elapsed_s": round(elapsed, 4),
        "offered_payload_bytes": sum(map(len, frames)),
        "sent_payload_bytes": packet_bytes,
        "application_framing_or_udp_header_bytes": overhead_bytes,
        "cpu_s_harness": round(cpu, 4),
        "cpu_pct_harness": round(cpu / elapsed * 100, 2),
        "sampled_peak_rss_kib_harness": max(rss, default=None),
        "process_peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "aoi_ms": percentiles(aoi),
        "impairment": dict(simulation.counts),
        "metrics": quality.report(len(frames), elapsed, len(simulation.queue), profile.outages)
        | {
            "one_way_clock": "shared_monotonic_clock",
            "provenance": "measured_on_local_software_transports",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--seconds", type=float, default=3)
    parser.add_argument("--hz", type=int, default=200)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 30 or not 1 <= args.hz <= 500:
        parser.error("seconds must be 1–30 and hz must be 1–500")
    profiles = [
        NetworkProfile(seed=404),
        NetworkProfile(
            seed=404,
            fixed_delay_ms=30,
            jitter_ms=15,
            loss=0.05,
            duplicate=0.03,
            reorder=0.03,
            reorder_hold_ms=45,
            outages=(Outage(start_s=args.seconds / 3, duration_s=0.3),),
        ),
    ]
    modes: tuple[Mode, ...] = ("udp", "tcp", "mqtt-binary", "mqtt-structured")
    acl = f"user bench-pub\ntopic write {TOPIC}\nuser bench-sub\ntopic read {TOPIC}\n"
    with (
        tempfile.TemporaryDirectory(prefix="ofn-protocol-") as work,
        loopback_broker(Path(work), ["bench-pub", "bench-sub"], acl) as (certs, port),
    ):
        results = [
            capture(mode, profile, args.seconds, args.hz, certs, port)
            for profile in profiles
            for mode in modes
        ]
    args.output.write_text(
        json.dumps(
            {
                "python": platform.python_version(),
                "platform": platform.platform(),
                "cpus_visible": len(os.sched_getaffinity(0)),
                "pymavlink": version("pymavlink"),
                "paho_mqtt": version("paho-mqtt"),
                "mosquitto": subprocess.run(
                    ["mosquitto", "-h"], check=False, capture_output=True, text=True
                ).stdout.splitlines()[0],
                "source": "synthetic ATTITUDE, one Linux clock, loopback",
                "offered_seconds": args.seconds,
                "offered_hz": args.hz,
                "overhead_scope": "publish metadata on one MQTT leg or UDP header; excludes TCP/IP, TLS and control/session costs",
                "results": results,
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()

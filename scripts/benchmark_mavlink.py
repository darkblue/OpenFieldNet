"""Compare identical synthetic telemetry over real loopback software transports."""

import argparse
import json
import os
import platform
import resource
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from importlib.metadata import version
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event
from typing import Literal

from ofn_mavlink.frames import decode_datagram, decode_frame, normalize
from ofn_simulator.network import NetworkProfile, NetworkSimulation, Outage
from ofn_simulator.quality import CommunicationQuality, Delivery, percentiles
from ofn_transport import QoS
from ofn_transport.mqtt import MqttTransport
from ofn_transport.native import LoopbackReference
from pymavlink.dialects.v20 import common
from sitl_support import loopback_broker

Mode = Literal["udp", "tcp", "mqtt-binary", "mqtt-structured", "zenoh-binary", "zenoh-structured"]
TOPIC = "ofn/lab/mavlink"
Receive = Callable[[bytes], None]
Publish = Callable[[bytes], bool]


@contextmanager
def native(mode: Literal["udp", "tcp"], receive: Receive) -> Iterator[Publish]:
    parser = common.MAVLink(None)

    def deframe(chunk: bytes):
        for frame in parser.parse_buffer(chunk) or []:
            if frame.get_type() != "BAD_DATA":
                yield bytes(frame.get_msgbuf())

    ref = LoopbackReference(mode, TOPIC, deframe if mode == "tcp" else None)
    ref.start([(TOPIC, 0)], lambda frame: receive(frame.payload), lambda _: None)
    try:
        yield lambda payload: ref.publish(TOPIC, payload)
    finally:
        ref.stop()


@contextmanager
def zenoh_link(address: tuple[str, Path], receive: Receive) -> Iterator[Publish]:
    from ofn_transport.zenoh import PREFIX, ZenohTransport

    endpoint, certs = address
    pub = ZenohTransport("bench-pub", endpoint, certs)
    sub = ZenohTransport("bench-sub", endpoint, certs)
    topic = PREFIX + "benchmark"
    received_probe = Event()
    ready = Event()

    def frame(message):
        if message.payload == b"ofn-probe":
            received_probe.set()
        else:
            receive(message.payload)

    sub.start([(topic, 0)], frame, lambda live: ready.set() if live else ready.clear())
    try:
        pub.start([], lambda _: None, lambda _: None)
        if not ready.wait(3) or not pub.connected:
            raise TimeoutError("Zenoh was unavailable")
        for _ in range(6):
            pub.publish(topic, b"ofn-probe")
            if received_probe.wait(0.1):
                break
        else:
            raise TimeoutError("Zenoh subscriber did not receive the startup probe")
        yield lambda payload: pub.publish(topic, payload)
    finally:
        pub.stop()
        sub.stop()


@contextmanager
def mqtt(certs: str, port: int, receive: Receive, qos: QoS) -> Iterator[Publish]:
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
        yield lambda payload: pub.publish(TOPIC, payload, qos=qos)
    finally:
        pub.stop()
        sub.stop()


def declared_overhead(mode: Mode, size: int, qos: QoS) -> int | None:
    if mode in ("udp", "tcp"):
        # MAVLink is self-delimiting in the TCP stream. UDP has an 8-byte header.
        return 8 if mode == "udp" else 0
    # Fixed header, variable-length remaining length, 2-byte topic length,
    # topic bytes, and one byte for the MQTT v5 property length. QoS 1/2 add a packet ID.
    if mode.startswith("zenoh"):
        return None
    packet_id = 2 if qos else 0
    remaining = 2 + len(TOPIC.encode()) + 1 + size + packet_id
    return 1 + (remaining.bit_length() + 6) // 7 + remaining - size


def capture(
    mode: Mode,
    profile: NetworkProfile,
    seconds: float,
    hz: int,
    certs: str,
    port: int,
    qos: QoS,
    zenoh_address: tuple[str, Path] | None,
    recording: list[bytes] | None,
):
    frames = {}
    queue: SimpleQueue[tuple[bytes, float]] = SimpleQueue()
    quality = CommunicationQuality()
    simulation = NetworkSimulation(profile)
    sender = common.MAVLink(None, srcSystem=1, srcComponent=1)
    source_sizes = {}
    for sequence in range(int(seconds * hz)):
        if recording is None:
            sender.seq = sequence % 256
            packet = sender.attitude_encode(sequence, 0.12, 0.34, 0.56, 0.0, 0.0, 0.0).pack(sender)
        else:
            packet = recording[sequence]
        payload = packet
        if mode.endswith("structured"):
            envelope = normalize(decode_frame(packet))
            if recording is not None:
                envelope["trace_index"] = sequence
            payload = json.dumps(envelope, separators=(",", ":")).encode()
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

    if mode in ("udp", "tcp"):
        connection = native(mode, read)
    elif mode.startswith("zenoh") and zenoh_address is not None:
        connection = zenoh_link(zenoh_address, read)
    else:
        connection = mqtt(certs, port, read, qos)
    with connection as transmit:
        t0 = time.perf_counter()
        cpu0 = time.process_time()

        def publish(payload: bytes):
            nonlocal packet_bytes, overhead_bytes
            sent = transmit(payload)
            if sent:
                packet_bytes += len(payload)
                overhead_bytes += declared_overhead(mode, len(payload), qos) or 0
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
        "application_framing_or_udp_header_bytes": None
        if mode.startswith("zenoh")
        else overhead_bytes,
        "mqtt_qos": qos if mode.startswith("mqtt") else None,
        "sample_count": len(quality.deliveries),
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
    parser.add_argument("--zenoh", action="store_true")
    parser.add_argument(
        "--profiles", type=Path, help="JSON list of NetworkProfile experiment inputs"
    )
    parser.add_argument("--mqtt-qos", type=int, default=0, choices=(0, 1, 2))
    parser.add_argument(
        "--capture", type=Path, help="Historical MAVLink wire capture, e.g. MAVProxy .tlog.raw"
    )
    args = parser.parse_args()
    if not 1 <= args.seconds <= 30 or not 1 <= args.hz <= 500:
        parser.error("seconds must be 1–30 and hz must be 1–500")
    recording = None
    if args.capture:
        captured, _ = decode_datagram(args.capture.read_bytes())
        recording = list(dict.fromkeys(frame.raw for frame in captured if frame.allowed))
        if len(recording) < int(args.seconds * args.hz):
            parser.error(
                f"capture has only {len(recording)} unique, allowlisted frames at the requested rate"
            )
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
    if args.profiles:
        profiles = [
            NetworkProfile.model_validate(row) for row in json.loads(args.profiles.read_text())
        ]
        if not 1 <= len(profiles) <= 16:
            parser.error("one to sixteen network profiles are required")
    modes: tuple[Mode, ...] = ("udp", "tcp", "mqtt-binary", "mqtt-structured")
    acl = f"user bench-pub\ntopic write {TOPIC}\nuser bench-sub\ntopic read {TOPIC}\n"
    with ExitStack() as stack:
        work = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="ofn-protocol-")))
        certs, port = stack.enter_context(loopback_broker(work, ["bench-pub", "bench-sub"], acl))
        zenoh_address = None
        if args.zenoh:
            from zenoh_lab import loopback_zenoh

            zenoh_address = stack.enter_context(loopback_zenoh(work))
            modes += ("zenoh-binary", "zenoh-structured")
        results = [
            capture(
                mode,
                profile,
                args.seconds,
                args.hz,
                certs,
                port,
                args.mqtt_qos,
                zenoh_address,
                recording,
            )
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
                "source": "historical MAVLink wire recording, replayed on a loopback clock"
                if recording is not None
                else "synthetic ATTITUDE, one Linux clock, loopback",
                "eclipse_zenoh": version("eclipse-zenoh") if args.zenoh else None,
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

"""Actual mTLS Zenoh pub/sub, read-only principals and snapshot query."""

import argparse
import json
import tempfile
from contextlib import ExitStack
from pathlib import Path
from queue import Empty, Queue
from threading import Event

from ofn_mavlink.frames import decode_frame, normalize
from ofn_transport import Frame
from ofn_transport.zenoh import PREFIX, ZenohTransport
from pymavlink.dialects.v20 import common
from zenoh_lab import loopback_zenoh

RAW = PREFIX + "telemetry/raw"
STRUCTURED = PREFIX + "telemetry/json"
SNAPSHOT = PREFIX + "snapshot"
STATIONS = ["station-fixed-01", "station-fixed-02", "station-mobile-01"]


def verify(endpoint: str, certs: Path) -> dict:
    observers = {name: Queue[Frame](maxsize=32) for name in STATIONS}
    wire = common.MAVLink(None, srcSystem=1, srcComponent=1)
    wire.signing.secret_key = b"s" * 32
    wire.signing.sign_outgoing = True
    raw = wire.heartbeat_encode(2, 12, 0, 0, 3).pack(wire)
    structured = json.dumps(normalize(decode_frame(raw)), separators=(",", ":")).encode()

    with ExitStack() as stack:

        def client(identity, keys, receive):
            transport = ZenohTransport(identity, endpoint, certs)
            ready = Event()
            transport.start(keys, receive, lambda value: ready.set() if value else ready.clear())
            stack.callback(transport.stop)
            assert ready.wait(4), f"{identity} failed to authenticate"
            return transport

        clients = {
            name: client(name, [(RAW, 0), (STRUCTURED, 0)], observers[name].put_nowait)
            for name in STATIONS
        }
        publisher = client("bench-pub", [], lambda _: None)
        queryable = publisher.serve_snapshot(SNAPSHOT, lambda: structured)
        stack.callback(queryable.undeclare)
        for _ in range(3):
            assert publisher.publish(RAW, raw)
            assert publisher.publish(STRUCTURED, structured)
        observations = {}
        for station, queue in observers.items():
            verified = {}
            for _ in range(6):
                frame = queue.get(timeout=2)
                verified[frame.topic] = frame
                if len(verified) == 2:
                    break
            assert verified[RAW].payload == raw and verified[STRUCTURED].payload == structured
            assert verified[RAW].qos is None
            observations[station] = verified[RAW].received_at.isoformat()
        reader = clients[STATIONS[0]]
        for _ in range(3):
            if reader.query(SNAPSHOT) == [structured]:
                break
        else:
            raise AssertionError("Authenticated Zenoh snapshot query failed")

        def inspect_denials(frame):
            if frame.payload == b"denied":
                denied_delivery.set()

        denied_delivery = Event()
        client("bench-sub", [(RAW, 0)], inspect_denials)
        assert reader.publish(RAW, b"denied")
        assert not denied_delivery.wait(0.5), "Reader bypassed router ACL"
        assert not reader.publish(RAW, b"unsupported qos", qos=2)
        assert reader.capabilities.query and publisher.capabilities.mqtt_qos == ()
        for queue in observers.values():
            try:
                while True:
                    assert queue.get_nowait().payload != b"denied"
            except Empty:
                pass

    return {
        "eclipse_zenoh": "1.10.2",
        "transport": "TLS",
        "identities": observations,
        "signed_raw_bytes": len(raw),
        "structured_bytes": len(structured),
        "query": "snapshot",
        "read_only_publish_blocked": True,
        "raw_byte_integrity": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--endpoint")
    parser.add_argument("--certs", type=Path)
    args = parser.parse_args()
    with ExitStack() as stack:
        if args.endpoint:
            if not args.certs:
                parser.error("--endpoint requires --certs")
            endpoint, certs = args.endpoint, args.certs
        else:
            work = stack.enter_context(tempfile.TemporaryDirectory(prefix="ofn-zenoh-proof-"))
            endpoint, certs = stack.enter_context(loopback_zenoh(Path(work)))
        print(json.dumps(verify(endpoint, certs), indent=2))


if __name__ == "__main__":
    main()

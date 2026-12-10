"""Verify Zenoh disconnect, rejected outage publication and recovery on the same router address."""

import json
import sys
import time
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory

from ofn_transport import Frame
from ofn_transport.zenoh import PREFIX, ZenohTransport
from sitl_support import running
from zenoh_lab import loopback_zenoh

TOPIC = PREFIX + "restart"


def wait_for(check: Callable[[], bool], description: str) -> None:
    deadline = time.monotonic() + 8
    while not check():
        if time.monotonic() >= deadline:
            raise TimeoutError(description)
        time.sleep(0.05)


def main() -> None:
    inbox: Queue[Frame] = Queue(maxsize=8)
    with TemporaryDirectory(prefix="ofn-zenoh-restart-") as temporary, ExitStack() as cleanup:
        work = Path(temporary)
        with loopback_zenoh(work) as (endpoint, certs):
            publisher = ZenohTransport("bench-pub", endpoint, certs)
            subscriber = ZenohTransport("bench-sub", endpoint, certs)
            cleanup.callback(publisher.stop)
            cleanup.callback(subscriber.stop)
            publisher.start([], lambda _: None, lambda _: None)
            subscriber.start([(TOPIC, 0)], inbox.put_nowait, lambda _: None)
            wait_for(lambda: publisher.connected and subscriber.connected, "initial router link")
            time.sleep(0.2)
            assert publisher.publish(TOPIC, b"before")
            assert inbox.get(timeout=3).payload == b"before"
        wait_for(lambda: not publisher.connected and not subscriber.connected, "router disconnect")
        assert not publisher.publish(TOPIC, b"discarded-during-outage")
        command = [
            sys.executable,
            str(Path(__file__).with_name("zenoh_lab.py")),
            str(work / "loopback-zenoh.json"),
        ]
        started = time.monotonic()
        with running(command, work / "restart.log"):
            wait_for(lambda: publisher.connected and subscriber.connected, "router reconnect")
            time.sleep(0.3)
            assert publisher.publish(TOPIC, b"after")
            assert inbox.get(timeout=3).payload == b"after"
            print(
                json.dumps(
                    {
                        "transport": "Zenoh 1.10.2 / local mTLS",
                        "received_after_router_restart_s": round(time.monotonic() - started, 4),
                        "outage_publish_rejected": True,
                        "only_fresh_sample_received": True,
                    }
                )
            )


if __name__ == "__main__":
    main()

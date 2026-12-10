"""Private, independently scheduled loopback router for protocol experiments."""

import argparse
import json
import socket
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Event

import zenoh
from bootstrap import provision
from sitl_support import ROOT, running

CLIENTS = ["bench-pub", "bench-sub", "station-fixed-01", "station-fixed-02", "station-mobile-01"]


@contextmanager
def loopback_zenoh(work: Path) -> Iterator[tuple[str, Path]]:
    certs = work / "zenoh-certs"
    provision(certs, "zenoh-router", CLIENTS)
    with socket.socket() as slot:
        slot.bind(("127.0.0.1", 0))
        port = slot.getsockname()[1]
    config = (ROOT / "configs/zenoh-router.json").read_text().replace("/certs/", f"{certs}/")
    local = json.loads(config)
    local["listen"]["endpoints"] = [f"tls/127.0.0.1:{port}"]
    config_path = work / "loopback-zenoh.json"
    config_path.write_text(json.dumps(local))
    log = work / "zenoh-router.log"
    with running([sys.executable, __file__, str(config_path)], log) as router:
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and router.poll() is None:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError(log.read_text(errors="replace"))
        yield f"tls/localhost:{port}", certs


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("config", type=Path)
    arguments = parser.parse_args()
    with zenoh.open(zenoh.Config.from_file(str(arguments.config))):
        Event().wait()

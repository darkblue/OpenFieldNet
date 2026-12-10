"""Exercise native Liveliness over the laboratory's mTLS router."""

import json
import sys
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryDirectory
from threading import Event

import zenoh
from ofn_transport.presence import PresenceEvent, PresenceProvider
from ofn_transport.zenoh import ZenohPresenceProvider, client_config
from sitl_support import running
from zenoh_lab import loopback_zenoh

PREFIX = ZenohPresenceProvider.prefix
FIXED = "station-fixed-01"
MOBILE = "station-mobile-01"


def verify(work):
    with loopback_zenoh(work) as (endpoint, certs):
        inbox: Queue[PresenceEvent] = Queue(maxsize=16)
        station = [sys.executable, __file__, endpoint, str(certs), FIXED]
        with (
            running(station, work / "fixed.log") as fixed,
            zenoh.open(client_config(endpoint, certs, "bench-sub")) as view,
            zenoh.open(client_config(endpoint, certs, MOBILE)) as mobile,
            zenoh.open(client_config(endpoint, certs, "bench-pub")) as restricted,
        ):
            watcher: PresenceProvider = ZenohPresenceProvider(view)
            watch = watcher.watch(PREFIX + "**", inbox.put_nowait)
            first = inbox.get(timeout=8)
            assert first.key == PREFIX + FIXED and first.present
            fixed.kill()
            fixed.wait(timeout=5)
            lost = inbox.get(timeout=8)
            assert lost.key == first.key and not lost.present
            token = ZenohPresenceProvider(mobile).declare(PREFIX + MOBILE)
            arrived = inbox.get(timeout=8)
            assert arrived.key == PREFIX + MOBILE and arrived.present
            token.undeclare()
            left = inbox.get(timeout=8)
            assert left.key == arrived.key and not left.present

            denied = ZenohPresenceProvider(restricted).declare(PREFIX + FIXED)
            try:
                seen = inbox.get(timeout=1)
                raise AssertionError(f"Out-of-scope presence escaped ACL: {seen.key}")
            except Empty:
                pass
            finally:
                denied.undeclare()
                watch.undeclare()
        return {
            "protocol": "Zenoh 1.10.2",
            "transport": "loopback mTLS",
            "observed": [
                "fixed_join",
                "fixed_process_killed",
                "mobile_join",
                "mobile_token_removed",
            ],
            "failed_identity_broadcasts": 0,
        }


if __name__ == "__main__":
    if len(sys.argv) > 1:
        url, cert_path, identity = sys.argv[1:]
        with zenoh.open(client_config(url, Path(cert_path), identity)) as station:
            token = ZenohPresenceProvider(station).declare(PREFIX + identity)
            Event().wait()
    else:
        with TemporaryDirectory(prefix="ofn-zenoh-presence-") as temporary:
            print(json.dumps(verify(Path(temporary)), indent=2))

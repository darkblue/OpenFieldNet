"""Exercise real loopback MQTT, a stopped broker and application-confirmed recovery."""

import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from ofn_center.api import create_app
from ofn_center.store import Store, metadata
from ofn_transport.mqtt import MqttTransport
from sitl_support import ROOT, loopback_broker, running

NODE = "edge-robot-lab"
TOKEN = "loopback-edge-archive-test"


def wait(predicate, reason: str, seconds=15):
    began = time.monotonic()
    while time.monotonic() - began < seconds:
        value = predicate()
        if value:
            return value
        time.sleep(0.15)
    raise TimeoutError(reason)


def main() -> None:
    with TemporaryDirectory(prefix="ofn-edge-archive-") as test_space:
        work = Path(test_space)
        acl = (ROOT / "configs/mosquitto.acl").read_text()
        with loopback_broker(work, ["center", NODE], acl) as (certs, port):
            pass
        config = work / "edge.toml"
        config.write_text(
            'version=1\n[node]\nid="edge-robot-lab"\nprofile="robot-edge"\n'
            '[storage]\ndirectory="state"\n[runtime]\nsample_interval=0.1\n'
            f'[communication]\nmqtt_host="localhost"\nmqtt_port={port}\nmqtt_certs="{certs}"\n'
        )
        run_at = [sys.executable, "-m", "ofn_edge.cli", "--config", str(config), "run"]
        offline = subprocess.run(
            [*run_at, "--samples", "4"], capture_output=True, text=True, check=True, timeout=9
        )
        initial = json.loads(offline.stdout)
        assert initial["connectivity"]["mqtt"] == "DISCONNECTED"
        assert initial["historical"]["remote_pending"] >= 4

        db_path = work / "state/edge.db"
        with closing(sqlite3.connect(db_path)) as db:
            offline_rows = dict(db.execute("SELECT id,payload FROM events WHERE confirmed=0"))
        assert len(offline_rows) >= 4
        center_db = "sqlite:///" + str(work / "archive.db")
        os.environ.update(
            {
                "DATABASE_URL": center_db,
                "OFN_VIEWER_TOKEN": TOKEN,
                "OFN_EDGE_HISTORY": "1",
                "MQTT_HOST": "localhost",
                "MQTT_PORT": str(port),
                "OFN_CERTS": str(certs),
            }
        )
        metadata.create_all(Store(center_db).engine)
        binary = shutil.which("mosquitto")
        assert binary
        with running([binary, "-c", str(work / "mosquitto.conf")], work / "restored-broker.log"):
            with TestClient(create_app()) as http, running(run_at, work / "edge.log") as edge:
                assert http.get("/api/v1/edge-history", params={"node_id": NODE}).status_code == 401
                assert http.post("/api/v1/session", json={"token": TOKEN}).is_success

                def recovered():
                    response = http.get(
                        "/api/v1/edge-history", params={"node_id": NODE, "limit": 100}
                    )
                    response.raise_for_status()
                    rows = response.json()["records"]
                    return rows if offline_rows.keys() <= {item["id"] for item in rows} else None

                rows = wait(recovered, "MQTT archive failed to recover")
                assert edge.poll() is None
                matched = {row["id"]: row for row in rows if row["id"] in offline_rows}
                assert matched == {key: json.loads(value) for key, value in offline_rows.items()}
                assert not any(
                    row["device_id"] == NODE for row in http.get("/api/v1/state").json()["devices"]
                )

                def confirmed():
                    with closing(sqlite3.connect(db_path)) as db:
                        return offline_rows.keys() <= {
                            key for (key,) in db.execute("SELECT id FROM events WHERE confirmed=1")
                        }

                wait(confirmed, "edge did not receive the database confirmation")
                output = {
                    "architecture": platform.machine(),
                    "broker": "loopback MQTT 5 mTLS",
                    "offline_pending": len(offline_rows),
                    "committed_and_confirmed": len(matched),
                    "raw_timestamps_preserved": True,
                    "realtime_projection_isolated": True,
                }
            # Start after the original edge identity disconnects.
            reject = MqttTransport(NODE).probe_denial(
                ["ofn/v1/simulation/sim-01/request", "ofn/v1/edge-history/another/record"]
            )
            assert reject == [135, 135]
            print(json.dumps(output | {"scoped_acl_puback": reject}, indent=2))


if __name__ == "__main__":
    main()

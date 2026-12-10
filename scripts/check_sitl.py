"""Observe a real PX4 SIH process through MQTT and MAVProxy in one isolated run."""

import argparse
import json
import os
import platform
import re
import sys
import time
from importlib.metadata import version
from pathlib import Path

from fastapi.testclient import TestClient
from ofn_center import ingest
from ofn_center.api import create_app
from ofn_center.store import Store, metadata
from ofn_mavlink.frames import RAW_TOPIC, SOURCE, STATUS_TOPIC, decode_datagram
from ofn_mavlink.link import GCS_PORT, LOOPBACK
from ofn_transport import MockTransport
from ofn_transport.mqtt import MqttTransport
from sitl_support import ROOT, loopback_broker, running


def observe(work: Path, build: Path, restart: bool, qgc: Path | None = None) -> dict:
    log = work / "mavproxy.tlog"
    acl = (ROOT / "configs/mosquitto-sitl.acl").read_text()
    with loopback_broker(work, [SOURCE, "mavlink-center", "gcs-gateway"], acl) as (certs, port):
        os.environ.update(
            {
                "DATABASE_URL": "sqlite:///" + str(work / "capture.db"),
                "OFN_VIEWER_TOKEN": "sitl-integration-viewer",
                "OFN_SITL_BROKER": "localhost",
                "OFN_SITL_MQTT_PORT": str(port),
                "OFN_SITL_CERTS": certs,
                "OFN_CERTS": certs,
                "MQTT_HOST": "localhost",
                "MQTT_PORT": str(port),
            }
        )
        metadata.create_all(Store(os.environ["DATABASE_URL"]).engine)
        # The core demo broker is independent of this SITL integration. The
        # production SITL subscriber, archive and viewer routes all run here.
        ingest.MqttTransport = lambda _: MockTransport()  # type: ignore[misc,assignment]
        command = [
            sys.executable,
            "-u",
            "-m",
            "MAVProxy.mavproxy",
            f"--master=udpin:{LOOPBACK}:{GCS_PORT}",
            f"--logfile={log}",
            "--daemon",
            "--nowait",
            "--heartbeat-rate=0",
            "--streamrate=-1",
            "--default-modules=log",
            "--mav20",
        ]
        overrides = None
        if qgc:
            config = work / "qgc-config" / "QGroundControl"
            config.mkdir(parents=True)
            (config / "QGroundControl.ini").write_text(
                "[AutoConnect]\nautoConnectUDP=true\n"
                f"udpListenPort={GCS_PORT}\n"
                "autoConnectPixhawk=false\nautoConnectSiKRadio=false\n"
                "autoConnectRTKGPS=false\nautoConnectLibrePilot=false\nautoConnectZeroConf=false\n"
            )
            overrides = {
                "QT_QPA_PLATFORM": "offscreen",
                "QT_QUICK_BACKEND": "software",
                "QT_LOGGING_TO_CONSOLE": "1",
                "XDG_CONFIG_HOME": str(config.parent),
                "XDG_CACHE_HOME": str(work / "qgc-cache"),
            }
            command = [str(qgc), "--logging=Vehicle.MultiVehicleManager"]
        gcs_log = work / ("qgc.log" if qgc else "mavproxy.log")
        evidence = gcs_log if qgc else log.with_suffix(".tlog.raw")
        base = [sys.executable, "-u", "-m", "ofn_mavlink.link"]
        with (
            TestClient(create_app()) as http,
            running(command, gcs_log, work, overrides) as gcs,
            running(base + ["gateway"], work / "gateway.log"),
        ):
            assert http.get("/api/v1/mavlink/live").status_code == 401
            login = http.post("/api/v1/session", json={"token": os.environ["OFN_VIEWER_TOKEN"]})
            login.raise_for_status()
            with running(base + ["ingress", "--px4-build", str(build)], work / "px4.log") as px4:
                first, shared, startup_s = wait_for_overlap(http, px4, gcs, evidence, qgc=bool(qgc))
            stale_timeout = time.monotonic() + 8
            while (
                time.monotonic() < stale_timeout
                and http.get("/api/v1/mavlink/live").json()["online"]
            ):
                time.sleep(0.2)
            live = http.get("/api/v1/mavlink/live").json()
            assert not live["online"] and all(row["stale"] for row in live["messages"])
            assert http.get("/api/v1/mavlink/history").json()["mode"] == "REPLAY"
            assert not http.get("/api/v1/state").json()["devices"]
            second = None
            if restart:
                with running(
                    base + ["ingress", "--px4-build", str(build)], work / "px4-restart.log"
                ) as px4:
                    second, _, _ = wait_for_overlap(
                        http, px4, gcs, evidence, prior=first["session_id"]
                    )
                    assert second["session_id"] != first["session_id"]
        denied = MqttTransport("gcs-gateway").probe_denial(
            [RAW_TOPIC, STATUS_TOPIC, "ofn/v1/simulation/sim-01/request"]
        )
        assert denied == [135, 135, 135]
        return {
            "backend": "PX4 SIH 1.16.0",
            "gcs": "QGroundControl 5.1.5" if qgc else "MAVProxy " + version("MAVProxy"),
            "time_to_concurrent_observation_s": startup_s,
            "gcs_vehicle_detected_from_heartbeat": True if qgc else None,
            "python": platform.python_version(),
            "platform": platform.platform(),
            "shared_unique_frames": len(shared) if not qgc else None,
            "shared_message_types": sorted({frame.name for frame in shared.values()}),
            "session_id": first["session_id"],
            "restarted_session_id": second["session_id"] if second else None,
            "center_message_types": [row["type"] for row in first["messages"]],
            "mavproxy_publish_denied": denied,
            "offline_stale": True,
            "archive_isolated_from_core_live": True,
        }


def wait_for_overlap(http, px4, gcs, log: Path, prior: str | None = None, qgc: bool = False):
    started = time.monotonic()
    deadline = started + 40
    while time.monotonic() < deadline:
        if px4.poll() is not None or gcs.poll() is not None:
            raise RuntimeError(
                f"Process exited before telemetry: PX4={px4.poll()}, GCS={gcs.poll()}"
            )
        live = http.get("/api/v1/mavlink/live").json()
        archived = http.get("/api/v1/mavlink/history?limit=100").json()["frames"]
        if log.exists() and live["session_id"] != prior and live["online"]:
            rows = [row for row in archived if row["session_id"] == live["session_id"]]
            center_raw = {bytes.fromhex(row["raw_hex"]) for row in rows}
            if qgc:
                detected = re.search(
                    r"Adding new vehicle.*\b1 1 12 2\b", log.read_text(errors="replace")
                )
                names = {row["type"] for row in live["messages"]}
                if (
                    detected
                    and {"HEARTBEAT", "ATTITUDE"} <= names
                    and names
                    & {
                        "GLOBAL_POSITION_INT",
                        "GPS_RAW_INT",
                    }
                ):
                    return live, {}, round(time.monotonic() - started, 3)
                time.sleep(0.2)
                continue
            wire, _ = decode_datagram(log.read_bytes())
            actual = {row.raw: row for row in wire if row.raw in center_raw}
            names = {row.name for row in actual.values()}
            if "HEARTBEAT" in names and {"ATTITUDE", "GLOBAL_POSITION_INT"} & names:
                return live, actual, round(time.monotonic() - started, 3)
        time.sleep(0.2)
    raise TimeoutError(
        "PX4 and the third-party GCS did not supply matching evidence within 40 seconds"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--px4-build", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--restart", action="store_true")
    parser.add_argument("--qgc-app", type=Path)
    args = parser.parse_args()
    if args.qgc_app and args.restart:
        parser.error("--restart is verified using MAVProxy raw logs")
    args.output.mkdir(parents=True, exist_ok=False)
    result = observe(args.output.resolve(), args.px4_build.resolve(), args.restart, args.qgc_app)
    (args.output / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

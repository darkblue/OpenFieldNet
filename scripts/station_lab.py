"""Operate scoped simulated station processes on the private ArduCopter Compose network."""

import argparse
import fcntl
import json
import math
import os
import re
import subprocess
from pathlib import Path
from urllib.request import Request, urlopen

from bootstrap import ROOT, issue_station_cert

POLICY = ROOT / ".local/ardu-membership"
COMPOSE = [
    "docker",
    "compose",
    "-f",
    "compose.yaml",
    "-f",
    "compose.ardupilot.yaml",
    "--profile",
    "ardupilot",
]
ID = re.compile(r"station-lab-[a-z0-9]+(?:-[a-z0-9]+)*\Z")
KINDS = ("fixed", "vehicle", "vessel", "portable", "edge")


def access(identity: str, allowed: bool) -> None:
    with urlopen(
        Request(
            f"http://127.0.0.1:3000/api/v1/sitl-topology/access/{identity}?allowed={str(allowed).lower()}",
            method="PUT",
            headers={"Authorization": "Bearer " + (POLICY / "admin-token").read_text().strip()},
        ),
        timeout=5,
    ):
        pass


def access_rules(identities) -> str:
    rules = (ROOT / "configs/mosquitto-ardu.acl").read_text().rstrip()
    for identity in sorted(identities):
        if not ID.fullmatch(identity) or len(identity) > 32:
            raise ValueError("Invalid station in local policy")
        base = f"ofn/v1/sitl-station/{identity}"
        rules += (
            f"\n\nuser {identity}\n"
            f"topic write {base}/receive\n"
            f"topic write {base}/presence\n"
            f"topic write {base}/journal\n"
            f"topic read {base}/ack\n"
            f"\nuser observe-{identity}\n"
            "topic read ofn/v1/mavlink/arducopter/evidence"
        )
    return rules + "\n"


def atomic_text(path: Path, contents: str) -> None:
    staging = path.with_suffix(".tmp")
    staging.write_text(contents)
    staging.replace(path)


def update_rules(identity: str, allowed: bool) -> None:
    with (POLICY / "admin.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = POLICY / "approved.json"
        identities = set(json.loads(path.read_text())) if path.exists() else set()
        if allowed:
            identities.add(identity)
        else:
            identities.discard(identity)
        atomic_text(POLICY / "broker/acl", access_rules(identities))
        atomic_text(path, json.dumps(sorted(identities)))
        subprocess.run([*COMPOSE, "kill", "-s", "HUP", "ardu-broker"], cwd=ROOT, check=True)


def docker(*args, **kwargs):
    return subprocess.run(["docker", *args], cwd=ROOT, check=True, **kwargs)


def stop(identity: str) -> None:
    docker("stop", "--time", "6", identity)
    docker("rm", identity)


def start(identity: str, args) -> None:
    node = POLICY / "nodes" / identity
    certs = node / "certs"
    certs.mkdir(parents=True, exist_ok=True)
    (certs / "ca.crt").write_bytes((ROOT / ".local/ardu-certs/ca.crt").read_bytes())
    for principal in (identity, "observe-" + identity):
        issue_station_cert(POLICY, certs / principal, principal)
    config = node / "station.json"
    config.write_text(
        json.dumps(
            {
                "station_id": identity,
                "kind": args.kind,
                "position_enu_m": [args.east, args.north, 0],
                "east_velocity_mps": 1 if args.kind in ("vehicle", "vessel") else 0,
                "capabilities": {
                    "observation": args.observation_capability,
                    "media": args.media_capability,
                },
            }
        )
    )
    state = node / "state"
    state.mkdir(exist_ok=True)
    access(identity, True)
    update_rules(identity, True)
    docker(
        "run",
        "-d",
        "--init",
        "--name",
        identity,
        "--network",
        "openfieldnet_ardupilot",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--mount",
        f"type=bind,src={certs},dst=/certs,readonly",
        "--mount",
        f"type=bind,src={config},dst=/station.json,readonly",
        "--mount",
        f"type=bind,src={state},dst=/state",
        "-e",
        "OFN_CERTS=/certs",
        "-e",
        "MQTT_HOST=ardu-broker",
        "-e",
        "OFN_STATION_CONFIG=/station.json",
        "-e",
        "OFN_STATION_STATE=/state",
        "-e",
        "OFN_STATION_SPLIT_LINKS=1",
        os.getenv("OFN_STATION_RUNTIME_IMAGE", "openfieldnet-runtime:dev"),
        "python",
        "-m",
        "ofn_mavlink.station",
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=(
            "join",
            "leave",
            "revoke",
            "backhaul",
            "observation",
            "pause",
            "resume",
            "restart",
            "cache",
        ),
    )
    parser.add_argument("station")
    parser.add_argument("--kind", choices=KINDS, default="fixed")
    parser.add_argument(
        "--observation-capability", choices=("arducopter_mqtt", "none"), default="arducopter_mqtt"
    )
    parser.add_argument("--media-capability", choices=("none", "external"), default="none")
    parser.add_argument("--east", type=float, default=15)
    parser.add_argument("--north", type=float, default=15)
    parser.add_argument("--down", action="store_true")
    args = parser.parse_args()
    station = args.station
    if (
        not ID.fullmatch(station)
        or len(station) > 32
        or not all(math.isfinite(n) for n in (args.east, args.north))
    ):
        parser.error("use a station-lab-* identity and finite synthetic coordinates")
    with (POLICY / f"{station}.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        execute(args)


def execute(args) -> None:
    station = args.station
    state = POLICY / "nodes" / station / "state"
    if args.action == "join":
        start(station, args)
    elif args.action == "leave":
        stop(station)
    elif args.action == "revoke":
        access(station, False)
        update_rules(station, False)
        # Stopping the agent is a separate action so live revocation can be observed.
    elif args.action == "cache":
        # An operator reads the node's own local status, outside the center data path.
        db = state / "station.db"
        import sqlite3

        with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True) as journal:
            stats = {}
            for table in ("receptions", "notices"):
                count, pending = journal.execute(
                    f"SELECT count(*), count(*) FILTER(WHERE confirmed=0) FROM {table}"
                ).fetchone()
                stats[table] = {"total": count, "pending": pending}
            print(json.dumps(stats))
    elif args.action in ("backhaul", "observation"):
        path = state / "simulation-links.json"
        control = json.loads(path.read_text()) if path.exists() else {}
        control[args.action] = not args.down
        atomic_text(path, json.dumps(control))
    else:
        docker("unpause" if args.action == "resume" else args.action, station)


if __name__ == "__main__":
    main()

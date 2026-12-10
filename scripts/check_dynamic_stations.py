"""Exercise authenticated topology changes on a running ArduCopter Compose stack."""

import json
import platform
import subprocess
import sys
import time
from datetime import UTC, datetime
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPCookieProcessor, Request, build_opener

from station_lab import COMPOSE, POLICY, ROOT, issue_station_cert

BASE = "http://127.0.0.1:3000/api/v1"
TOPOLOGY = "/sitl-topology"
LIVE = "/mavlink/live?source=arducopter"
FIXED = "station-lab-fixed"
MOVING = "station-lab-vehicle"
VESSEL = "station-lab-vessel"


def command(*args):
    output = subprocess.check_output(
        [sys.executable, "scripts/station_lab.py", *args], text=True, timeout=30
    )
    return output


def compose(*args):
    subprocess.run([*COMPOSE, *args], timeout=30, check=True, stdout=sys.stderr)


def wait(description, check, seconds=30):
    deadline = time.monotonic() + seconds
    last = None
    while time.monotonic() < deadline:
        try:
            last = check()
            if last:
                return last
        except (TimeoutError, URLError):
            pass
        time.sleep(0.25)
    raise TimeoutError(f"{description}: {last}")


def denied_station() -> list[int]:
    identity = "station-lab-denied"
    certs = POLICY / "nodes" / identity / "certs"
    certs.mkdir(parents=True, exist_ok=True)
    (certs / "ca.crt").write_bytes((ROOT / ".local/ardu-certs/ca.crt").read_bytes())
    issue_station_cert(POLICY, certs / identity, identity)
    command = [
        "docker",
        "run",
        "--rm",
        "--network",
        "openfieldnet_ardupilot",
        "--mount",
        f"type=bind,src={certs},dst=/certs,readonly",
        "-e",
        "OFN_CERTS=/certs",
        "-e",
        "MQTT_HOST=ardu-broker",
        "openfieldnet-runtime:dev",
        "python",
        "-c",
        (
            "import json; from ofn_transport.mqtt import MqttTransport; "
            "print(json.dumps(MqttTransport('station-lab-denied').probe_denial(["
            "'ofn/v1/sitl-station/station-lab-denied/presence', "
            "'ofn/v1/sitl-station/station-lab-denied/receive', "
            "'ofn/v1/sitl-station/station-lab-fixed/presence'])))"
        ),
    ]
    return json.loads(subprocess.check_output(command, text=True, timeout=25))


def main():
    token = next(
        line.partition("=")[2]
        for line in Path(".env").read_text().splitlines()
        if line.startswith("OFN_VIEWER_TOKEN=")
    )
    http = build_opener(HTTPCookieProcessor(CookieJar()))

    def get(path):
        with http.open(BASE + path, timeout=3) as response:
            return json.load(response)

    def report():
        return get(TOPOLOGY + "?limit=100")

    def node(station):
        return next((row for row in report()["nodes"] if row["station_id"] == station), {})

    def dimension(station, name, value):
        return node(station).get("dimensions", {}).get(name, {}).get("state") == value

    def event(station, name):
        return any(r["station_id"] == station and r["event"] == name for r in report()["events"])

    def ingest_changed(station, previous):
        return get("/sitl-stations")["station_counts"].get(station, 0) > previous

    def cache(station):
        return json.loads(command("cache", station))

    with http.open(
        Request(
            BASE + "/session",
            data=json.dumps({"token": token}).encode(),
            headers={"Content-Type": "application/json"},
        ),
        timeout=4,
    ):
        pass

    def start_for(service):
        container = subprocess.check_output([*COMPOSE, "ps", "-q", service], text=True).strip()
        return subprocess.check_output(
            ["docker", "inspect", "-f", "{{.State.StartedAt}}", container], text=True
        )

    initial_broker = start_for("ardu-broker")
    initial_center = start_for("api")
    original = get(LIVE)["session_id"]
    assert original
    try:
        http.open(
            Request(BASE + TOPOLOGY + "/access/station-lab-denied?allowed=true", method="PUT"),
            timeout=4,
        )
        raise AssertionError("The unsigned registration was accepted")
    except HTTPError as exc:
        assert exc.code == 401

    denied = denied_station()
    assert denied == [135, 135, 135]
    command("join", FIXED)
    wait("fixed joins existing SITL", lambda: dimension(FIXED, "observation", "ONLINE"))
    command("join", MOVING, "--kind", "vehicle", "--east", "24")
    command("join", VESSEL, "--kind", "vessel", "--north", "35")
    wait("moving joins", lambda: dimension(MOVING, "observation", "ONLINE"))
    wait("vessel joins", lambda: dimension(VESSEL, "observation", "ONLINE"))
    assert (
        node(MOVING)["station"]["kind"] == "vehicle" and node(VESSEL)["station"]["kind"] == "vessel"
    )

    shared = {}

    def overlap():
        for row in get("/sitl-stations?limit=100")["records"]:
            shared.setdefault(row["event"]["event_id"], set()).add(row["station"]["station_id"])
        return sum({FIXED, MOVING, VESSEL} <= receivers for receivers in shared.values())

    shared_count = wait("one original event across independent dynamic sites", overlap)

    command("leave", FIXED)
    wait("graceful leave", lambda: event(FIXED, "leave"))
    assert node(FIXED)["position_status"] == "LAST_KNOWN"

    subprocess.run(["docker", "kill", "--signal", "KILL", VESSEL], check=True, stdout=sys.stderr)
    wait("MQTT Will from killed process", lambda: event(VESSEL, "will"))
    assert dimension(VESSEL, "process", "UNKNOWN")

    before = get("/sitl-stations")["station_counts"][MOVING]
    command("backhaul", MOVING, "--down")
    wait("backhaul unavailable", lambda: dimension(MOVING, "backhaul", "OFFLINE"))
    assert dimension(MOVING, "observation", "UNKNOWN")
    offline_samples = wait(
        "actual receptions saved with backhaul interrupted",
        lambda: (count := cache(MOVING)["receptions"]["pending"]) >= 6 and count,
    )
    # One in-flight write can win the race with a control-file read. Subsequent
    # offline data are proven by pending local records and recovery below.
    frozen = get("/sitl-stations")["station_counts"][MOVING]
    time.sleep(1)
    assert get("/sitl-stations")["station_counts"][MOVING] == frozen
    command("backhaul", MOVING)
    wait(
        "receipt and local advisory journal recovery",
        lambda: ingest_changed(MOVING, frozen + offline_samples - 1),
    )
    wait(
        "recovered interruption journal",
        lambda: any(
            row["station_id"] == MOVING and row["event"] == "backhaul_interrupted"
            for row in report()["recent_journal"]
        ),
    )
    assert frozen >= before
    wait("connected with same instance", lambda: event(MOVING, "reconnected"))

    old_session = node(MOVING)["session_id"]
    command("restart", MOVING)
    wait(
        "persistent local identity with a new session",
        lambda: (
            node(MOVING).get("session_id") not in (None, old_session) and event(MOVING, "restarted")
        ),
    )
    command("observation", MOVING, "--down")
    wait("independent observation unavailable", lambda: dimension(MOVING, "observation", "OFFLINE"))
    assert dimension(MOVING, "backhaul", "ONLINE")
    compose("stop", "station-fixed-a", "station-fixed-b", "station-mobile-c")
    wait(
        "all observer paths unavailable",
        lambda: all(
            row["dimensions"]["observation"]["state"] != "ONLINE" for row in report()["nodes"]
        ),
    )
    assert get(LIVE)["session_id"] == original
    compose("start", "station-fixed-a", "station-fixed-b", "station-mobile-c")
    command("observation", MOVING)
    wait("restored observation", lambda: dimension(MOVING, "observation", "ONLINE"))

    assert start_for("api") == initial_center
    compose("restart", "api")
    wait(
        "stored registry and topology after center restart",
        lambda: node(MOVING).get("session_id") not in (None, old_session) and event(FIXED, "leave"),
    )
    wait(
        "same SITL process after center reconnect",
        lambda: get(LIVE)["online"] and get(LIVE)["session_id"] == original,
    )
    command("revoke", MOVING)
    wait("live scope revoked", lambda: dimension(MOVING, "membership", "REVOKED"))
    first = cache(MOVING)["receptions"]["total"]
    time.sleep(2)
    assert cache(MOVING)["receptions"]["total"] <= first + 1

    first_page = get(TOPOLOGY + "?limit=3")
    older = get(TOPOLOGY + "?limit=3&before=" + str(first_page["next_before"]))
    assert min(row["id"] for row in first_page["events"]) > max(
        row["id"] for row in older["events"]
    )
    assert get(LIVE)["session_id"] == original
    assert start_for("ardu-broker") == initial_broker
    print(
        json.dumps(
            {
                "platform": platform.platform(),
                "at": datetime.now(UTC).isoformat(),
                "source": "ArduCopter 4.6.3 SITL",
                "sitl_session": original,
                "shared_event_ids": shared_count,
                "offline_pending_receipts": offline_samples,
                "unauthorized_registration": 401,
                "unauthorized_mqtt_puback": denied,
                "historical_cursor_verified": True,
                "broker_start_unchanged": True,
                "center_start_unchanged_before_recovery_test": True,
                "events": sorted({event["event"] for event in report()["events"]}),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

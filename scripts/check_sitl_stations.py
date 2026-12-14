"""Verify multi-station provenance and SQLite backlog replay through a real Compose run."""

import http.cookiejar
import json
import subprocess
import time
from datetime import UTC, datetime
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener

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
BASE = "http://127.0.0.1:3000/api/v1"
STATIONS = {"station-fixed-a", "station-fixed-b", "station-mobile-c"}


def main() -> None:
    with open(".env") as config:
        token = next(
            line.partition("=")[2].strip()
            for line in config
            if line.startswith("OFN_VIEWER_TOKEN=")
        )
    opener = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
    with opener.open(
        Request(
            BASE + "/session",
            data=json.dumps({"token": token}).encode(),
            headers={"Content-Type": "application/json"},
        ),
        timeout=5,
    ):
        pass

    def query(through=None):
        params = {"limit": "100"}
        if through is not None:
            params["observed_through"] = through.isoformat()
        with opener.open(BASE + "/sitl-stations?" + urlencode(params), timeout=5) as response:
            return json.load(response)

    def wait(predicate):
        deadline = time.monotonic() + 35
        while time.monotonic() < deadline:
            try:
                report = query()
                if predicate(report):
                    return report
            except URLError:
                pass
            time.sleep(0.3)
        raise TimeoutError("Station evidence did not meet the acceptance condition")

    def shared(report):
        heard = {}
        for row in report["records"]:
            heard.setdefault(row["event"]["event_id"], set()).add(row["station"]["station_id"])
        return sum(ids == STATIONS for ids in heard.values())

    before = wait(lambda report: bool(shared(report)))
    mobile = {
        row["station_session"]
        for row in before["records"]
        if row["station"]["station_id"] == "station-mobile-c"
    }
    assert before["unique_events"] < sum(before["station_counts"].values())
    assert all(row["provenance"] == "mqtt_reception" for row in before["records"])

    subprocess.run([*COMPOSE, "stop", "api"], check=True, timeout=25)
    outage = datetime.now(UTC)
    try:
        time.sleep(2)
        subprocess.run([*COMPOSE, "restart", "station-mobile-c"], check=True, timeout=25)
        time.sleep(2)
        restored = datetime.now(UTC)
    finally:
        subprocess.run([*COMPOSE, "start", "api"], check=True, timeout=25)

    recovered_ids = set()

    def restored_observations(report):
        # New traffic can push the entire outage out of the newest 100 observations.
        # Check immutable evidence independently of the mobile station's current session.
        if not recovered_ids:
            recovered_ids.update(
                row["record_id"]
                for row in query(restored)["records"]
                if outage <= datetime.fromisoformat(row["observed_at"]) <= restored
            )
        new_mobile_session = any(
            row["station"]["station_id"] == "station-mobile-c"
            and row["station_session"] not in mobile
            for row in report["records"]
        )
        return bool(recovered_ids) and new_mobile_session

    after = wait(restored_observations)
    print(
        json.dumps(
            {
                "source": "ArduCopter 4.6.3 SITL",
                "three_station_shared_events_before_outage": shared(before),
                "recovered_reception_rows_in_offline_window": len(recovered_ids),
                "station_mobile_restarted": True,
                "station_counts": after["station_counts"],
                "unique_events": after["unique_events"],
                "replay_separate": after["mode"] == "REPLAY",
            }
        )
    )


if __name__ == "__main__":
    main()

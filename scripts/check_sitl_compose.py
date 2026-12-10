"""Exercise the deployed authenticated SITL pipeline through the web entry point."""

import argparse
import http.cookiejar
import json
import os
import time
from urllib.error import URLError
from urllib.request import HTTPCookieProcessor, Request, build_opener

BASE = "http://127.0.0.1:3000/api/v1"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", choices=("px4-sih", "arducopter"), default="px4-sih")
    source = parser.parse_args().source
    with open(".env") as config:
        token = next(
            line.partition("=")[2].strip()
            for line in config
            if line.startswith("OFN_VIEWER_TOKEN=")
        )
    opener = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
    login = Request(
        BASE + "/session",
        data=json.dumps({"token": token}).encode(),
        headers={"Content-Type": "application/json"},
    )
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        try:
            with opener.open(login, timeout=3):
                pass
            with opener.open(BASE + f"/mavlink/live?source={source}", timeout=3) as response:
                live = json.load(response)
            if {"HEARTBEAT", "ATTITUDE"} <= {row["type"] for row in live["messages"]}:
                break
        except (TimeoutError, URLError):
            pass
        time.sleep(0.5)
    else:
        raise TimeoutError("No PX4 heartbeat and attitude observed by the Compose center")

    with opener.open(BASE + f"/mavlink/history?source={source}", timeout=3) as response:
        history = json.load(response)
    assert history["mode"] == "REPLAY"
    assert history["frames"] and all(
        row["length"] == len(bytes.fromhex(row["raw_hex"])) for row in history["frames"]
    )
    print(
        json.dumps(
            {
                "session_id": live["session_id"],
                "message_types": [row["type"] for row in live["messages"]],
                "archive_frames": len(history["frames"]),
                "platform": os.uname().machine,
            }
        )
    )


if __name__ == "__main__":
    main()

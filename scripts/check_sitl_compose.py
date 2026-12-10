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
    names = ("px4-sih", "arducopter")
    parser.add_argument("--source", choices=(*names, "both"), default="px4-sih")
    selected = parser.parse_args().source
    sources = names if selected == "both" else (selected,)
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

    def query(kind, source):
        with opener.open(BASE + f"/mavlink/{kind}?source={source}", timeout=3) as response:
            return json.load(response)

    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            with opener.open(login, timeout=3):
                pass
            live = {source: query("live", source) for source in sources}
            if all(
                report["online"]
                and report["source"] == source
                and {"HEARTBEAT", "ATTITUDE"} <= {row["type"] for row in report["messages"]}
                for source, report in live.items()
            ):
                break
        except (TimeoutError, URLError):
            pass
        time.sleep(0.5)
    else:
        raise TimeoutError(f"No current heartbeat and attitude for {sources}")

    assert len({row["session_id"] for row in live.values()}) == len(sources)
    results = {}
    for source, report in live.items():
        history = query("history", source)
        assert history["mode"] == "REPLAY"
        assert history["frames"] and all(
            row["source"] == source and row["length"] == len(bytes.fromhex(row["raw_hex"]))
            for row in history["frames"]
        )
        results[source] = {
            "session_id": report["session_id"],
            "message_types": [row["type"] for row in report["messages"]],
            "archive_frames": len(history["frames"]),
        }
    print(json.dumps({"sources": results, "platform": os.uname().machine}))


if __name__ == "__main__":
    main()

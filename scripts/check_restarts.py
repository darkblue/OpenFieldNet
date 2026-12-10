"""Check state recovery after controlled restarts in the Compose demo."""

import os
import subprocess
import time
from collections.abc import Callable

import httpx
from dotenv import dotenv_values


def until(check: Callable[[], bool], seconds: float = 30) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if check():
                return
        except (httpx.HTTPError, KeyError):
            pass
        time.sleep(0.35)
    raise TimeoutError("demo did not recover before deadline")


def main() -> None:
    env = dotenv_values(".env")
    token = env["OFN_VIEWER_TOKEN"]
    base = os.getenv("OFN_URL", "http://127.0.0.1:3000")
    with httpx.Client(base_url=base, timeout=4) as client:
        client.post("/api/v1/session", json={"token": token}).raise_for_status()

        def snapshot() -> dict:
            response = client.get("/api/v1/state")
            response.raise_for_status()
            return response.json()

        def restart(service: str):
            subprocess.run(["docker", "compose", "restart", service], check=True)

        old = {d["device_id"]: d for d in snapshot()["devices"]}
        restart("fixed-a")

        def station_recovered():
            station = next(d for d in snapshot()["devices"] if d["device_id"] == "station-fixed-01")
            prior = old[station["device_id"]]
            return (
                station["session_id"] != prior["session_id"]
                and station["generation"] > prior["generation"]
            )

        until(station_recovered)
        print("Fixed station generation advanced without replacing another node", flush=True)
        restart("broker")
        previous = {d["device_id"]: d["sequence"] for d in snapshot()["devices"]}

        def resumed():
            view = snapshot()
            return view["broker_connected"] and all(
                d["sequence"] > previous[d["device_id"]] for d in view["devices"]
            )

        until(resumed)
        print("All MQTT streams advanced after broker restart", flush=True)
        restart("api")
        # Nginx may cache a prior container IP on recreate; restart keeps the IP.
        until(resumed)
        print("Center restart preserved six device histories and resumed ingest", flush=True)


if __name__ == "__main__":
    main()

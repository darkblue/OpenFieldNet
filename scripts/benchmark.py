"""Measure a running local Compose demo. Emit JSON without credentials."""

import json
import os
import statistics
import subprocess
import time
from datetime import UTC, datetime

import httpx
from dotenv import dotenv_values
from websockets.sync.client import connect


def main() -> None:
    base = os.getenv("OFN_URL", "http://127.0.0.1:3000")
    token = os.getenv("OFN_VIEWER_TOKEN") or dotenv_values(".env")["OFN_VIEWER_TOKEN"]
    latency = []
    sequences = {}
    with httpx.Client(base_url=base, timeout=5) as http:
        http.post("/api/v1/session", json={"token": token}).raise_for_status()
        cookie = http.cookies["ofn_viewer"]
        with connect(
            base.replace("http", "ws", 1) + "/api/v1/live",
            additional_headers={"Cookie": "ofn_viewer=" + cookie},
            proxy=None,
        ) as ws:
            started = time.monotonic()
            for _ in range(12):
                data = json.loads(ws.recv(timeout=5))
                now = datetime.now(UTC)
                assert len(data["devices"]) == 6
                for device in data["devices"]:
                    sequences.setdefault(device["device_id"], []).append(device["sequence"])
                    captured = datetime.fromisoformat(device["captured_at"])
                    latency.append((now - captured).total_seconds() * 1000)
            elapsed = time.monotonic() - started
        metrics = http.get("/metrics").text
    names = subprocess.check_output(["docker", "compose", "ps", "-q"], text=True).split()
    stats = subprocess.check_output(
        ["docker", "stats", "--no-stream", "--format", "{{json .}}", *names], text=True
    )
    print(
        json.dumps(
            {
                "snapshots": 12,
                "duration_s": round(elapsed, 2),
                "ws_updates_hz": round(11 / elapsed, 2),
                "source_hz": {k: round((v[-1] - v[0]) / elapsed, 2) for k, v in sequences.items()},
                "capture_to_ws_client_ms_p50": round(statistics.median(latency), 1),
                "capture_to_ws_client_ms_p95": round(statistics.quantiles(latency, n=20)[18], 1),
                "sample_counters": [
                    line for line in metrics.splitlines() if line.startswith("ofn_samples_total")
                ],
                "container_sample": [
                    {k: r[k] for k in ["Name", "CPUPerc", "MemUsage"]}
                    for r in map(json.loads, stats.splitlines())
                ],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

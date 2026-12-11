"""Separate actual process workloads from scenario-clock communication estimates."""

import hashlib
import resource
import shutil
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from time import perf_counter_ns
from urllib.request import ProxyHandler, build_opener
from uuid import uuid4

from .communication_observability import telemetry_trial

BULK_BYTES = 2 << 20
BULK_PAYLOAD = b"0123456789abcdef" * (BULK_BYTES // 16)


class BulkHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args) -> None:
        pass

    def do_GET(self) -> None:
        if self.path != "/synthetic-file":
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(BULK_BYTES))
        self.end_headers()
        self.wfile.write(BULK_PAYLOAD)


def bulk_loopback() -> dict:
    with ThreadingHTTPServer(("127.0.0.1", 0), BulkHandler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            samples = []
            for _ in range(5):
                began = perf_counter_ns()
                url = f"http://127.0.0.1:{server.server_port}/synthetic-file"
                with build_opener(ProxyHandler({})).open(url, timeout=5) as response:
                    data = response.read(BULK_BYTES + 1)
                elapsed = (perf_counter_ns() - began) / 1e6
                if (
                    len(data) != BULK_BYTES
                    or hashlib.sha256(data).digest() != hashlib.sha256(BULK_PAYLOAD).digest()
                ):
                    raise ValueError("bulk transfer content mismatch")
                samples.append({"received_bytes": len(data), "elapsed_ms": elapsed})
        finally:
            server.shutdown()
            thread.join()
    return {
        "method": "HTTP loopback first request through file byte read; SHA-256 verified separately",
        "clock": "local_monotonic",
        "samples": samples,
    }


def media_competition(root: Path) -> dict:
    ffmpeg = shutil.which("ffmpeg")
    fixture = Path("fixtures/flight-review/clock.webm")
    if not ffmpeg or not fixture.is_file():
        return {"status": "NOT_RUN", "reason": "ffmpeg_or_fixture_unavailable"}
    control = root / "media-control"
    busy = root / "media-busy"
    control.mkdir()
    busy.mkdir()
    # Use an identical scenario profile in both phases. The decoder is an independent process.
    phases = telemetry_trial(control, uuid4(), "multipath")
    argv = [
        ffmpeg,
        "-nostdin",
        "-v",
        "error",
        "-stream_loop",
        "4",
        "-i",
        str(fixture),
        "-f",
        "null",
        "-",
    ]
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    began = perf_counter_ns()
    with subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as player:
        active_before = player.poll() is None
        loaded = telemetry_trial(busy, uuid4(), "multipath")
        active_after = player.poll() is None
        try:
            _, errors = player.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            player.kill()
            player.communicate()
            return {"status": "FAIL", "reason": "ffmpeg_decode_timeout"}
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    return {
        "status": "OBSERVED" if player.returncode == 0 else "FAIL",
        "method": "independent local FFmpeg decoder; not a live media transport measurement",
        "ffmpeg_exit_code": player.returncode,
        "error": errors.decode(errors="replace")[:300] if errors else None,
        "decoder_active_before_telemetry": active_before,
        "decoder_active_after_telemetry": active_after,
        "decoder_elapsed_ms": (perf_counter_ns() - began) / 1e6,
        "decoder_cpu_ms": ((after.ru_utime + after.ru_stime) - (before.ru_utime + before.ru_stime))
        * 1000,
        "telemetry_only": {"stages": phases["stages"], "resources": phases["resources"]},
        "with_recorded_video_decode": {
            "stages": loaded["stages"],
            "resources": loaded["resources"],
        },
    }

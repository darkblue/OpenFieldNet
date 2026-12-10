"""Loopback-only broker and process helpers for the SITL lab's test scripts."""

import shutil
import socket
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from bootstrap import provision

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def running(command: list[str], log: Path, cwd: Path | None = None) -> Iterator[subprocess.Popen]:
    with log.open("wb") as out:
        task = subprocess.Popen(
            command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT
        )
        try:
            yield task
        finally:
            if task.poll() is None:
                task.terminate()
                try:
                    task.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    task.kill()
                    task.wait()


@contextmanager
def loopback_broker(work: Path, clients: list[str], acl: str) -> Iterator[tuple[str, int]]:
    certs = work / "certs"
    provision(certs, "sitl-broker", clients)
    with socket.socket() as slot:
        slot.bind(("127.0.0.1", 0))
        port = slot.getsockname()[1]
    (work / "acl").write_text(acl)
    config = (
        (ROOT / "configs/mosquitto-sitl.conf")
        .read_text()
        .replace("listener 8883", f"listener {port} 127.0.0.1")
        .replace("/certs/", f"{certs}/")
        .replace("/mosquitto/config/acl", str(work / "acl"))
    )
    path = work / "mosquitto.conf"
    path.write_text(config)
    if shutil.which("mosquitto"):
        command = ["mosquitto", "-c", str(path)]
    else:
        command = [
            "docker",
            "run",
            "--rm",
            "--network=host",
            "--user",
            "0:0",
            "-v",
            f"{work}:{work}:ro",
            "eclipse-mosquitto:2.0",
            "mosquitto",
            "-c",
            str(path),
        ]
        # Mosquitto drops root privileges and needs to traverse this test-only mount.
        work.chmod(0o755)
        certs.parent.chmod(0o755)
    log = work / "broker.log"
    with running(command, log) as broker:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and broker.poll() is None:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise RuntimeError(log.read_text(errors="replace"))
        yield str(certs), port

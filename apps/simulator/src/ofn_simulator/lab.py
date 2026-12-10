"""Private simulation controller for bounded, deterministic packet experiments."""

import json
import os
import platform
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .scenario import Scenario, SimulationController


def restore(report: dict) -> SimulationController:
    controller = SimulationController(Scenario.model_validate(report["config"]))
    controller.start()
    controller.advance(report["simulation_time_s"])
    if report["state"] == "ready":
        controller.reset()
    elif report["state"] == "paused":
        controller.pause()
    elif report["state"] == "ended":
        controller.end()
    return controller


class Lab(HTTPServer):
    def __init__(self):
        super().__init__(("0.0.0.0", 8200), Handler)
        self.template = Scenario.model_validate_json(Path("/scenario.json").read_text())
        directory = Path(os.getenv("OFN_SIM_STATE", "/state"))
        self.checkpoint = directory / "scenario-checkpoint.json"
        self.controller = (
            restore(json.loads(self.checkpoint.read_text()))
            if self.checkpoint.exists()
            else SimulationController(self.template)
        )

    def report(self) -> dict:
        return self.controller.report() | {
            "recorded_at": datetime.now(UTC).isoformat(),
            "environment": {"platform": platform.platform(), "python": platform.python_version()},
            "scope": "isolated synthetic packet experiment",
        }

    def dispatch(self, action: str, data: dict) -> dict:
        match action:
            case "load":
                self.controller = SimulationController(Scenario.model_validate(data))
            case "reset":
                self.controller.reset()
            case "start":
                self.controller.start()
            case "pause":
                self.controller.pause()
            case "end":
                self.controller.end()
            case "advance":
                self.controller.advance(float(data["target_s"]))
            case _:
                raise ValueError("unknown action")
        report = self.report()
        temporary = self.checkpoint.with_suffix(".tmp")
        temporary.write_text(json.dumps(report) + "\n")
        temporary.replace(self.checkpoint)
        return report


class Handler(BaseHTTPRequestHandler):
    server: Lab

    def setup(self) -> None:
        self.request.settimeout(4)
        super().setup()

    def reply(self, status: int, data: dict) -> None:
        payload = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:
        if self.path not in ("/state", "/healthz"):
            self.reply(404, {"status": "unknown_path"})
            return
        self.reply(200, self.server.report())

    def do_POST(self) -> None:
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 <= size <= 65536:
                raise ValueError("invalid payload length")
            body = json.loads(self.rfile.read(size) or b"{}")
            if not isinstance(body, dict):
                raise TypeError("object required")
            self.reply(200, self.server.dispatch(self.path.removeprefix("/"), body))
        except (ValueError, KeyError, TypeError):
            self.reply(422, {"status": "invalid_scenario_or_transition"})


def main() -> None:
    with Lab() as server:
        server.serve_forever()


if __name__ == "__main__":
    main()

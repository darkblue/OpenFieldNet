"""Private simulation controller for bounded, deterministic packet experiments."""

import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from uuid import UUID

from .experiments import ExperimentArchive, export_csv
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
        super().__init__(
            (os.getenv("OFN_LAB_BIND", "0.0.0.0"), int(os.getenv("OFN_LAB_PORT", "8200"))), Handler
        )
        self.template = Scenario.model_validate_json(
            Path(os.getenv("OFN_LAB_SCENARIO", "/scenario.json")).read_text()
        )
        directory = Path(os.getenv("OFN_SIM_STATE", "/state"))
        self.fixtures = Path(os.getenv("OFN_LAB_FIXTURES", "/fixtures"))
        self.archive = ExperimentArchive(directory / "experiments.db")
        saved = self.archive.active()
        checkpoint = directory / "scenario-checkpoint.json"
        if not saved and checkpoint.exists():
            self.controller = restore(json.loads(checkpoint.read_text()))
        else:
            self.controller = restore(saved) if saved else SimulationController(self.template)
        self.saved = saved if saved else self.archive.create(self.controller)

    def report(self) -> dict:
        return {
            k: v
            for k, v in self.saved.items()
            if k
            not in {
                "world",
                "station_observations",
                "navigation",
                "communication",
                "reported_positions",
                "reported_at_s",
            }
        }

    def dispatch(self, action: str, data: dict) -> dict:
        fresh = action in {"load", "reset", "duplicate"}
        match action:
            case "duplicate":
                copy = self.archive.load(UUID(data["experiment_id"]))
                if copy is None:
                    raise ValueError("unknown experiment")
                self.controller = SimulationController(Scenario.model_validate(copy["config"]))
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
        if fresh:
            self.saved = self.archive.create(self.controller)
        else:
            self.saved = self.archive.save(
                self.controller,
                UUID(self.saved["experiment_id"]),
                self.saved["created_at"],
                self.saved["environment"],
            )
        return self.report()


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
        if self.path == "/healthz":
            self.reply(200, {"status": "ok"})
        elif self.path == "/state":
            self.reply(200, self.server.report())
        elif self.path == "/fixtures":
            fixtures = [
                Scenario.model_validate_json(path.read_text()).model_dump(mode="json")
                for path in sorted(self.server.fixtures.glob("S*.json"))
            ]
            self.reply(200, {"fixtures": fixtures})
        elif self.path == "/experiments":
            self.reply(200, {"experiments": self.server.archive.list()})
        elif self.path.startswith("/experiments/"):
            parts = self.path.split("/")
            try:
                report = self.server.archive.load(UUID(parts[2]))
            except ValueError:
                report = None
            if report is None or (len(parts) != 3 and parts[3:] != ["csv"]):
                self.reply(404, {"status": "unknown_experiment"})
            elif len(parts) == 4:
                self.reply(200, {"csv": export_csv(report)})
            else:
                self.reply(200, report)
        else:
            self.reply(404, {"status": "unknown_path"})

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

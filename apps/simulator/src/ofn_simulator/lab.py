"""Private simulation controller for bounded, deterministic packet experiments."""

import json
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .scenario import Scenario, SimulationController


class Lab(HTTPServer):
    def __init__(self):
        super().__init__(("0.0.0.0", 8200), Handler)
        self.template = Scenario.model_validate_json(Path("/scenario.json").read_text())
        self.controller = SimulationController(self.template)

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
        return self.controller.report()


class Handler(BaseHTTPRequestHandler):
    server: Lab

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
        self.reply(
            200, self.server.controller.report() | {"exported_at": datetime.now(UTC).isoformat()}
        )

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

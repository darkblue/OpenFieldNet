"""Authenticated loopback observation, with bounded response sizes."""

import hmac
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

from .runtime import Runtime


def serve(runtime: Runtime, host: str, port: int, key: bytes) -> tuple[HTTPServer, Thread]:
    class Handler(BaseHTTPRequestHandler):
        timeout = 3

        def do_GET(self) -> None:
            authorization = self.headers.get("Authorization", "").encode()
            if not hmac.compare_digest(authorization, b"Bearer " + key):
                self.reply(401, {"error": "unauthorized"})
                return
            if self.path == "/v1/inventory":
                self.reply(200 if runtime.view else 503, runtime.view.get("inventory", {}))
            elif self.path == "/v1/state":
                self.reply(200 if runtime.view else 503, runtime.view)
            elif self.path == "/v1/events":
                self.reply(200, {"records": runtime.recent})
            elif self.path == "/v1/logs":
                try:
                    with (runtime.config.state / "runtime.log").open("rb") as stream:
                        end = stream.seek(0, 2)
                        stream.seek(max(0, end - 8192))
                        tail = stream.read(8192).decode(errors="replace")
                except OSError:
                    self.reply(503, {"error": "logs_unavailable"})
                else:
                    self.reply(200, {"log_tail": tail})
            else:
                self.reply(404, {"error": "not_found"})

        def reply(self, code: int, payload: dict) -> None:
            encoded = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, _format, *_args):
            pass

    server = HTTPServer((host, port), Handler)
    thread = Thread(target=server.serve_forever, name="edge-diagnostics", daemon=True)
    thread.start()
    return server, thread

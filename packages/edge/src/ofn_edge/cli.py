"""Command line for standalone deployment and local inspection."""

import argparse
import json
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from . import package_version
from .config import STATIONS, ConfigurationError, load
from .diagnostics import serve
from .lifecycle import signal_stop
from .provenance import PROCESS, config_digest
from .runtime import Runtime
from .storage_guard import private_directory


def inspection(path: Path, action: str, limit: int) -> tuple[dict, int]:
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=2)) as db:
        if action == "check-store":
            check = [row[0] for row in db.execute("PRAGMA quick_check")]
            return {"sqlite_check": check}, 0 if check == ["ok"] else 1
        records = [
            json.loads(row[0])
            for row in db.execute(
                "SELECT payload FROM events ORDER BY rowid DESC LIMIT ?", (limit,)
            )
        ]
        return {"records": records, "mode": "LOCAL_ARCHIVE"}, 0


def main() -> int:
    if sys.argv[1:2] == ["recorders"]:
        from .provisioning import main as configure_recorders

        return configure_recorders()
    if sys.argv[1:2] in (["service"], ["bench"]):
        helper = PROCESS.root / "maintenance-tools/edge_setup.py"
        if not helper.is_file():
            print("Use a verified offline installation kit", file=sys.stderr)
            return 2
        os.execv(
            sys.executable,
            [
                sys.executable,
                "-I",
                "-B",
                str(helper),
                *sys.argv[1:],
                "--prefix",
                str(PROCESS.root.parent.parent),
            ],
        )
    if sys.argv[1:2] == ["update"]:
        helper = PROCESS.root / "maintenance-tools/edge_update.py"
        if not helper.is_file():
            print(
                "Use the offline bundle scripts/edge_update.py for standalone wheels",
                file=sys.stderr,
            )
            return 2
        os.execv(sys.executable, [sys.executable, "-I", "-B", str(helper), *sys.argv[2:]])
    parser = argparse.ArgumentParser(prog="ofn-edge", formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument(
        "--build-info",
        action="version",
        version=json.dumps(PROCESS.observe("UNKNOWN", None), separators=(",", ":")),
    )
    parser.add_argument("--version", action="version", version=package_version())
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("action", choices=("validate", "run", "check-store", "export"))
    parser.add_argument("--samples", type=int)
    parser.add_argument("--limit", type=int, default=40)
    args = parser.parse_args()
    if args.samples is not None and args.samples < 1 or not 1 <= args.limit <= 1000:
        parser.error("invalid sample or export limit")
    try:
        os.umask(0o077)
        config = load(args.config)
        if args.action == "validate":
            print(
                json.dumps(
                    {
                        "state": "VALID",
                        "version": 1,
                        "node": config.node_id,
                        "profile": config.profile,
                    }
                )
            )
            return 0
        if args.action in ("check-store", "export"):
            private_directory(config.state)
            if not (config.state / "edge.db").exists():
                raise ConfigurationError(
                    "Database not initialized. Run the approved first sample before check-store."
                )
            try:
                output, code = inspection(config.state / "edge.db", args.action, args.limit)
            except sqlite3.Error as exc:
                if getattr(exc, "sqlite_errorcode", 0) in (
                    sqlite3.SQLITE_BUSY,
                    sqlite3.SQLITE_LOCKED,
                ):
                    raise ConfigurationError("Database busy") from exc
                raise ConfigurationError(f"Database integrity or read failure: {exc}") from exc
            print(json.dumps(output))
            return code
        if config.profile not in STATIONS | {"robot-edge"}:
            raise ConfigurationError("Use Compose for the cloud or simulation runtime")
        token = None
        if config.port and config.token:
            if config.token.stat().st_mode & 0o077:
                raise ConfigurationError("Diagnostics token must be private to its owner (0600)")
            with config.token.open("rb") as stream:
                token = stream.read(257).strip()
            if not 16 <= len(token) <= 256 or any(byte < 33 or byte > 126 for byte in token):
                raise ConfigurationError("Diagnostics token must be 16..256 printable characters")
        private_directory(config.state, create=True)
        runtime = Runtime(config, signal_stop())
        runtime.configuration_digest = config_digest(args.config)
        server, thread = (
            serve(runtime, config.listen, config.port, token) if token else (None, None)
        )
        try:
            runtime.run(args.samples)
        finally:
            if server and thread:
                server.shutdown()
                thread.join()
                server.server_close()
        print(json.dumps(runtime.view))
        return 0
    except (OSError, sqlite3.Error, ValueError) as exc:
        print(f"ofn-edge: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

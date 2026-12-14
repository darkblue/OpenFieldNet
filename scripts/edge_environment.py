"""Readiness checks for the configured environment, independent of isolated smoke."""

import os
import shutil
import socket
import sqlite3
import sys
import tempfile
import tomllib
from contextlib import closing
from pathlib import Path

if not (Path(__file__).parent / "storage_guard.py").exists():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages/edge/src/ofn_edge"))
from storage_guard import private_directory


def database_busy(path):
    if not path.exists():
        return False
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            if proc.stat().st_uid != os.getuid():
                continue
            for fd in (proc / "fd").iterdir():
                try:
                    if fd.samefile(path):
                        return True
                except OSError:
                    continue
        except OSError:
            continue
    return False


def inspect_state(config, prefix=None, *, create=False, idle=True, repair=False, probe=False):
    data = tomllib.loads(config.read_text())
    storage = data["storage"]
    state = config.absolute().parent / storage["directory"]
    if prefix and (state == prefix or state.is_relative_to(prefix / "maintenance")):
        raise ValueError("storage overlaps installation")
    db = state / "edge.db"
    if repair and (state.resolve() != state or (state / ".ofn-instance").is_symlink()):
        raise ValueError("unsafe repair target")
    if (
        repair
        and prefix
        and (state / ".ofn-instance").exists()
        and (state / ".ofn-instance").read_text() != str(prefix)
    ):
        raise ValueError("Wrong installation binding")
    if repair and database_busy(db):
        raise ValueError("database busy")
    private_directory(state, create=create, repair=repair)
    binding = state / ".ofn-instance"
    if prefix and binding.exists() and binding.read_text() != str(prefix):
        raise ValueError("Storage already assigned to another installation")
    free = shutil.disk_usage(state).free
    if free < storage.get("min_free_bytes", 0):
        raise ValueError(f"Insufficient storage space at {state}: {free} bytes free")
    if idle:
        if database_busy(db):
            raise ValueError("database busy")
        for key in ("serial", "camera", "gnss_replay"):
            value = data.get("hardware", {}).get(key)
            if value and not os.access(config.parent / value, os.R_OK):
                raise ValueError(f"Cannot read configured {key}")
        diag = data.get("diagnostics", {})
        if diag.get("port"):
            token = config.parent / diag["token_file"]
            if (
                token.is_symlink()
                or not token.is_file()
                or token.stat().st_uid != os.getuid()
                or token.stat().st_mode & 0o077
                or not 16 <= token.stat().st_size <= 257
            ):
                raise ValueError("Invalid diagnostics token permissions or size")
            raw = token.read_bytes().strip()
            if not 16 <= len(raw) <= 256 or not all(33 <= b <= 126 for b in raw):
                raise ValueError("Invalid diagnostics token permissions or size")
            with socket.socket() as sock:
                sock.bind((diag.get("listen", "127.0.0.1"), diag["port"]))
    if probe:
        # Check the actual filesystem without touching any production DB or log.
        with (
            tempfile.TemporaryDirectory(dir=state, prefix=".ofn-probe-") as scratch,
            closing(sqlite3.connect(Path(scratch) / "test.db")) as test,
        ):
            if test.execute("PRAGMA journal_mode=WAL").fetchone() != ("wal",):
                raise ValueError("WAL unavailable on runtime filesystem")
            with test:
                test.execute("CREATE TABLE sample(v)")
                test.execute("INSERT INTO sample VALUES (1)")
            if test.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise ValueError("SQLite filesystem probe failed")
    return {
        "probe": "TEMP_WAL_PASS" if probe else "NOT_RUN",
        "path": str(state),
        "mode": "0700",
        "owner": os.getuid(),
        "free_bytes": free,
        "database": db.exists(),
        "wal": (state / "edge.db-wal").exists(),
        "log": str(state / "runtime.log"),
    }

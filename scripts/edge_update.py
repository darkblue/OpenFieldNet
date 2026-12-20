"""Operator-driven maintenance of one private, offline user installation."""

import argparse
import fcntl
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import tomllib
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import edge_install as installer
from edge_channel import ARCH, BASE, BUDGET, MAX, catalogue, download, extract, require, version
from edge_environment import inspect_state
from edge_layout import bound_state, companion, defaults, unit_dir


def utc():
    return datetime.now(UTC).isoformat()


def running(prefix):
    """Use immutable shebang paths only. Never infer the process version from current."""
    found = []
    for cmd in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            if cmd.stat().st_uid != os.getuid():
                continue
            with cmd.open("rb") as stream:
                args = stream.read(8192).split(b"\0")
            exe = Path(os.fsdecode(args[0]))
            if (
                exe.parent.parent.parent != prefix / "releases"
                or b"run" not in args
                or not any(os.path.basename(arg) == b"ofn-edge" for arg in args[:3])
            ):
                continue
            receipt = json.loads((exe.parent.parent / installer.RECEIPT).read_bytes())
            found.append(
                {
                    "pid": int(cmd.parent.name),
                    "package": receipt["package"],
                    "basis": "PROCESS_LAUNCHER_RECEIPT",
                }
            )
        except (OSError, ValueError, KeyError):
            continue
    return found


def protected(prefix, allow_runtime=False):
    if (
        os.path.lexists(prefix / "maintenance/bench-active.json")
        or (prefix / "PROTECTED").exists()
        or (prefix / "PROTECTED").is_symlink()
    ):
        return True
    for f in Path("/proc").glob("[0-9]*/cmdline"):
        if f.parent.name == str(os.getpid()):
            continue
        try:
            if f.stat().st_uid != os.getuid():
                continue
            with f.open("rb") as stream:
                args = stream.read(8192).split(b"\0")
        except OSError:
            continue
        names = {os.path.basename(x) for x in args[:3]}
        if any(
            name.startswith((b"ofn-gnss", b"ofn-crsf", b"ofn-mavlink", b"ofn-remoteid"))
            for name in names
        ) and any(
            op in args for op in (b"record", b"self-test", b"recover", b"benchmark", b"import")
        ):
            return True
        if names & {
            b"edge_pi_bench.py",
            b"ground_recorder.py",
            b"ffmpeg",
            b"gst-launch-1.0",
            b"phase75_bench.py",
        }:
            return True
        if (
            not allow_runtime
            and any(x.startswith(os.fsencode(prefix) + b"/") for x in args[:3])
            and (b"run" in args or b"ofn_mavlink.station" in args)
        ):
            return True
    return False


def check_schema(src):
    require(src.execute("PRAGMA user_version").fetchone() == (0,), "unsupported database schema")
    for name in ("events", "observations"):
        cols = [x[1] for x in src.execute(f"PRAGMA table_info({name})")]
        require(
            (not cols and name == "observations")
            or cols == ["id", "payload", "confirmed"]
            or (name == "events" and cols == ["id", "payload", "confirmed", "stored_at", "route"]),
            "unsafe journal schema",
        )


def validate_unit(unit, prefix, config):
    require(
        unit.parent == unit_dir()
        and unit.name.startswith("ofn")
        and unit.suffix == ".service"
        and not unit.is_symlink(),
        "invalid user unit",
    )
    cmd = f"ExecStart={prefix}/current/bin/ofn-edge --config {config} run"
    require(
        [
            line
            for line in unit.read_text().replace("%h", str(Path.home())).splitlines()
            if line.strip().startswith("ExecStart")
        ]
        == [f"ExecStartPre={prefix}/current/bin/ofn-edge --config {config} validate", cmd],
        "unit binding mismatch",
    )


def backup(db, dest):
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=1)) as src:
        deadline = time.monotonic() + 60

        def progress(*_):
            require(time.monotonic() < deadline, "database backup timeout")

        check_schema(src)
        with closing(sqlite3.connect(dest)) as dst:
            src.backup(dst, pages=128, progress=progress)
            require(
                dst.execute("PRAGMA integrity_check").fetchall() == [("ok",)],
                "database integrity failure",
            )


def precheck(prefix, config, folder, unit):
    require(config and config.is_file(), "supply --config")
    require(not protected(prefix), "active service or protected workload")
    require(os.access(prefix, os.W_OK | os.X_OK), "prefix not writable")
    old = installer.linked(prefix, "current")
    if old:
        installer.check(old, config)
    if not unit and old:
        for f in (unit_dir()).glob("*.service"):
            if (
                f.is_file()
                and f.stat().st_size < 65536
                and str(prefix / "current/bin/ofn-edge")
                in f.read_text(errors="replace").replace("%h", str(Path.home()))
            ):
                raise ValueError("supply bound --unit for service installation")
    data = tomllib.loads(config.read_text())
    require(data.get("version") == 1, "configuration schema incompatible")
    state = Path(inspect_state(config, prefix, create=True)["path"])
    require(not state.is_relative_to(prefix / "releases"), "data under release tree")
    require(not state.exists() or os.access(state, os.W_OK | os.X_OK), "storage not writable")
    db = state / "edge.db"
    require(
        shutil.disk_usage(prefix).free
        > BUDGET + sum(p.stat().st_size for p in state.glob("edge.db*")),
        "insufficient backup space",
    )
    folder.mkdir()
    shutil.copyfile(config, folder / "config.toml")
    if old:
        shutil.copyfile(old / installer.RECEIPT, folder / installer.RECEIPT)
    if unit:
        validate_unit(unit, prefix, config)
        active = subprocess.check_output(
            ["systemctl", "--user", "show", unit.name, "-p", "ActiveState", "--value"],
            timeout=5,
            text=True,
        ).strip()
        require(active == "inactive", "service must be inactive")
        shutil.copyfile(unit, folder / "service")
    if db.exists():
        require(db.is_file() and not db.is_symlink(), "unsafe database path")
        backup(db, folder / "edge.db")
    return data["node"]["id"]


def health(root, config):
    installer.check(root, config)
    program = root / "bin/ofn-edge"
    doc = json.loads((root / installer.RECEIPT).read_bytes())
    require(
        subprocess.check_output([program, "--version"], text=True, timeout=10).strip()
        == doc["package"]["version"],
        "unexpected runtime",
    )
    subprocess.run(
        [root / "bin/python", "-I", "-m", "pip", "check"],
        check=True,
        timeout=25,
        capture_output=True,
    )
    with tempfile.TemporaryDirectory(dir=root.parent.parent) as tmp:
        path = Path(tmp) / "probe.toml"
        path.write_text(
            'version=1\n[node]\nid="update-probe"\nprofile="robot-edge"\n[storage]\ndirectory="probe"\n[hardware]\nprovider="mock"\n[diagnostics]\nport=0\n'
        )
        view = json.loads(
            subprocess.check_output(
                [program, "--config", path, "run", "--samples", "2"], timeout=25
            )
        )
        require(
            view["source"] == "MOCK"
            and view["events_written"] > 0
            and view["resources"]["disk_free_bytes"] > 0,
            "isolated record check failed",
        )
        # Probe the installed HTTP handler with an ephemeral loopback port.
        probe = """
import json,secrets,sys,urllib.request
from types import SimpleNamespace
from ofn_edge.diagnostics import serve
key=secrets.token_hex()
server,thread=serve(SimpleNamespace(view=json.load(sys.stdin)),"127.0.0.1",0,key.encode())
try:
    req=urllib.request.Request(f"http://127.0.0.1:{server.server_port}/v1/state",headers={"Authorization":"Bearer "+key})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=3) as response:
        if json.load(response)["node_id"]!="update-probe":
            raise RuntimeError("local diagnostics mismatch")
finally:
    server.shutdown()
    server.server_close()
"""
        subprocess.run(
            [root / "bin/python", "-I", "-c", probe],
            input=json.dumps(view).encode(),
            check=True,
            capture_output=True,
            timeout=10,
        )
        if version(doc["package"]["version"]) >= (0, 7, 7):
            require(view["inventory"]["verification"] == "MATCH", "running identity mismatch")
        check = json.loads(
            subprocess.check_output([program, "--config", path, "check-store"], timeout=10)
        )
        require(check["sqlite_check"] == ["ok"], "isolated SQLite check failed")


def transaction(prefix, config, unit, doc, folder, features, log, tx):
    old = installer.linked(prefix, "current")
    previous = installer.linked(prefix, "previous")
    current = installer.describe(prefix, "current")
    require(current["state"] in ("VERIFIED", "NOT_INSTALLED"), "current receipt not verified")
    rollback = doc is None
    if rollback:
        require(
            old and previous and installer.describe(prefix, "previous")["state"] == "VERIFIED",
            "no verified rollback",
        )
        installer.check(previous, config)
    log("PRECHECK")
    saved = prefix / "maintenance" / tx
    node = precheck(prefix, config, saved, unit)
    require(
        not protected(prefix) and config.read_bytes() == (saved / "config.toml").read_bytes(),
        "precheck changed",
    )
    log(
        "ROLLING_BACK" if rollback else "INSTALLING",
        device=node,
        configuration_sha256=installer.digest_file(config),
    )
    try:
        if rollback:
            installer.select(prefix, "current", previous)
            installer.select(prefix, "previous", old)
        else:
            name = doc["core_wheel"]
            installer.install(prefix, folder / name, doc["files"][name], config, folder, features)
        log("HEALTH_CHECK")
        require(
            installer.describe(prefix, "current")["state"] == "VERIFIED",
            "installation verification failed",
        )
        health(installer.linked(prefix, "current"), config)
        layout = prefix / "maintenance/layout.json"
        bindings = json.loads(layout.read_text()) if layout.is_file() else {}
        for protocol in ("gnss", "crsf", "mavlink", "remoteid"):
            if protocol not in bindings:
                continue
            recorder = prefix / f"current/bin/ofn-{protocol}"
            if recorder.is_file():
                subprocess.run([recorder, "validate"], check=True, timeout=15, capture_output=True)
            else:
                raise ValueError(f"target does not support configured {protocol.upper()} service")
        info = inspect_state(config, prefix, probe=True)
        marker = Path(info["path"]) / ".ofn-instance"
        if not marker.exists():
            with marker.open("x") as f:
                f.write(str(prefix))
        log(
            "ENVIRONMENT_READY",
            storage=info,
            installation="INSTALLATION_COMPLETED",
            environment="ENVIRONMENT_READY",
            runtime_smoke="NOT_RUN",
            sqlite="NOT_RUN",
            service="SERVICE_PENDING",
        )
    except Exception:  # noqa: BLE001 - restore links on every activation failure
        log(
            "FAILED",
            reason="activation or health failure",
            environment="UNKNOWN",
            installation="FAILED",
        )
        if not old:
            if installer.linked(prefix, "current"):
                (prefix / "current").unlink()
            raise ValueError("first install failed, no prior release") from None
        log("ROLLING_BACK")
        try:
            installer.select(prefix, "current", old)
            if previous:
                installer.select(prefix, "previous", previous)
            elif (prefix / "previous").is_symlink():
                (prefix / "previous").unlink()
            health(old, config)
        except Exception:  # noqa: BLE001 - restore links on every activation failure
            raise ValueError("rollback validation failed, manual recovery required") from None
        log("ROLLED_BACK", reason="target failed; prior version verified")
        return 2
    log(
        "ROLLED_BACK" if rollback else "COMPLETED",
        health="ISOLATED_PASS",
        service="SERVICE_PENDING",
    )
    return 0


def policy(path):
    settings = {
        "channel": "candidate",
        "auto_check": False,
        "auto_download": False,
        "auto_install": False,
        "require_signature": True,
        "allow_downgrade": False,
    }
    if path.is_file():
        raw = tomllib.loads(path.read_text())["update"]
        require(
            raw.keys() <= settings.keys()
            and all(type(v) is type(settings[k]) for k, v in raw.items()),
            "invalid update policy",
        )
        settings.update(raw)
    require(
        settings["channel"] in ("stable", "candidate", "development")
        and not settings["auto_install"],
        "unsupported channel or auto install",
    )
    return settings


def unfinished(last):
    return last.get("state", "IDLE") not in {
        "IDLE",
        "BLOCKED",
        "ROLLED_BACK",
        "COMPLETED",
        "UPDATE_AVAILABLE",
        "WAITING_APPROVAL",
        "STAGED",
    }


def run(a, prefix, db):
    op = a.action
    last = db.execute("SELECT record FROM history ORDER BY rowid DESC LIMIT 1").fetchone()
    last = json.loads(last[0]) if last else {}
    interrupted = unfinished(last)
    if op == "history":
        print(
            json.dumps(
                [
                    json.loads(row[0])
                    for row in db.execute(
                        "SELECT record FROM history ORDER BY rowid DESC LIMIT 500"
                    )
                ]
            )
        )
        return 0
    cfg = policy(prefix / "update.toml")
    channel = cfg["channel"]
    current = installer.describe(prefix, "current")
    processes = running(prefix)
    restart = (
        any(proc["package"] != current.get("package") for proc in processes) if processes else None
    )
    if op == "status":
        print(
            json.dumps(
                {
                    "current": current,
                    "previous": installer.describe(prefix, "previous"),
                    "policy": cfg,
                    "protected": protected(prefix),
                    "architecture": ARCH,
                    "python": platform.python_version(),
                    "free_bytes": shutil.disk_usage(prefix).free,
                    "last": last,
                    "interrupted": interrupted,
                    "os": platform.system() + " " + platform.release(),
                    "observed_at": utc(),
                    "running": processes or "UNKNOWN",
                    "restart_required": restart,
                }
            )
        )
        return 0
    if interrupted or last.get("recovery_required"):
        require(
            op == "ack-recovery"
            and a.approve == last["transaction"]
            and current["state"] == "VERIFIED",
            "interrupted transaction; inspect status and recover manually",
        )
    if op == "auto":
        if not cfg["auto_check"]:
            return 0
        op = "download" if cfg["auto_download"] else "check"
    tx = str(uuid4())
    old = current.get("package", {})
    event = {
        "transaction": tx,
        "started": utc(),
        "action": op,
        "channel": channel,
        "device": None,
        "from_build": old.get("build_id"),
        "from_version": old.get("version"),
        "approved": False,
        "restart_required": restart,
        "features": current.get("features"),
        "from_manifest": old.get("manifest_sha256"),
    }

    if a.config:
        event["device"] = tomllib.loads(a.config.read_text())["node"]["id"]

    def log(state, **fields):
        event.update(fields, state=state, at=utc())
        if state in ("COMPLETED", "ROLLED_BACK", "BLOCKED"):
            event["ended"] = event["at"]
        with db:
            db.execute("INSERT INTO history VALUES (?)", (json.dumps(event),))
        print(json.dumps(event), flush=True)

    try:
        if op == "ack-recovery":
            require(
                (interrupted or last.get("recovery_required")) and a.config,
                "no pending recovery or missing config",
            )
            require(not protected(prefix), "protected workload")
            inspect_state(a.config, prefix)
            health(installer.linked(prefix, "current"), a.config)
            log("COMPLETED", ack=last["transaction"])
            return 0
        log(
            "CHECKING",
            protected=protected(prefix),
            free_bytes=shutil.disk_usage(prefix).free,
            architecture=ARCH,
            python=platform.python_version(),
        )
        if op == "rollback":
            target = installer.describe(prefix, "previous").get("package", {})
            require(
                a.approve and a.approve == target.get("manifest_sha256"),
                "approve previous manifest SHA-256",
            )
            event.update(approved=True, target=target["version"], build_id=target["build_id"])
            return transaction(prefix, a.config, a.unit, None, None, None, log, tx)
        cache = prefix / "maintenance" / "cache"
        cache.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            work = Path(tmp)
            index = a.index
            if not index:
                require(channel == "stable", "candidate requires --index")
                index = work / "release-index.json"
                download(BASE + "latest/download/release-index.json", index, 65536)
                download(BASE + "latest/download/release-index.sig", index.with_suffix(".sig"), 64)
            doc, row, trust = catalogue(
                index,
                channel,
                prefix / "publisher.pem",
                None
                if cfg["require_signature"]
                and not (
                    a.allow_unsigned_candidate
                    and a.index
                    and channel == "candidate"
                    and not (prefix / "update.toml").exists()
                    and not (prefix / "update.toml").is_symlink()
                )
                else a.unsigned_index,
            )
            if op == "check":
                event["eligible"] = not event["protected"] and event["free_bytes"] > BUDGET
            direction = (
                "FIRST"
                if not old
                else "DOWNGRADE"
                if version(doc["version"]) < version(old["version"])
                else "UPGRADE"
                if version(doc["version"]) > version(old["version"])
                else "REBUILD"
            )
            event.update(
                target=doc["version"],
                build_id=doc["build_id"],
                commit=doc["commit"],
                signature=trust,
                manifest=row["manifest_sha256"],
                direction=direction,
            )
            require(
                sys.version_info[:2] == (3, 12)
                and current["state"] in ("VERIFIED", "NOT_INSTALLED"),
                "environment or receipt incompatible",
            )
            if direction == "DOWNGRADE":
                require(cfg["allow_downgrade"] and trust == "VERIFIED", "downgrade denied")
            same = old.get("manifest_sha256") == row["manifest_sha256"]
            log("COMPLETED" if same else "UPDATE_AVAILABLE", same_build=same)
            if op == "check":
                return 0
            archive = index.parent / row["file"] if a.index else cache / row["sha256"]
            if not a.index and op == "download":
                require(
                    sum(x.stat().st_size for x in cache.iterdir() if x.is_file() and x != archive)
                    + row["bytes"]
                    <= MAX,
                    "cache full",
                )
                log("DOWNLOADING")
                download(
                    BASE + "download/" + doc["tag"] + "/" + row["file"],
                    archive,
                    row["bytes"],
                    row["sha256"],
                )
            log("VERIFYING")
            require(shutil.disk_usage(prefix).free > BUDGET, "insufficient extraction space")
            require(
                archive.is_file()
                and not archive.is_symlink()
                and archive.stat().st_size == row["bytes"],
                "missing or incomplete asset",
            )
            copy = work / "verified.zip"
            with archive.open("rb") as src, copy.open("xb") as dst:
                for _ in range(1 + MAX // 262144):
                    block = src.read(262144)
                    if not block:
                        break
                    dst.write(block)
            folder = work / "bundle"
            folder.mkdir()
            manifest = extract(copy, folder, doc, row)
            log("STAGED")
            if op != "install" or same:
                return 0
            log("WAITING_APPROVAL")
            require(a.approve == row["manifest_sha256"], "approve exact target manifest SHA-256")
            event["approved"] = True
            return transaction(
                prefix,
                a.config,
                a.unit,
                manifest,
                folder,
                current.get("features", a.features),
                log,
                tx,
            )
    except Exception as exc:  # noqa: BLE001 - fail closed at the CLI boundary
        reason = str(exc) if type(exc) is ValueError else type(exc).__name__
        log(
            "BLOCKED",
            reason=reason[:600],
            recovery_required=event.get("state")
            in ("ROLLING_BACK", "FAILED", "HEALTH_CHECK", "INSTALLING"),
        )
        return 2


def main():
    if sys.argv[1:2] in (["inspect-legacy"], ["migrate-legacy"], ["service"]):
        import edge_setup

        if Path(__file__).parent.name == "maintenance-tools":
            if sys.argv[1] == "migrate-legacy" and "--legacy-prefix" not in sys.argv:
                sys.argv.extend(["--legacy-prefix", str(Path(__file__).resolve().parents[3])])
            elif sys.argv[1] != "migrate-legacy" and "--prefix" not in sys.argv:
                sys.argv.extend(["--prefix", str(Path(__file__).resolve().parents[3])])
        return edge_setup.main()
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=[
            "check",
            "auto",
            "status",
            "history",
            "download",
            "verify",
            "install",
            "rollback",
            "ack-recovery",
        ],
    )
    parser.add_argument(
        "--prefix",
        type=Path,
        default=Path(__file__).resolve().parents[3]
        if Path(__file__).parent.name == "maintenance-tools"
        else defaults()[0],
    )
    for arg in ("index", "unit", "config"):
        parser.add_argument("--" + arg, type=Path)
    parser.add_argument("--approve")
    parser.add_argument("--unsigned-index")
    parser.add_argument(
        "--allow-unsigned-candidate",
        action="store_true",
        help="one pinned offline candidate only, cannot override an existing policy",
    )
    parser.add_argument("--features", choices=["core", "station", "zenoh"], default="core")
    a = parser.parse_args()
    prefix = a.prefix.resolve()
    os.umask(0o077)
    path = prefix / "maintenance"
    try:
        path.mkdir(parents=True, exist_ok=True)
        require(
            not path.is_symlink() and not (prefix / "releases").is_symlink(),
            "unsafe installation path",
        )
        (prefix / "releases").mkdir(exist_ok=True)
        with (
            (prefix / ".install.lock").open("a") as lock,
            closing(sqlite3.connect(path / "transactions.sqlite")) as db,
        ):
            if a.action not in ("history", "status"):
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            db.execute("CREATE TABLE IF NOT EXISTS history(record TEXT NOT NULL)")
            binding = path / "layout.json"
            if binding.exists() and a.action not in ("history", "status"):
                record = json.loads(binding.read_text())
                config = Path(record["config"])
                require(not a.config or a.config.absolute() == config, "conflicting config")
                a.config = config
                bound_state(config, record)
                unit = Path(record["unit"])
                require(not a.unit or a.unit == unit, "conflicting unit")
                if unit.exists():
                    a.unit = unit
                for protocol in ("gnss", "crsf", "mavlink", "remoteid"):
                    if protocol not in record:
                        continue
                    g = record[protocol]
                    if a.action in ("install", "rollback", "apply"):
                        service = Path(g["unit"])
                        require(
                            companion(prefix, service), f"unrecognized {protocol.upper()} service"
                        )
                        fields = subprocess.check_output(
                            [
                                "systemctl",
                                "--user",
                                "show",
                                service.name,
                                "-p",
                                "ActiveState,DropInPaths,FragmentPath,NeedDaemonReload",
                            ],
                            text=True,
                            timeout=6,
                        ).splitlines()
                        require(
                            {
                                "ActiveState=inactive",
                                "DropInPaths=",
                                "NeedDaemonReload=no",
                                f"FragmentPath={service}",
                            }
                            <= set(fields),
                            "verify GNSS unit and stop it in an approved window",
                        )
                    require(
                        str(
                            Path(
                                tomllib.loads(Path(g["config"]).read_text())["storage"]["directory"]
                            ).expanduser()
                        )
                        == g["state"],
                        f"{protocol.upper()} state directory changed",
                    )
            return run(a, prefix, db)
    except Exception as exc:  # noqa: BLE001 - fail closed at the CLI boundary
        print(
            json.dumps(
                {
                    "state": "BLOCKED",
                    "reason": str(exc) if type(exc) is ValueError else type(exc).__name__,
                }
            )
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

"""Local Linux deployment entry point. All changes require explicit operator approval."""

import argparse
import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import tomllib
from contextlib import closing
from importlib.metadata import distributions
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import edge_install as installer
import edge_pi_config as profiles
import edge_update as update
from edge_channel import ARCH, catalogue, extract, require
from edge_environment import inspect_state, private_directory

BASE = Path(__file__).resolve().parents[1]
PRESETS = {
    "pi4-mobile": ("standard", "vehicle-station"),
    "pi4-fixed": ("standard", "fixed-station"),
    "pi3-observer": ("lite", "fixed-station"),
}


def legacy(prefix, config):
    # Receipt-less environments are inspected as data. Never execute their Python.
    result = {
        "prefix": str(prefix),
        "protected": update.protected(prefix),
        "running": update.running(prefix) or "UNKNOWN",
        "config": str(config),
        "units": [str(p) for p in units(prefix)],
    }
    for name in ("current", "previous"):
        try:
            root = installer.linked(prefix, name)
            if not root:
                result[name] = {"state": "NOT_INSTALLED"}
            elif (root / installer.RECEIPT).exists():
                result[name] = installer.describe(prefix, name)
            else:
                packages = {
                    d.name: d.version
                    for d in distributions(path=list(root.glob("lib/python*/site-packages")))
                }
                v = packages.get("ofn-edge")
                venv = (
                    (root / "pyvenv.cfg").is_file()
                    and (root / "bin/python").is_file()
                    and (root / "bin/ofn-edge").is_file()
                )
                result[name] = {
                    "path": str(root),
                    "state": "LEGACY_IDENTIFIED" if v and venv else "LEGACY_UNVERIFIED",
                    "version": v,
                    "dependencies": packages,
                    "venv": venv,
                    "marker": True,
                }
        except (ValueError, KeyError, OSError, subprocess.SubprocessError):
            result[name] = {"state": "INTEGRITY_FAILURE"}
    if config.is_file():
        data = tomllib.loads(config.read_text())
        db = config.parent / data["storage"]["directory"] / "edge.db"
        result["database"] = str(db)
        result["schema"] = "NOT_INITIALIZED"
        if db.exists():
            require(db.resolve() == db and db.is_file(), "unsafe database path")
            try:
                with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=1)) as src:
                    update.check_schema(src)
                    result["schema"] = "COMPATIBLE"
            except (sqlite3.Error, ValueError):
                result["schema"] = "INCOMPATIBLE"
    return result


def units(prefix):
    return [
        f
        for f in (Path.home() / ".config/systemd/user").glob("*.service")
        if f.is_file()
        and f.stat().st_size < 65536
        and str(prefix) + "/" in f.read_text(errors="replace").replace("%h", str(Path.home()))
    ]


def service_info(ctl, unit):
    fields = subprocess.check_output(
        [
            *ctl,
            "show",
            unit.name,
            "-p",
            "ActiveState,MainPID,FragmentPath,DropInPaths,UnitFileState",
        ],
        text=True,
        timeout=8,
    )
    values = dict(line.split("=", 1) for line in fields.splitlines() if "=" in line)
    require(
        values.get("FragmentPath") == str(unit) and not values.get("DropInPaths"),
        "unexpected unit source or overrides",
    )
    return values


def service(a, p, c):
    unit = a.unit
    verb = a.verb
    require(
        unit.parent == Path.home() / ".config/systemd/user"
        and re.fullmatch(r"ofn[a-zA-Z0-9_.-]*\.service", unit.name)
        and not unit.is_symlink(),
        "unsafe unit",
    )
    require(re.fullmatch(r"[/a-zA-Z0-9._+-]+", str(p) + str(c)), "unsupported systemd path")
    ctl = ["systemctl", "--user"]
    if verb not in ("status", "logs", "validate"):
        require(a.approve == unit.name, "approve the exact unit name")
        require(not (p / "PROTECTED").exists(), "protected installation")
    if verb == "install":
        require(not units(p) and not unit.exists(), "service conflict")
        require(not update.protected(p), "protected workload")
        existing = subprocess.check_output(
            [*ctl, "show", unit.name, "-p", "LoadState", "--value"], text=True, timeout=8
        )
        require(existing.strip() == "not-found", "unit name already registered")
        require(
            installer.describe(p, "current")["state"] == "VERIFIED", "verified install required"
        )
        installer.check(installer.linked(p, "current"), c)
        inspect_state(c, p)
        template = (BASE / "deployments/systemd/ofn-edge.service").read_text()
        text = template.replace("%h/.local/share/openfieldnet-edge", str(p)).replace(
            "%h/.config/openfieldnet/edge.toml", str(c)
        )
        unit.parent.mkdir(exist_ok=True, parents=True)
        with unit.open("x") as f:
            f.write(text)
        subprocess.run([*ctl, "daemon-reload"], check=True, timeout=10)
    update.validate_unit(unit, p, c)
    service_info(ctl, unit)
    if verb == "logs":
        return subprocess.call(["journalctl", "--user", "-u", unit.name, "-n", "60", "--no-pager"])
    if verb in ("start", "restart", "stop", "enable"):
        require(
            not update.protected(p, allow_runtime=verb in ("restart", "stop")), "protected workload"
        )
        if verb == "start":
            inspect_state(c, p)
        subprocess.run([*ctl, verb, unit.name], check=True, timeout=35)
    values = service_info(ctl, unit)
    linger = subprocess.run(
        ["loginctl", "show-user", str(os.getuid()), "-p", "Linger", "--value"],
        capture_output=True,
        check=False,
        text=True,
        timeout=8,
    ).stdout.strip()
    running = next((r for r in update.running(p) if str(r["pid"]) == values.get("MainPID")), None)
    state = "SERVICE_PENDING"
    if values.get("ActiveState") == "active":
        state = (
            "UNKNOWN"
            if not running
            else "SERVICE_RUNNING"
            if running["package"] == installer.describe(p, "current").get("package")
            else "RESTART_REQUIRED"
        )
    print(
        json.dumps(
            {
                "service": state,
                "health": "UNKNOWN",
                "unit": values,
                "running": running,
                "linger": linger or "UNKNOWN",
            }
        )
    )
    return 0


def smoke(p, c):
    exe = p / "current/bin/ofn-edge"
    require(not update.protected(p), "protected workload")
    info = inspect_state(c, p)
    state = Path(info["path"])
    require(
        not any(f.name != ".ofn-instance" for f in state.iterdir()), "smoke requires empty state"
    )
    for args in (["run", "--samples", "5"], ["check-store"]):
        subprocess.run(
            [exe, "--config", c, *args], check=True, timeout=180, stdout=subprocess.DEVNULL
        )
    with closing(sqlite3.connect((state / "edge.db").as_uri() + "?mode=ro", uri=True)) as db:
        require(
            db.execute("SELECT count(*) FROM events").fetchone()[0] > 0, "no durable observations"
        )
    return "RUNTIME_SMOKE_PASSED"


def parser():
    cli = argparse.ArgumentParser(
        description="OpenFieldNet Edge Installer. Supply independent --unsigned-index SHA256 and --approve manifest SHA256 for candidate installs. Bash accepts --python PATH."
    )
    cli.add_argument(
        "action",
        nargs="?",
        default="install",
        choices=[
            "install",
            "upgrade",
            "status",
            "verify",
            "inspect-legacy",
            "migrate-legacy",
            "rollback",
            "repair",
            "bench",
            "service",
        ],
    )
    cli.add_argument(
        "verb",
        nargs="?",
        choices=["install", "status", "logs", "validate", "start", "stop", "restart", "enable"],
    )
    for key in (
        "prefix",
        "config",
        "state-dir",
        "unit",
        "legacy-prefix",
        "legacy-config",
        "candidate-index",
    ):
        cli.add_argument("--" + key, type=Path)
    cli.add_argument("--node")
    cli.add_argument("--reference", choices=("3B", "4B"))
    cli.add_argument("--level", choices=(3, 4), type=int)
    cli.add_argument("--output", type=Path)
    cli.add_argument("--preset", choices=["standard", "lite", "extended"])
    cli.add_argument("--role", choices=profiles.ROLES)
    cli.add_argument("--features", choices=["core", "station", "zenoh"], default="core")
    for key in ("dry-run", "preflight-only", "json", "copy-db", "smoke"):
        cli.add_argument("--" + key, action="store_true")
    cli.add_argument("--approve")
    cli.add_argument("--unsigned-index")
    return cli


def host():
    model = Path("/proc/device-tree/model")
    return {
        "architecture": ARCH,
        "python": sys.executable,
        "version": platform.python_version(),
        "uv": shutil.which("uv"),
        "hardware": model.read_text().strip("\x00") if model.exists() else "UNKNOWN",
        "os": platform.freedesktop_os_release().get("PRETTY_NAME"),
        "memory": os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE"),
        "free": shutil.disk_usage(Path.home()).free,
        "root": str(BASE),
        "prefixes": [
            str(f.parent)
            for f in (Path.home() / ".local/share").glob("*/current")
            if f.is_symlink()
        ],
        "units": [str(f) for f in (Path.home() / ".config/systemd/user").glob("ofn*.service")],
        "configs": [str(f) for f in (Path.home() / ".config/openfieldnet").glob("*.toml")],
    }


def menu():
    print("OpenFieldNet Edge Installer", json.dumps(host(), indent=2))
    index = BASE / "release-index.json"
    if index.exists():
        print("Package (unverified)", json.loads(index.read_text())["version"])
    choices = [
        "inspect-legacy",
        "install",
        "upgrade",
        "migrate-legacy",
        "verify",
        "status",
        "rollback",
        "exit",
    ]
    for i, item in enumerate(choices, 1):
        print(i, item)
    choice = input("Action: ")
    require(choice in "12345678" and len(choice) == 1, "invalid action")
    op = choices[int(choice) - 1]
    if op == "exit":
        raise SystemExit(0)
    args = [op]
    if op != "verify":
        node = input("1 pi4-mobile / 2 pi4-fixed / 3 pi3-observer / custom node ID: ")
        if node in ("1", "2", "3"):
            node = list(PRESETS)[int(node) - 1]
        args += ["--node", node]
        for option in ["prefix", "config"] + (
            ["legacy-prefix", "legacy-config"] if op == "migrate-legacy" else []
        ):
            value = input(option + " (absolute path, blank for default): ")
            if value:
                args += ["--" + option, value]
        if op in ("install", "migrate-legacy"):
            if node not in PRESETS:
                args += [
                    "--preset",
                    input("lite/standard/extended: "),
                    "--role",
                    input(str(profiles.ROLES) + ": "),
                ]
            args += ["--features", input("core/station/zenoh: ") or "core"]
            if input("Run five samples on new empty state? type YES: ") == "YES":
                args += ["--smoke"]
    if op not in ("status", "inspect-legacy", "rollback"):
        args += ["--unsigned-index", input("UNSIGNED candidate. Enter trusted CI index SHA-256: ")]
    return args


def perform(a, interactive):
    home = Path.home()
    op = a.action
    preview = a.dry_run or a.preflight_only
    if a.node:
        require(re.fullmatch("[a-z0-9][a-z0-9-]{0,62}", a.node), "invalid node")
    name = "ofn79-" + a.node if a.node else "openfieldnet-edge"
    p = (a.prefix or home / ".local/share" / name).absolute()
    c = (a.config or home / ".config/openfieldnet" / (name + ".toml")).absolute()
    state = (a.state_dir or home / ".local/state" / name).absolute()
    require(
        p == p.resolve()
        and c == c.resolve()
        and state == state.resolve()
        and not c.is_relative_to(p / "releases"),
        "unsafe deployment path",
    )
    require(" " not in str(p), "virtualenv prefix cannot contain spaces")
    existing = units(p)
    if not a.unit:
        a.unit = (
            existing[0]
            if len(existing) == 1
            else home / ".config/systemd/user" / (name + ".service")
        )
    if op in ("status", "inspect-legacy"):
        machine = host()
        result = {
            "host": machine,
            "architecture": ARCH,
            "hardware": machine["hardware"],
            "os": machine["os"],
            "observed_at": update.utc(),
            **legacy(p, c),
            "health": "UNKNOWN",
        }
        result["verification"] = result["current"]["state"]
        if c.is_file():
            result["device"] = tomllib.loads(c.read_text())["node"]["id"]
            result["configuration_sha256"] = installer.digest_file(c)
        if c.is_file():
            try:
                result["storage"] = inspect_state(c, p, idle=False)
            except (ValueError, OSError) as exc:
                result["storage"] = {"state": "BLOCKED", "reason": str(exc)}
        db = p / "maintenance/transactions.sqlite"
        if db.is_file():
            with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as history:
                record = history.execute(
                    "SELECT record FROM history ORDER BY rowid DESC LIMIT 1"
                ).fetchone()
                result["last"] = json.loads(record[0]) if record else {}
                result["interrupted"] = update.unfinished(result["last"])
        evidence = p / "maintenance/samples"
        if evidence.is_dir():
            latest = max(evidence.glob("*.json"), default=None)
            if latest:
                last = json.loads(latest.read_text())
                if last["manifest"] == result["current"].get("package", {}).get(
                    "manifest_sha256"
                ) and last["config"] == result.get("configuration_sha256"):
                    result["last_smoke"] = last
        print(json.dumps(result, indent=None if a.json else 2))
        return 0
    if op == "service":
        require(a.verb and not preview, "select service action")
        return service(a, p, c)
    if op == "repair":
        require(
            not preview
            and not update.protected(p)
            and c.is_file()
            and c.stat().st_uid == os.getuid()
            and a.approve == str(c),
            "approve the dedicated config path",
        )
        require(
            not existing
            or all(
                subprocess.check_output(
                    ["systemctl", "--user", "show", x.name, "-p", "ActiveState", "--value"],
                    text=True,
                    timeout=8,
                ).strip()
                == "inactive"
                for x in existing
            ),
            "stop service first",
        )
        print(json.dumps(inspect_state(c, p, repair=True)))
        return 0
    target = None
    args = ["--prefix", str(p), "--config", str(c)]
    if op == "rollback":
        previous = installer.describe(p, "previous")
        require(previous["state"] == "VERIFIED", "no verified rollback target")
        target = previous["package"]["manifest_sha256"]
        print(json.dumps({"rollback": previous["package"]["version"], "approve": target}))
        require(target, "no previous build")
    else:
        index = a.candidate_index or BASE / "release-index.json"
        policy = update.policy(p / "update.toml")
        if (p / "update.toml").exists() and policy["require_signature"]:
            require(index.with_suffix(".sig").is_file(), "existing policy requires signature")
        doc, row, trust = catalogue(index, policy["channel"], p / "publisher.pem", a.unsigned_index)
        with tempfile.TemporaryDirectory() as temp:
            extract(index.parent / row["file"], Path(temp), doc, row)
            if op == "bench":
                require(
                    not preview and a.reference and a.level and a.output,
                    "supply --level, --reference and --output",
                )
                update.validate_unit(a.unit, p, c)
                info = inspect_state(c, p, idle=False)
                current = installer.describe(p, "current")
                require(
                    current["state"] == "VERIFIED"
                    and current["package"]["manifest_sha256"] == row["manifest_sha256"],
                    "bench kit differs from installation",
                )
                return subprocess.call(
                    [
                        sys.executable,
                        "-B",
                        Path(temp) / "scripts/edge_pi_bench.py",
                        "--reference",
                        a.reference,
                        "--level",
                        str(a.level),
                        "--interval",
                        "5" if a.level == 3 else "60",
                        "--unit",
                        "edge=" + a.unit.name,
                        "--storage",
                        info["path"],
                        "--output",
                        a.output,
                        "--config",
                        c,
                        "--program",
                        p / "current/bin/ofn-edge",
                        "--bundle",
                        temp,
                    ]
                )
        target = row["manifest_sha256"]
        args += ["--index", str(index)]
        if trust == "UNSIGNED":
            args += ["--unsigned-index", a.unsigned_index, "--allow-unsigned-candidate"]
        print(
            json.dumps(
                {
                    "package": "PACKAGE_VERIFIED",
                    "signature": trust,
                    "version": doc["version"],
                    "approve": target,
                    "arch": ARCH,
                }
            )
        )
        if op == "verify":
            return 0
    require(not update.protected(p), "protected workload")
    require(len(existing) <= 1 and (not existing or existing == [a.unit]), "conflicting services")
    if existing or a.unit.exists():
        require(op in ("upgrade", "rollback"), "service conflict")
        update.validate_unit(a.unit, p, c)
        args += ["--unit", str(a.unit)]
    current = installer.describe(p, "current")
    source = None
    if op in ("upgrade", "rollback"):
        require(
            current["state"] == "VERIFIED" and not a.smoke,
            "verified installation required, smoke is for fresh state only",
        )
        info = inspect_state(c, p)
        print(json.dumps({"storage": info, "features": current["features"], "config": str(c)}))
        require(not a.node or tomllib.loads(c.read_text())["node"]["id"] == a.node, "node mismatch")
    else:
        require(
            a.node and current["state"] == "NOT_INSTALLED" and not c.exists() and not p.exists(),
            "choose unused prefix and config",
        )
        preset, role = PRESETS.get(a.node, (None, None))
        profile = profiles.profile(a.preset or preset, a.role or role, a.node, state)
        require(
            "releases" not in state.parts
            and not state.is_relative_to(p)
            and not c.is_relative_to(state),
            "use independent state",
        )
        disk = next(parent for parent in [state, *state.parents] if parent.exists())
        require(
            shutil.disk_usage(disk).free >= profile["storage"]["min_free_bytes"],
            "not enough free space",
        )
        if state.exists():
            private_directory(state)
            require(not any(state.iterdir()), "fresh state must be empty")
        plan = {
            "prefix": str(p),
            "config": str(c),
            "state": str(state),
            "profile": profile,
            "features": a.features,
            "unit": str(a.unit),
        }
        if op == "migrate-legacy":
            old = (a.legacy_prefix or home / ".local/share/openfieldnet-edge").absolute()
            cfg = (a.legacy_config or home / ".config/openfieldnet/edge.toml").absolute()
            require(
                old == old.resolve() and cfg.is_file() and cfg.resolve() == cfg,
                "provide original --legacy-config",
            )
            report = legacy(old, cfg)
            source = Path(report["database"])
            require(
                all(
                    not dst.is_relative_to(src)
                    for dst in (p, c, state)
                    for src in (old, source.parent)
                ),
                "legacy overlap",
            )
            plan.update(
                legacy=report,
                backup=str(state / "edge.db") if a.copy_db else "NOT_REQUESTED",
                handover="Stop old service manually before migration. Validate new service before enabling. To recover stop new and manually restart original with original data.",
            )
            print(json.dumps(plan), flush=True)
            require(
                report["current"]["state"] in ("LEGACY_IDENTIFIED", "LEGACY_UNVERIFIED")
                and not report["protected"],
                "legacy unavailable or protected",
            )
            require(report["schema"] != "INCOMPATIBLE", "incompatible database")
            require(not update.protected(old), "protected legacy installation")
            if not preview:
                for old_unit in report["units"]:
                    active = subprocess.check_output(
                        [
                            "systemctl",
                            "--user",
                            "show",
                            Path(old_unit).name,
                            "-p",
                            "ActiveState",
                            "--value",
                        ],
                        text=True,
                        timeout=8,
                    )
                    require(active.strip() == "inactive", "stop original service manually")
            if a.copy_db:
                require(
                    report["schema"] == "COMPATIBLE"
                    and not a.smoke
                    and tomllib.loads(cfg.read_text())["node"]["id"] == a.node,
                    "copy requires same node, compatible DB and no smoke",
                )
                inspect_state(cfg, old)
        else:
            print(json.dumps(plan), flush=True)
    if preview:
        return 0
    if interactive:
        a.approve = input("Paste target manifest SHA-256 to approve: ")
    require(a.approve == target, "approval required, rerun with --approve manifest digest")
    require(not update.protected(p), "protected workload")
    if op in ("install", "migrate-legacy"):
        if source:
            require(not update.protected(old), "legacy activity resumed")
            if a.copy_db:
                inspect_state(cfg, old)
        p.mkdir(parents=True, mode=0o700)
        private_directory(state, create=True)
        c.parent.mkdir(parents=True, exist_ok=True)
        with c.open("x") as f:
            f.write(profiles.serialize(profile))
        if source and a.copy_db:
            with tempfile.TemporaryDirectory(dir=state) as scratch:
                copy = Path(scratch) / "snapshot"
                update.backup(source, copy)
                os.link(copy, state / "edge.db")
        args += ["--features", a.features]
    command = [
        sys.executable,
        "-I",
        "-B",
        Path(__file__).with_name("edge_update.py"),
        "rollback" if op == "rollback" else "install",
        *args,
        "--approve",
        target,
    ]
    sys.stdout.flush()
    res = subprocess.run(command, check=False)
    if res.returncode:
        return res.returncode
    info = inspect_state(c, p)
    ready = {
        "installation": "INSTALLATION_COMPLETED",
        "environment": "ENVIRONMENT_READY",
        "storage": info,
        "runtime": "NOT_RUN",
        "sqlite": "NOT_RUN",
        "service": "SERVICE_PENDING",
        "health": "UNKNOWN",
    }
    if a.smoke:
        try:
            ready.update(runtime=smoke(p, c), sqlite="OK", storage=inspect_state(c, p))
        except (ValueError, OSError, subprocess.SubprocessError, sqlite3.Error) as exc:
            ready.update(runtime="FAILED", sqlite="UNKNOWN", reason=str(exc))
            print(json.dumps(ready))
            return 2
        finally:
            records = p / "maintenance/samples"
            records.mkdir(exist_ok=True)
            require(records.resolve() == records, "invalid sample archive")
            at = update.utc()
            with (records / (at + ".json")).open("x") as f:
                json.dump(
                    {
                        "observed_at": at,
                        "manifest": target,
                        "config": installer.digest_file(c),
                        "runtime": ready["runtime"],
                        "sqlite": ready["sqlite"],
                    },
                    f,
                )
    print(json.dumps(ready))
    return 0


def main():
    os.umask(0o077)
    try:
        interactive = len(sys.argv) == 1 and sys.stdin.isatty()
        a = parser().parse_args(menu() if interactive else None)
        return perform(a, interactive)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        sqlite3.Error,
        subprocess.SubprocessError,
        EOFError,
    ) as e:
        print(json.dumps({"state": "BLOCKED", "reason": str(e), "service_health": "UNKNOWN"}))
        return 2


if __name__ == "__main__":
    sys.exit(main())

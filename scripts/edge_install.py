"""Install a checked wheel into an isolated, rollback-capable user prefix."""

import argparse
import fcntl
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tomllib
import venv
from pathlib import Path
from tempfile import TemporaryDirectory

RELEASE = re.compile(r"ofn_edge-[0-9A-Za-z_.]+-[0-9a-f]{16}")
MARKER = ".openfieldnet-edge-release"
GIT_OBJECT_ID = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")


def digest_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def manifest(bundle: Path, commit: str) -> dict:
    if not GIT_OBJECT_ID.fullmatch(commit):
        raise ValueError("Bundle manifest requires a full Git commit SHA")
    wheels = sorted(bundle.glob("*.whl"))
    edge = [path for path in wheels if path.name.startswith("ofn_edge-")]
    if len(edge) != 1:
        raise ValueError("Expected exactly one core wheel in the bundle")
    document = {
        "schema": 1,
        "git_commit": commit,
        "version": edge[0].name.split("-")[1],
        "architecture": platform.machine(),
        "python": "3.12",
        "signature": "UNSIGNED",
        "core_wheel": edge[0].name,
        "files": {path.name: digest_file(path) for path in wheels},
    }
    (bundle / "release.json").write_text(json.dumps(document, indent=2) + "\n")
    return document


def verify(bundle: Path) -> dict:
    document = json.loads((bundle / "release.json").read_text())
    if (
        not isinstance(document, dict)
        or document.get("schema") != 1
        or not GIT_OBJECT_ID.fullmatch(document.get("git_commit", ""))
        or document.get("signature") != "UNSIGNED"
        or not isinstance(document.get("files"), dict)
        or not isinstance(document.get("core_wheel"), str)
        or not re.fullmatch(r"ofn_edge-[A-Za-z0-9_.]+-py3-none-any\.whl", document["core_wheel"])
        or document["core_wheel"] not in document["files"]
        or document.get("version") != document["core_wheel"].split("-")[1]
        or document.get("python") != "3.12"
    ):
        raise ValueError("Invalid bundle manifest")
    for name, expected in document["files"].items():
        if not re.fullmatch(r"[a-zA-Z0-9_.+-]+\.whl", name):
            raise ValueError("Invalid wheel name in manifest")
        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise ValueError("Invalid wheel digest in manifest")
        if digest_file(bundle / name) != expected:
            raise ValueError(f"Wheel SHA-256 mismatch for {name}")
    return document


def device_permission(path: Path) -> str:
    try:
        if not stat.S_ISCHR(path.lstat().st_mode):
            return "not_character_device"
        if not os.access(path, os.R_OK, effective_ids=True):
            return "permission_denied"
    except FileNotFoundError:
        return "device_missing"
    except OSError:
        return "device_unavailable"
    return "readable"


def preflight(
    config: Path | None, bundle: Path | None, storage: Path, program: Path | None
) -> dict:
    def result(state, reason):
        return {"status": state, "detail": reason}

    os_metadata = platform.freedesktop_os_release()
    board_path = Path("/proc/device-tree/model")
    model = board_path.read_text(errors="replace").rstrip("\x00\n") if board_path.exists() else None
    system = shutil.which("systemctl")
    active = Path("/run/systemd/system").is_dir()
    machine = platform.machine()
    python = platform.python_version()
    mem = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    disk = shutil.disk_usage(storage)
    checks = {
        "architecture": result("PASS" if machine in ("x86_64", "aarch64") else "FAIL", machine),
        "board": result("PASS" if model else "NOT_APPLICABLE", model or "no device-tree model"),
        "python": result("PASS" if sys.version_info[:2] == (3, 12) else "FAIL", python),
        "memory": result("PASS" if mem >= 700_000_000 else "BLOCKED", mem),
        "disk_free": result("PASS" if disk.free >= 268_435_456 else "BLOCKED", disk.free),
        "account": result(
            "PASS" if os.geteuid() != 0 else "BLOCKED", "use a regular service account"
        ),
        "storage_access": result(
            "PASS" if os.access(storage, os.W_OK | os.X_OK) else "FAIL",
            "selected directory requires write and search permission",
        ),
        "systemd": result(
            "PASS" if system and active else "NOT_APPLICABLE", "PID 1 systemd required"
        ),
    }
    verified = None
    if bundle:
        try:
            verified = verify(bundle)
            match = verified["architecture"] == machine
            checks["bundle"] = result(
                "PASS" if match else "FAIL",
                "SHA-256 verified, unsigned" if match else "architecture mismatch",
            )
        except (OSError, ValueError, TypeError):
            checks["bundle"] = result("FAIL", "bundle or SHA-256 validation failed")
    else:
        checks["bundle"] = result("NOT_RUN", "provide --bundle to verify wheels")
    version = None
    if config:
        try:
            with config.open("rb") as stream:
                contents = tomllib.load(stream)
            version = contents.get("version")
            if type(version) is not int or version != 1:
                raise ValueError("unsupported version")
            if program:
                validation = subprocess.run(
                    [str(program), "--config", str(config), "validate"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                if validation.returncode:
                    raise ValueError("edge schema rejected configuration")
            checks["configuration"] = result(
                "PASS" if program else "NOT_RUN",
                "schema valid" if program else "TOML and version only",
            )
            for field in ("serial", "camera"):
                selected = contents.get("hardware", {}).get(field)
                if selected:
                    state = device_permission(Path(selected))
                    checks[field] = result("PASS" if state == "readable" else "BLOCKED", state)
                else:
                    checks[field] = result("NOT_APPLICABLE", "optional device not configured")
        except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
            checks["configuration"] = result(
                "FAIL", "configuration missing, invalid or incompatible"
            )
    else:
        checks["configuration"] = result("NOT_RUN", "provide --config")
    return {
        "os": os_metadata.get("PRETTY_NAME"),
        "checks": checks,
        "configuration_version": version,
        "package": {
            "git_commit": verified["git_commit"],
            "version": verified["version"],
            "core_sha256": verified["files"][verified["core_wheel"]],
            "wheel_versions": [name.rsplit("-", 3)[0] for name in sorted(verified["files"])],
        }
        if verified
        else None,
    }


def select(prefix: Path, name: str, target: Path) -> None:
    with TemporaryDirectory(prefix=".activate-", dir=prefix) as staging:
        link = Path(staging) / name
        link.symlink_to(target)
        link.replace(prefix / name)


def linked(prefix: Path, name: str) -> Path | None:
    path = prefix / name
    if not path.exists() and not path.is_symlink():
        return None
    if not path.is_symlink():
        raise ValueError(f"Unexpected file at {path}")
    resolved = path.resolve()
    if resolved.parent != prefix / "releases" or not (resolved / MARKER).is_file():
        raise ValueError(f"Invalid release link at {path}")
    return resolved


def check(release: Path, config: Path | None) -> None:
    program = release / "bin/ofn-edge"
    command = (
        [str(program), "--config", str(config), "validate"]
        if config
        else [str(program), "--version"]
    )
    subprocess.run(command, check=True, timeout=15)


def install(
    prefix: Path,
    wheel: Path,
    expected: str,
    config: Path | None,
    bundle: Path | None = None,
    features: str = "core",
) -> None:
    wheel = wheel.resolve(strict=True)
    if not re.fullmatch(r"ofn_edge-[A-Za-z0-9_.]+-py3-none-any\.whl", wheel.name):
        raise ValueError("Expected the standalone ofn_edge wheel")
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("Expected a lowercase SHA-256 digest")
    # Inspect and use a private copy so the input cannot change after verifying.
    with TemporaryDirectory(prefix=".wheel-", dir=prefix) as staging:
        copied = Path(staging) / wheel.name
        shutil.copyfile(wheel, copied)
        digest = digest_file(copied)
        if bundle:
            original = verify(bundle)
            if original["architecture"] != platform.machine() or sys.version_info[:2] != (3, 12):
                raise ValueError("Bundle requires the matching architecture and Python 3.12")
            for name, checksum in original["files"].items():
                target = copied.parent / name
                if target != copied:
                    shutil.copyfile(bundle / name, target)
                if digest_file(target) != checksum:
                    raise ValueError(f"Wheel SHA-256 mismatch for {name}")
        if digest != expected:
            raise ValueError("Wheel SHA-256 mismatch")
        old = linked(prefix, "current")
        release_hash = digest
        if bundle:
            bundle_contents = json.dumps(original, sort_keys=True).encode()
            release_hash = hashlib.sha256(bundle_contents + features.encode()).hexdigest()
        release = prefix / "releases" / f"{wheel.name.split('-py3-')[0]}-{release_hash[:16]}"
        if release.exists() and not (release / MARKER).is_file():
            raise ValueError("The release directory already exists without an ownership marker")
        if not release.exists():
            release.mkdir()
            try:
                venv.EnvBuilder(with_pip=True).create(release)
                packages = ["--no-deps", str(copied)]
                if bundle and features != "core":
                    packages = [
                        "--find-links",
                        str(copied.parent),
                        "ofn-edge[network,integrity]",
                        "ofn-mavlink",
                    ]
                    if features == "zenoh":
                        packages.append("ofn-transport[zenoh]")
                subprocess.run(
                    [str(release / "bin/python"), "-m", "pip", "install", "--no-index", *packages],
                    check=True,
                    timeout=120,
                )
                check(release, config)
                (release / MARKER).write_text(release_hash + "\n")
            except BaseException:
                shutil.rmtree(release)
                raise
        else:
            if (release / MARKER).read_text().strip() != release_hash:
                raise ValueError("Existing release digest does not match")
            check(release, config)
        if old and old != release:
            select(prefix, "previous", old)
        select(prefix, "current", release)


def main() -> int:
    cli = argparse.ArgumentParser()
    cli.add_argument("--prefix", type=Path, default=Path.home() / ".local/share/openfieldnet-edge")
    cli.add_argument("--config", type=Path)
    commands = cli.add_subparsers(dest="action", required=True)
    adding = commands.add_parser("install")
    source = adding.add_mutually_exclusive_group(required=True)
    source.add_argument("--wheel", type=Path)
    source.add_argument("--bundle", type=Path)
    adding.add_argument("--sha256")
    adding.add_argument("--features", choices=("core", "station", "zenoh"), default="core")
    inspect = commands.add_parser("preflight")
    inspect.add_argument("--bundle", type=Path)
    inspect.add_argument("--storage", type=Path, required=True)
    inspect.add_argument("--program", type=Path)
    verifying = commands.add_parser("verify")
    verifying.add_argument("--bundle", type=Path, required=True)
    creating = commands.add_parser("manifest")
    creating.add_argument("--bundle", type=Path, required=True)
    creating.add_argument("--commit", required=True)
    for action in ("rollback", "status", "uninstall"):
        commands.add_parser(action)
    args = cli.parse_args()
    prefix = args.prefix.resolve()
    try:
        os.umask(0o077)
        if args.action == "verify":
            print(json.dumps(verify(args.bundle), indent=2))
            return 0
        if args.action == "manifest":
            manifest(args.bundle, args.commit)
            return 0
        if args.action == "preflight":
            report = preflight(args.config, args.bundle, args.storage, args.program)
            print(json.dumps(report, indent=2))
            return (
                2
                if any(c["status"] in {"FAIL", "BLOCKED"} for c in report["checks"].values())
                else 0
            )
        prefix.mkdir(parents=True, exist_ok=True)
        releases = prefix / "releases"
        releases.mkdir(exist_ok=True)
        if releases.is_symlink():
            raise ValueError("The releases directory cannot be a symbolic link")
        with (prefix / ".install.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if args.action == "install":
                if args.bundle:
                    if args.sha256:
                        raise ValueError("Supply wheel digests in the bundle manifest")
                    document = verify(args.bundle)
                    wheel = args.bundle / document["core_wheel"]
                    expected = document["files"][document["core_wheel"]]
                else:
                    if not args.sha256 or args.features != "core":
                        raise ValueError(
                            "Standalone wheel requires --sha256; use a bundle for extras"
                        )
                    wheel, expected = args.wheel, args.sha256
                install(prefix, wheel, expected, args.config, args.bundle, args.features)
            elif args.action == "rollback":
                current, previous = (linked(prefix, name) for name in ("current", "previous"))
                if not previous or not current:
                    raise ValueError("Two installed releases are needed for rollback")
                check(previous, args.config)
                select(prefix, "current", previous)
                select(prefix, "previous", current)
            elif args.action == "uninstall":
                for name in ("current", "previous"):
                    if linked(prefix, name):
                        (prefix / name).unlink()
                for entry in releases.iterdir():
                    if (
                        not entry.is_symlink()
                        and RELEASE.fullmatch(entry.name)
                        and (entry / MARKER).is_file()
                    ):
                        shutil.rmtree(entry)
            else:
                current = linked(prefix, "current")
                print(current or "NOT_INSTALLED")
                if current:
                    check(current, args.config)
        return 0
    except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        print(f"edge installation: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

"""Install a checked wheel into an isolated, rollback-capable user prefix."""

import argparse
import fcntl
import hashlib
import os
import re
import shutil
import subprocess
import sys
import venv
from pathlib import Path
from tempfile import TemporaryDirectory

RELEASE = re.compile(r"ofn_edge-[0-9A-Za-z_.]+-[0-9a-f]{16}")
MARKER = ".openfieldnet-edge-release"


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


def install(prefix: Path, wheel: Path, expected: str, config: Path | None) -> None:
    wheel = wheel.resolve(strict=True)
    if not re.fullmatch(r"ofn_edge-[A-Za-z0-9_.]+-py3-none-any\.whl", wheel.name):
        raise ValueError("Expected the standalone ofn_edge wheel")
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("Expected a lowercase SHA-256 digest")
    # Inspect and use a private copy so the input cannot change after verifying.
    with TemporaryDirectory(prefix=".wheel-", dir=prefix) as staging:
        copied = Path(staging) / wheel.name
        shutil.copyfile(wheel, copied)
        with copied.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != expected:
            raise ValueError("Wheel SHA-256 mismatch")
        old = linked(prefix, "current")
        release = prefix / "releases" / f"{wheel.name.split('-py3-')[0]}-{digest[:16]}"
        if release.exists() and not (release / MARKER).is_file():
            raise ValueError("The release directory already exists without an ownership marker")
        if not release.exists():
            release.mkdir()
            try:
                venv.EnvBuilder(with_pip=True).create(release)
                subprocess.run(
                    [
                        str(release / "bin/python"),
                        "-m",
                        "pip",
                        "install",
                        "--no-deps",
                        "--no-index",
                        str(copied),
                    ],
                    check=True,
                    timeout=60,
                )
                check(release, config)
                (release / MARKER).write_text(digest + "\n")
            except BaseException:
                shutil.rmtree(release)
                raise
        else:
            if (release / MARKER).read_text().strip() != digest:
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
    adding.add_argument("--wheel", required=True, type=Path)
    adding.add_argument("--sha256", required=True)
    for action in ("rollback", "status", "uninstall"):
        commands.add_parser(action)
    args = cli.parse_args()
    prefix = args.prefix.resolve()
    try:
        os.umask(0o077)
        prefix.mkdir(parents=True, exist_ok=True)
        releases = prefix / "releases"
        releases.mkdir(exist_ok=True)
        if releases.is_symlink():
            raise ValueError("The releases directory cannot be a symbolic link")
        with (prefix / ".install.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if args.action == "install":
                install(prefix, args.wheel, args.sha256, args.config)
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
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"edge installation: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

"""Generate one private Phase 06 profile for any supported Linux node."""

import argparse
import json
import os
import re
import sys
import tomllib
from pathlib import Path

sys.dont_write_bytecode = True
from edge_environment import private_directory

ROOT = Path(__file__).resolve().parents[1]
ROLES = ("robot-edge", "fixed-station", "vehicle-station", "vessel-station", "portable-station")


def profile(preset: str, role: str, node: str, state: Path) -> dict:
    if preset not in {"lite", "standard", "extended"} or role not in ROLES:
        raise ValueError("Unknown deployment profile or role")
    if re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", node) is None:
        raise ValueError("Use a stable node identity of lowercase letters, digits or dashes")
    source = ROOT / "configs/edge/raspberry-pi" / (preset + ".toml")
    config = tomllib.loads(source.read_text())
    config["node"] = {"id": node, "profile": role}
    config["storage"]["directory"] = str(state.expanduser().absolute())
    return config


def serialize(config: dict) -> str:
    lines = [f"version = {config['version']}"]
    for section, values in config.items():
        if section == "version":
            continue
        lines += ["", f"[{section}]"]
        lines.extend(
            f"{key} = {json.dumps(value, ensure_ascii=False)}" for key, value in values.items()
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--preset", choices=("lite", "standard", "extended"), required=True)
    parser.add_argument("--role", choices=ROLES, required=True)
    parser.add_argument("--id", required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        contents = serialize(profile(args.preset, args.role, args.id, args.state))
        os.umask(0o077)
        if args.output.exists() or args.output.is_symlink():
            raise ValueError("Refusing to replace configuration")
        private_directory(args.state.expanduser(), create=True)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(contents)
    except (OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

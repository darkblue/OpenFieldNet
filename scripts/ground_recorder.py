"""Explicit local evidence commands. Linux only. Never controls peripherals."""

import argparse
import json
import os
from pathlib import Path
from uuid import UUID

from ofn_edge import recorder
from ofn_edge.hardware import LinuxProvider, resources


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create")
    create.add_argument("experiment", type=UUID)
    create.add_argument("device")
    record = commands.add_parser("start")
    record.add_argument("--seconds", type=int, default=60)
    record.add_argument("--interval", type=float, default=1)
    record.add_argument("--clock", choices=("system", "local", "chrony", "ptp"), default="local")
    record.add_argument("--nmea", type=Path)
    record.add_argument("--segment-samples", type=int, default=5000)
    attach = commands.add_parser("attach")
    attach.add_argument("name")
    attach.add_argument("source", type=Path)
    commands.add_parser("note").add_argument("text")
    commands.add_parser("pack").add_argument("output", type=Path)
    for name in ("stop", "check", "seal", "verify", "inspect"):
        commands.add_parser(name)
    args = parser.parse_args()
    folder = args.folder
    result = {}
    match args.command:
        case "create":
            recorder.create(folder, args.experiment, args.device)
        case "start":
            recorder.record(
                folder, args.seconds, args.interval, args.clock, args.nmea, args.segment_samples
            )
        case "stop":
            if not (folder / "recording").is_file():
                parser.error("not recording")
            (folder / "stop").touch(exist_ok=False)
        case "note":
            recorder.note(folder, args.text)
        case "attach":
            recorder.attach(folder, args.name, args.source)
        case "check":
            if (folder / "manifest.json").exists():
                result = recorder.verify(folder)
            else:
                with recorder.exclusive(folder) as store:
                    recorder.check_parts(folder)
                    hardware = LinuxProvider(None).sample()
                    result = {
                        "journal_ok": store.check(),
                        "records": store.backlog(),
                        "resources": resources(folder),
                        "devices": {
                            k: hardware[k]["state"] for k in ("serial", "camera", "usb", "network")
                        },
                        "unclean_exit": (folder / "recording").exists(),
                        "partial_files": sum(p.name.endswith(".partial") for p in folder.iterdir()),
                    }
        case "inspect":
            result = recorder.inspect(folder)
        case "seal":
            result = recorder.seal(folder)
        case "pack":
            recorder.bundle(folder, args.output)
        case "verify":
            result = recorder.verify_zip(folder) if folder.is_file() else recorder.verify(folder)
    print(json.dumps({"command": args.command, "result": result}))


if __name__ == "__main__":
    main()

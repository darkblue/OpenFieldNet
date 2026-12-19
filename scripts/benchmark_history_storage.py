"""Run equivalent synthetic PTY workloads using a baseline and candidate interpreter."""

import argparse
import json
import os
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path

PROGRAM = """
import importlib, json, sys
mode, seconds = sys.argv[1], float(sys.argv[2])
if mode == "parallel":
    from ofn_mavlink.journal_test import combined
    results = combined(seconds, compact=True)
else:
    module, name = {
        "gnss": ("ofn_edge.gnss_test", "trial"),
        "crsf": ("ofn_edge.crsf_test", "pty_trial"),
        "mavlink": ("ofn_mavlink.journal_test", "pty_trial"),
    }[mode]
    trial = getattr(importlib.import_module(module), name)
    results = {mode: trial(seconds, compact=True) if mode == "gnss" else trial(seconds)}
print(json.dumps(results))
"""


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--baseline-python", type=Path, required=True)
    cli.add_argument("--candidate-python", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--seconds", type=float, default=10)
    cli.add_argument("--with-strace", action="store_true")
    args = cli.parse_args()
    if not 2 <= args.seconds <= 60:
        cli.error("seconds must be 2..60")
    output: dict = {
        "scope": "SYNTHETIC_PTY",
        "kernel": platform.release(),
        "architecture": platform.machine(),
        "seconds_per_workload": args.seconds,
        "gnss_compact_index": True,
        "baud": {"gnss": 115200, "crsf": 420000, "mavlink": 115200},
        "physical_power_loss": "NOT_RUN",
        "runs": {},
    }
    for label, python in (("8.2", args.baseline_python), ("8.3", args.candidate_python)):
        output["runs"][label] = {}
        for mode in ("gnss", "crsf", "mavlink", "parallel"):
            with tempfile.TemporaryDirectory() as temp:
                summary = Path(temp) / "syscalls"
                trace = [
                    "strace",
                    "-q",
                    "-f",
                    "-c",
                    "-e",
                    "trace=write,writev,pwrite64,fsync,fdatasync",
                    "-o",
                    str(summary),
                ]
                env = os.environ | {"OFN_BENCH_BATCHED": "1" if label == "8.3" else "0"}
                env.pop("PYTHONPATH", None)
                cmd = [str(python.absolute()), "-I", "-c", PROGRAM, mode, str(args.seconds)]
                measured = json.loads(
                    subprocess.check_output(cmd, env=env, cwd=temp, text=True, timeout=300)
                )
                syscall_summary = None
                if args.with_strace and shutil.which("strace"):
                    subprocess.run(
                        trace + cmd,
                        env=env,
                        cwd=temp,
                        stdout=subprocess.DEVNULL,
                        check=True,
                        timeout=300,
                    )
                    syscall_summary = summary.read_text()
                output["runs"][label][mode] = {
                    "recorders": measured,
                    "separate_strace_sample": syscall_summary,
                }
        args.output.write_text(json.dumps(output, indent=2) + "\n")


if __name__ == "__main__":
    main()

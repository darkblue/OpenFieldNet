"""Software-only acceptance for the MAVLink recorder over isolated PTYs."""

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ofn_edge.crsf_test import pty_trial as crsf_trial
from ofn_edge.crsf_test import report as acceptance
from ofn_edge.gnss_test import child, trial
from pymavlink.dialects.v20 import ardupilotmega  # type: ignore[import-untyped]

from .journal import MAVLINK, Stream


def sample(index):
    """Original synthetic observations for the PTY producer only."""
    wire = ardupilotmega.MAVLink(None, srcSystem=11, srcComponent=7)
    wire.seq = index % 256
    heartbeat = wire.heartbeat_encode(10, 3, 0, 0, 3)
    attitude = wire.attitude_encode(index, 0.1, 0.2, 0.3, 0, 0, 0)
    return heartbeat.pack(wire, force_mavlink1=True) + attitude.pack(wire)


def pty_trial(seconds, kill=False, baud=115200, *, preserve=None):
    return trial(seconds, kill, baud, preserve=preserve, fmt=MAVLINK, sample=sample)


def combined(seconds, *, compact=False):
    with ThreadPoolExecutor(max_workers=3) as executor:
        jobs = {
            "gnss": executor.submit(trial, seconds, compact=compact),
            "crsf": executor.submit(crsf_trial, seconds),
            "mavlink": executor.submit(pty_trial, seconds),
        }
        return {name: job.result() for name, job in jobs.items()}


def software(args):
    level = args.level
    seconds = min(args.seconds or 3, 45)
    if level == 1:
        rows = list(Stream().feed(sample(1), final=True))
        data = {"result": "PASS" if [r[4]["wire_version"] for r in rows] == [1, 2] else "FAIL"}
    elif level in (2, 4):
        if args.parallel_gnss:
            all_results = combined(seconds)
            data = {
                "result": "PASS"
                if all(x["result"] == "PASS" for x in all_results.values())
                else "FAIL",
                "collectors": all_results,
            }
        else:
            data = pty_trial(seconds, kill=level == 4)
    else:
        raise ValueError("not a software level")
    return data


def report(args):
    return acceptance(args, MAVLINK, software)


if __name__ == "__main__":
    child(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), MAVLINK)

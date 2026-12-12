"""Passive Linux clock diagnostics. No configuration or clock changes."""

import math
import os
import re
import subprocess
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime


def tracking(text: str) -> dict:
    lines = {
        k.strip(): v.strip()
        for k, sep, v in (line.partition(":") for line in text.splitlines())
        if sep
    }
    result: dict = {
        "state": {"Normal": "REPORTED_SYNC", "Not synchronised": "SYNCING"}.get(
            lines.get("Leap status", ""), "UNKNOWN"
        )
    }
    for key, label in (
        ("root_delay_s", "Root delay"),
        ("root_dispersion_s", "Root dispersion"),
        ("frequency_ppm", "Frequency"),
        ("offset_s", "System time"),
    ):
        if label not in lines:
            continue
        raw = lines[label]
        value = float(raw.split()[0])
        if not math.isfinite(value):
            raise ValueError("invalid chrony number")
        result[key] = -value if "slow" in raw else value
    if lines.get("Ref time (UTC)") and result["state"] == "REPORTED_SYNC":
        when = parsedate_to_datetime(lines["Ref time (UTC)"])
        result["last_sync"] = when.replace(tzinfo=UTC).isoformat()
    return result


def observe(device: str, boot: str, method: str = "system") -> dict:
    event = {
        "clock_id": "linux-realtime",
        "device_id": device,
        "boot_session": boot,
        "basis": "unix",
        "time_source": "UNKNOWN",
        "method": method,
        "state": "UNAVAILABLE",
        "resolution_s": time.get_clock_info("time").resolution,
        "uncertainty_s": None,
        "measured_at": datetime.now(UTC).isoformat(),
    }
    commands = {
        "chrony": ["chronyc", "-n", "tracking"],
        "system": ["timedatectl", "show", "-p", "NTPSynchronized", "-p", "NTP"],
        "ptp": ["pmc", "-u", "-b", "0", "GET TIME_STATUS_NP"],
    }
    if method == "local":
        return event | {"state": "UNKNOWN", "time_source": "OS"}
    try:
        reply = subprocess.run(
            commands[method],
            capture_output=True,
            check=True,
            text=True,
            timeout=2,
            env={**os.environ, "LC_ALL": "C"},
        )
        text = reply.stdout[:8192]
        if method == "chrony":
            event.update(time_source="CHRONY")
            event.update(tracking(text))
        elif method == "ptp":
            match = re.search(r"master_offset\s+(-?\d+)", text)
            if match:
                event.update(time_source="PTP", offset_s=int(match[1]) / 1e9, state="UNKNOWN")
        else:
            event.update(
                time_source="SYSTEM_TIME_SERVICE",
                state="REPORTED_SYNC"
                if "NTPSynchronized=yes" in text
                else "SYNCING"
                if "NTP=yes" in text
                else "UNKNOWN",
            )
    except (OSError, ValueError, subprocess.SubprocessError, OverflowError):
        event.update(state="UNAVAILABLE")
    return event

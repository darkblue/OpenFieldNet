"""Optional, read-only ModemManager observations. Never sends a modem configuration request."""

import json
import math
import re
import subprocess
from collections.abc import Callable

MODEM_ID = re.compile(r"[0-9]{1,6}")
RADIOS = ("5g", "lte", "umts", "gsm", "cdma", "evdo")


def query(modem_id: str, *args: str) -> dict:
    result = subprocess.run(
        ["mmcli", "--modem", modem_id, "--timeout=2", "--output-json", *args],
        capture_output=True,
        check=True,
        timeout=2.5,
    )
    if len(result.stdout) > 65536:
        raise ValueError("modem response exceeds diagnostic limit")
    document = json.loads(result.stdout)
    if not isinstance(document, dict):
        raise TypeError("invalid modem response")
    return document


def read_modem(modem_id: str, read: Callable[..., dict] = query) -> dict:
    if not MODEM_ID.fullmatch(modem_id):
        return {"state": "UNKNOWN", "reason": "INVALID_MODEM_SELECTOR"}
    try:
        generic = read(modem_id).get("modem", {}).get("generic", {})
        modes = generic.get("access-technologies", [])
        registered_state = generic.get("state", "unknown")
        if not isinstance(modes, list) or not isinstance(registered_state, str):
            raise TypeError("invalid modem metadata")
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
        return {"state": "UNKNOWN", "reason": "MODEM_METADATA_UNAVAILABLE"}
    allowed_modes = ("5gnr", "lte", "umts", "hspa", "hspa+", "edge", "gprs", "gsm", "evdo")
    values = {}
    try:
        signals = read(modem_id, "--signal-get").get("modem", {}).get("signal", {})
        for tech in RADIOS:
            signals_for_radio = signals.get(tech, {})
            for name, unit in (
                ("rsrp", "dbm"),
                ("rsrq", "db"),
                ("sinr", "db"),
                ("snr", "db"),
                ("rssi", "dbm"),
            ):
                raw = signals_for_radio.get(name)
                if type(raw) not in (int, float, str):
                    continue
                try:
                    value = float(raw)
                except (ValueError, OverflowError):
                    continue
                if math.isfinite(value) and -250 <= value <= 100:
                    values[f"{tech}_{name}_{unit}"] = value
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
        pass
    if registered_state == "connected":
        status = "AVAILABLE"
    elif registered_state in {"failed", "disabled"}:
        status = "NOT_AVAILABLE"
    elif registered_state in {"registered", "searching", "connecting", "disconnecting", "enabled"}:
        status = "DEGRADED"
    else:
        status = "UNKNOWN"
    return {
        "state": status,
        "rat": [mode for mode in allowed_modes if mode in modes],
        "radio_metrics": values,
        "reason": None if values else "SIGNAL_METRICS_UNAVAILABLE",
    }

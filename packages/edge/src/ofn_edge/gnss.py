"""Recorded GNSS diagnostic evidence. This module has no actuation path."""

import math
from datetime import datetime
from pathlib import Path
from typing import Any

from .hardware import json_input


def recorded(path: Path) -> dict[str, Any]:
    raw = json_input(path)
    if not isinstance(raw, dict):
        raise TypeError("GNSS fixture must be a single object")
    captured = datetime.fromisoformat(raw["captured_at"])
    if captured.tzinfo is None:
        raise ValueError("GNSS capture timestamp must include an offset")
    fix = raw.get("fix", "unknown")
    if fix not in ("unknown", "none", "2d", "3d"):
        raise ValueError("Invalid GNSS fix")
    satellites = raw.get("satellites")
    if satellites is not None and (type(satellites) is not int or not 0 <= satellites <= 255):
        raise ValueError("Invalid satellite count")
    point = raw.get("position")
    if point is not None:
        for key, low, high in (
            ("latitude_deg", -90, 90),
            ("longitude_deg", -180, 180),
            ("accuracy_m", 0, 1_000_000),
            ("altitude_m", -15000, 100000),
        ):
            n = point[key]
            if type(n) not in (float, int) or not math.isfinite(n) or not low <= n <= high:
                raise ValueError(f"Invalid GNSS {key}")
    datum = raw.get("vertical_datum", "UNKNOWN")
    if datum not in ("WGS84_ELLIPSOID", "MSL", "UNKNOWN"):
        raise ValueError("Invalid GNSS vertical datum")
    validity = "valid" if point and fix in ("2d", "3d") else "unknown"
    quality = (
        "UNKNOWN"
        if point is None or validity == "unknown"
        else "DEGRADED"
        if fix == "2d" or point["accuracy_m"] > 10
        else "FIX_RECORDED"
    )
    return {
        "source": "REPLAY",
        "captured_at": captured.isoformat(),
        "fix": fix,
        "satellites": satellites,
        "vertical_datum": datum,
        "validity": validity,
        "position": point,
        "quality": quality,
        "raw_observation": raw,
    }


def assess_recorded(report: dict[str, Any], now: datetime) -> dict[str, Any]:
    """Map archival GNSS evidence to the original passive integrity assessment."""
    try:
        from ofn_protocol.integrity import assess
    except ImportError:
        return {"state": "UNKNOWN", "reason": "ofn-edge integrity extra unavailable"}
    recorded_at = report["captured_at"]
    sample = {
        "message_id": f"recorded:{recorded_at}",
        "received_at": now.isoformat(),
        "captured_at": recorded_at,
        "source": "REPLAY",
        "clock_quality": "unknown",
        "position": report["position"],
        "position_valid": report["validity"] == "valid",
        "navigation": {"fix": report["fix"], "sensor_health": "unknown"},
    }
    return assess(sample, None, now, connected=True)

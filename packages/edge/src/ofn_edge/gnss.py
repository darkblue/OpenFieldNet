"""Recorded GNSS diagnostic evidence. This module has no actuation path."""

import math
from datetime import UTC, datetime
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


class NmeaInput:
    """Bounded GGA evidence from a stationary, explicitly selected receiver."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.buffer = b""

    def read(self, chunk: bytes, receiver: str) -> dict[str, Any]:
        *lines, self.buffer = (self.buffer + chunk).split(b"\n")
        oversized_partial = len(self.buffer) > 128
        if oversized_partial:
            self.reset()
        samples = []
        invalid = int(oversized_partial)
        for line in lines:
            try:
                sample = gga(line)
            except (UnicodeError, ValueError):
                invalid += 1
                continue
            if sample:
                samples.append(sample)
        latest = samples[-1] if samples else {"quality": "UNKNOWN"}
        return {
            **latest,
            "source": "LINUX_SERIAL_NMEA",
            "receiver": receiver,
            "received_at": datetime.now(UTC).isoformat(),
            "gga_samples": samples[-8:],
            "gga_samples_truncated": max(0, len(samples) - 8),
            "invalid_sentences": invalid,
        }


def sentence(line: bytes) -> list[str]:
    text = line.rstrip(b"\r\n").decode("ascii")
    frame, delimiter, checksum = text.partition("*")
    if (
        not frame.startswith("$")
        or not delimiter
        or len(checksum) != 2
        or len(text) > 128
        or not text.isprintable()
    ):
        raise ValueError("Bad sentence framing")
    actual = 0
    for byte in frame[1:].encode("ascii"):
        actual ^= byte
    if actual != int(checksum, 16):
        raise ValueError("Bad sentence checksum")
    parts = frame[1:].split(",")
    return parts


def gga(line: bytes) -> dict[str, Any] | None:
    parts = sentence(line)
    if len(parts[0]) != 5 or not parts[0].endswith("GGA"):
        return None
    if len(parts) != 15:
        raise ValueError("Incomplete GGA")
    fix = int(parts[6]) if parts[6] else None
    satellites = int(parts[7]) if parts[7] else None
    if (fix is not None and not 0 <= fix <= 8) or (
        satellites is not None and not 0 <= satellites <= 255
    ):
        raise ValueError("Invalid fix or satellite count")
    position = None
    datum = "UNKNOWN"
    if fix in {1, 2, 3, 4, 5} and all(parts[2:6]):
        position = {
            "latitude_deg": coordinate(parts[2], parts[3], "NS", 90),
            "longitude_deg": coordinate(parts[4], parts[5], "EW", 180),
            "altitude_m": None,
        }
        if parts[9] and parts[10] == "M":
            elevation = float(parts[9])
            if not math.isfinite(elevation) or not -15000 <= elevation <= 100000:
                raise ValueError("Invalid altitude")
            position["altitude_m"] = elevation
            datum = "MSL"
    hdop = float(parts[8]) if parts[8] else None
    if hdop is not None and (not math.isfinite(hdop) or hdop < 0):
        raise ValueError("Invalid HDOP")
    # GGA reports UTC time-of-day only. Preserve it without attaching a guessed date.
    tod = parts[1] or None
    if tod:
        from datetime import time

        clock, _, fraction = tod.partition(".")
        if len(clock) != 6 or not clock.isdigit() or (fraction and not fraction.isdigit()):
            raise ValueError("Invalid UTC time-of-day")
        time(int(clock[:2]), int(clock[2:4]), int(clock[4:6]))
    return {
        "raw_observation": line.decode("ascii"),
        "fix_code": fix,
        "hdop": hdop,
        "quality": "FIX_RECORDED" if position else "UNKNOWN",
        "validity": "valid" if position else "invalid" if fix == 0 else "unknown",
        "satellites": satellites,
        "position": position,
        "vertical_datum": datum,
        "captured_at": None,
        "receiver_utc_time_of_day": tod,
    }


def coordinate(value: str, hemisphere: str, valid: str, limit: int) -> float:
    degrees_len = 2 if limit == 90 else 3
    digits, _, fraction = value.partition(".")
    if (
        len(hemisphere) != 1
        or hemisphere not in valid
        or len(digits) != degrees_len + 2
        or not digits.isascii()
        or not digits.isdigit()
        or (fraction and not fraction.isdigit())
    ):
        raise ValueError("Invalid coordinate")
    degrees, minutes = int(value[:degrees_len]), float(value[degrees_len:])
    result = degrees + minutes / 60
    if minutes >= 60 or result > limit:
        raise ValueError("Coordinate outside valid range")
    return -result if hemisphere in "SW" else result

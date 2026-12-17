"""Read-only NMEA file projections. Untimed reports retain file ordinals, never a nearby fix."""

import math
import re
from datetime import datetime

from .gnss import coordinate, gga, sentence

SYSTEMS = {
    "GP": "GPS",
    "GQ": "QZSS",
    "QZ": "QZSS",
    "GA": "Galileo",
    "GL": "GLONASS",
    "GB": "BeiDou",
    "BD": "BeiDou",
    "GN": "Mixed",
}


def number(raw: str) -> float | None:
    if not raw:
        return None
    value = float(raw)
    if not math.isfinite(value) or not 0 <= value <= 1e9:
        raise ValueError("invalid NMEA measurement")
    return value


def day_second(raw: str) -> float:
    if not re.fullmatch(r"\d{6}(?:\.\d{1,9})?", raw):
        raise ValueError("invalid UTC field")
    hour, minute, second = int(raw[:2]), int(raw[2:4]), float(raw[4:])
    if hour > 23 or minute > 59 or second >= 60:
        raise ValueError("invalid or leap-second clock")
    return hour * 3600 + minute * 60 + second


def decode(line: bytes, index: int) -> tuple[str, list[dict]]:
    parts = sentence(line)
    talker = parts[0][:2]
    topic = parts[0][2:]
    base = {"raw_index": index, "checksum": "OK", "constellation": SYSTEMS.get(talker, "UNKNOWN")}
    if topic not in {"GGA", "GSA", "GSV", "GST", "RMC"}:
        return topic, []
    if topic in ("GGA", "RMC", "GST"):
        base.update(timestamp=parts[1])
        if re.fullmatch(r"235960(?:\.\d+)?", parts[1]):
            return "UNTIMED", [base | {"t": index, "event": "LEAP_SECOND"}]
        base["t"] = day_second(parts[1])
    if topic == "GGA":
        record = gga(line)
        if not record:
            raise ValueError("GGA")
        geo = record["position"] or {}
        fix = record["fix_code"]
        base.update(
            valid={"valid": True, "invalid": False}.get(record["validity"]),
            fix=str(fix) if fix is not None else None,
            quality="NO_FIX" if fix == 0 else record["quality"],
            satellites_used=record["satellites"],
            hdop=record["hdop"],
            lat=geo.get("latitude_deg"),
            lon=geo.get("longitude_deg"),
            altitude_m=geo.get("altitude_m"),
        )
    elif topic == "RMC":
        status = parts[2]
        if status not in {"A", "V", ""}:
            raise ValueError("RMC status")
        if parts[9]:
            datetime.strptime(parts[9], "%d%m%y")
            base["receiver_date"] = parts[9]
        mode = parts[12] if len(parts) > 12 else ""
        if status == "V" or mode == "N":
            base.update(valid=False, quality="NO_FIX")
        elif status == "A" and all(parts[3:7]):
            speed = number(parts[7])
            base.update(
                valid=True if mode in {"", "A", "D", "R", "F", "P"} else None,
                quality="FIX_RECORDED" if mode in {"", "A", "D", "R", "F", "P"} else "UNKNOWN",
                lat=coordinate(parts[3], parts[4], "NS", 90),
                lon=coordinate(parts[5], parts[6], "EW", 180),
                ground_mps=speed * 1852 / 3600 if speed is not None else None,
                course_deg=number(parts[8]),
            )
        base.update(fix=mode or None, state_code=status or None)
    elif topic == "GST":
        base.update(
            sigma_lat_m=number(parts[6]), sigma_lon_m=number(parts[7]), sigma_alt_m=number(parts[8])
        )
    elif topic == "GSA":
        fix = parts[2]
        base.update(
            t=index,
            fix=fix or None,
            quality={"1": "NO_FIX", "2": "DEGRADED", "3": "FIX_RECORDED"}.get(fix, "UNKNOWN"),
            pdop=number(parts[15]),
            hdop=number(parts[16]),
            vdop=number(parts[17]),
        )
        if len(parts) > 18:
            base["state_code"] = parts[18] or None
        observations = [base | {"satellite": sv} for sv in parts[3:15] if sv]
        # One DOP solution per sentence, regardless of the number of satellites.
        for satellite in observations[1:]:
            for field in ("pdop", "hdop", "vdop"):
                satellite.pop(field)
        return topic, observations or [base]
    else:
        fields = parts[4:]
        signal = fields.pop() if len(fields) % 4 == 1 else None
        if len(fields) % 4 or len(fields) > 16:
            raise ValueError("GSV fields")
        base.update(
            t=index,
            signal_id=signal or None,
            satellites_visible=int(parts[3]) if parts[3] else None,
        )
        if signal and not re.fullmatch(r"[0-9A-Fa-f]", signal):
            raise ValueError("invalid signal ID")
        satellites = [
            base
            | {
                "satellite": fields[i],
                "cn0_dbhz": number(fields[i + 3]),
                "elevation_deg": number(fields[i + 1]),
                "azimuth_deg": number(fields[i + 2]),
            }
            for i in range(0, len(fields), 4)
            if fields[i]
        ]
        for satellite in satellites[1:]:
            satellite.pop("satellites_visible")
        return topic, satellites or [base]
    return topic, [base]

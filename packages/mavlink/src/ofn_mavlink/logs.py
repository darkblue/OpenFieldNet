"""Bounded offline flight and experiment log access using upstream decoders."""

import json
import math
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from struct import error as StructError
from typing import Any, Literal, Protocol
from uuid import UUID

Format = Literal["ulog", "dataflash", "tlog", "event", "truth", "video"]
MAX_BYTES = 8 * 1024 * 1024
MAX_POINTS = 20000


@dataclass(frozen=True)
class Point:
    topic: str
    seconds: float | None
    fields: dict[str, Any]


@dataclass(frozen=True)
class Parsed:
    points: list[Point]
    basis: str
    firmware: str | None = None
    coordinate_frame: str | None = None
    issues: tuple[str, ...] = ()


class LogProvider(Protocol):
    def read(self, path: Path) -> Parsed: ...


def serializable(value: Any) -> Any:
    if hasattr(value, "tolist"):
        value = value.tolist()
    if isinstance(value, dict):
        return {str(key): serializable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [serializable(item) for item in value]
    if isinstance(value, bytes):
        return value.hex()
    return None if isinstance(value, float) and not math.isfinite(value) else value


class ULogProvider:
    def read(self, path: Path) -> Parsed:
        from pyulog import ULog  # type: ignore[import-untyped]

        document = ULog(str(path))
        points: list[Point] = []
        for entry in document.data_list:
            timestamps = entry.data.get("timestamp")
            if timestamps is None:
                continue
            # Cap individual topics so fast sensor streams do not hide later topics.
            stride = max(1, math.ceil(len(timestamps) / 300))
            for idx in range(0, len(timestamps), stride):
                fields = {
                    key: value[idx] for key, value in entry.data.items() if key != "timestamp"
                }
                points.append(
                    Point(
                        f"{entry.name}/{entry.multi_id}",
                        float(timestamps[idx]) / 1e6,
                        serializable(fields),
                    )
                )
                if len(points) >= MAX_POINTS:
                    break
            if len(points) >= MAX_POINTS:
                break
        firmware = document.msg_info_dict.get("ver_sw_release") or document.msg_info_dict.get(
            "ver_sw"
        )
        issues = ("reported_file_corruption",) if document.file_corruption else ()
        return Parsed(points, "flight_boot", str(firmware) if firmware else None, issues=issues)


class MAVLogProvider:
    def __init__(self, dataflash: bool):
        self.dataflash = dataflash

    def read(self, path: Path) -> Parsed:
        from pymavlink import DFReader, mavutil  # type: ignore[import-untyped]

        log = (
            DFReader.DFReader_binary(str(path), zero_time_base=True)
            if self.dataflash
            else mavutil.mavlogfile(str(path), robust_parsing=True)
        )
        points: list[Point] = []
        firmware = None
        errors = 0
        try:
            for _ in range(MAX_POINTS):
                message = log.recv_msg()
                if message is None:
                    break
                topic = message.get_type()
                if topic == "BAD_DATA":
                    errors += 1
                    continue
                fields = message.to_dict()
                fields.pop("mavpackettype", None)
                if self.dataflash:
                    boot = fields.get("TimeUS")
                    seconds = float(boot) / 1e6 if isinstance(boot, (float, int)) else None
                    if topic == "MSG" and str(fields.get("Message", "")).startswith("Ardu"):
                        firmware = str(fields["Message"])
                else:
                    seconds = getattr(message, "_timestamp", None)
                points.append(Point(topic, seconds, serializable(fields)))
        finally:
            log.close()
        issues = ("invalid_records",) if errors else ()
        basis = "flight_boot" if self.dataflash else "receiver_utc_unverified"
        return Parsed(points, basis, firmware, issues=issues)


class JSONProvider:
    def __init__(self, format: Literal["event", "truth", "video"]):
        self.format = format

    def read(self, path: Path) -> Parsed:
        document = json.loads(path.read_bytes())
        if not isinstance(document, list) or any(not isinstance(row, dict) for row in document):
            raise ValueError("Expected an array of logged objects")
        basis = {
            "event": "receiver_utc_unverified",
            "truth": "simulation",
            "video": "presentation",
        }[self.format]
        points = []
        for row in document[:MAX_POINTS]:
            at = row.get("time_s")
            seconds = float(at) if isinstance(at, (float, int)) and math.isfinite(at) else None
            points.append(Point(str(row.get("topic", self.format)), seconds, serializable(row)))
        return Parsed(points, basis)


PROVIDERS: dict[Format, LogProvider] = {
    "ulog": ULogProvider(),
    "dataflash": MAVLogProvider(True),
    "tlog": MAVLogProvider(False),
    "event": JSONProvider("event"),
    "truth": JSONProvider("truth"),
    "video": JSONProvider("video"),
}


def scan(path: Path, format: Format, identifier: UUID, experiment: str, vehicle: str, source: str):
    if not 0 < path.stat().st_size <= MAX_BYTES:
        raise ValueError("Log must be between 1 byte and 8 MiB")
    digest = sha256(path.read_bytes()).hexdigest()
    try:
        result = PROVIDERS[format].read(path)
        points, issues = result.points, result.issues
        status = "partial" if issues else ("parsed" if points else "invalid")
    except (ValueError, OSError, KeyError, IndexError, EOFError, TypeError, StructError):
        result = Parsed([], "unknown")
        points, issues, status = [], ("malformed_or_unsupported",), "invalid"
    topics: dict[str, set[str]] = {}
    counts: dict[str, int] = {}
    for point in points:
        topics.setdefault(point.topic, set()).update(point.fields)
        counts[point.topic] = counts.get(point.topic, 0) + 1
    return {
        "log_id": str(identifier),
        "experiment_id": experiment,
        "vehicle_id": vehicle,
        "source_id": source,
        "format": format,
        "firmware_version": result.firmware,
        "schema_version": 1,
        "timestamp_basis": result.basis,
        "coordinate_frame": result.coordinate_frame,
        "data_provenance": {
            "ulog": "IMPORTED_FLIGHT_LOG",
            "dataflash": "IMPORTED_FLIGHT_LOG",
            "tlog": "IMPORTED_RECEIVER_LOG",
            "event": "IMPORTED_EVENT",
            "truth": "REPORTED_SIMULATION_GROUND_TRUTH",
            "video": "IMPORTED_VIDEO_METADATA",
        }[format],
        "file_hash": digest,
        "parsing_status": status,
        "issues": list(issues),
        "topics": [
            {"name": topic, "fields": sorted(cols), "sample_count": counts[topic]}
            for topic, cols in sorted(topics.items())
        ],
        "points": points,
    }

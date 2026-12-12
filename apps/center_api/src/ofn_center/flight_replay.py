"""Build bounded playback tracks from archived observations, clocks and parsed logs."""

import json
import math
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

from ofn_mavlink.alignment import Anchor, align
from pydantic import BaseModel, ConfigDict, Field

POINT_LIMIT = 500
DEMO_FILE = Path("fixtures/flight-review/demo.json")
DEMO_ID = "synthetic-flight-demo"


class FlightSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(min_length=1, max_length=80)
    device: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.-]{1,48}$")] = "sim-01"
    compare_logs: list[UUID] = Field(default_factory=list, max_length=3)
    anchors: list[Anchor] = Field(default_factory=list, max_length=4)


def finite(value: Any) -> float | None:
    if type(value) in (int, float) and -1e20 <= value <= 1e20 and math.isfinite(value):
        return float(value)
    return None


def utc_seconds(value: Any) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        at = datetime.fromisoformat(value)
        return at.timestamp() if at.utcoffset() is not None else None
    except (ValueError, OverflowError, OSError):
        return None


def position(lon, lat, altitude=None, datum=None) -> dict | None:
    x, y = finite(lon), finite(lat)
    if x is None or y is None or not -180 <= x <= 180 or not -90 <= y <= 90:
        return None
    return {
        "lon": x,
        "lat": y,
        "alt_m": finite(altitude),
        "altitude_datum": datum,
        "crs": "EPSG:4326",
    }


def measured_pose(fields: dict) -> dict:
    raw = fields.get("position")
    geo = None
    if isinstance(raw, dict) and fields.get("position_valid") is True:
        geo = position(
            raw.get("longitude_deg"),
            raw.get("latitude_deg"),
            raw.get("altitude_m"),
            "source_unspecified",
        )
    return {
        "position": geo,
        "height_agl_m": finite(raw.get("height_agl_m")) if geo and isinstance(raw, dict) else None,
        "speed_mps": finite(fields.get("speed_mps")),
        "roll_deg": finite(fields.get("roll_deg")),
        "pitch_deg": finite(fields.get("pitch_deg")),
        "yaw_deg": finite(fields.get("heading_deg")),
    }


def log_pose(format_name: str, topic: str, fields: dict) -> dict:
    if format_name == "ulog" and topic.startswith("vehicle_global_position/"):
        return {
            "position": position(fields.get("lon"), fields.get("lat"), fields.get("alt"), "MSL")
        }
    if format_name == "ulog" and topic.startswith("vehicle_local_position/"):
        velocity = [finite(fields.get(key)) for key in ("vx", "vy")]
        return {
            "speed_mps": math.hypot(velocity[0], velocity[1])
            if velocity[0] is not None and velocity[1] is not None
            else None
        }
    if format_name == "ulog" and topic.startswith("vehicle_attitude/"):
        values = [finite(fields.get(f"q[{index}]")) for index in range(4)]
        if any(value is None for value in values):
            return {}
        w, x, y, z = (value for value in values if value is not None)
        norm = math.hypot(w, x, y, z)
        if not norm:
            return {}
        w, x, y, z = w / norm, x / norm, y / norm, z / norm
        return {
            "roll_deg": math.degrees(math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y))),
            "pitch_deg": math.degrees(math.asin(max(-1.0, min(1.0, 2 * (w * y - z * x))))),
            "yaw_deg": math.degrees(math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))),
        }
    gps_confirmed = topic == "GPS_RAW_INT" and (finite(fields.get("fix_type")) or 0) >= 3
    if format_name == "tlog" and (topic == "GLOBAL_POSITION_INT" or gps_confirmed):
        lon, lat, alt = (finite(fields.get(key)) for key in ("lon", "lat", "alt"))
        v_x, v_y = (finite(fields.get(key)) for key in ("vx", "vy"))
        gps_speed = finite(fields.get("vel")) if gps_confirmed else None
        return {
            "position": position(
                lon / 1e7, lat / 1e7, alt / 1e3 if alt is not None else None, "MSL"
            )
            if lon is not None and lat is not None
            else None,
            "speed_mps": math.hypot(v_x, v_y) / 100
            if v_x is not None and v_y is not None
            else gps_speed / 100
            if gps_speed is not None and gps_speed != 65535
            else None,
        }
    if format_name == "dataflash" and topic == "GPS" and (finite(fields.get("Status")) or 0) >= 3:
        return {
            "position": position(fields.get("Lng"), fields.get("Lat"), fields.get("Alt"), "MSL"),
            "speed_mps": finite(fields.get("Spd")),
        }
    if (format_name, topic) in {("tlog", "ATTITUDE"), ("dataflash", "ATT")}:
        out = {}
        for key in ("roll", "pitch", "yaw"):
            value = finite(fields.get(key if format_name == "tlog" else key.title()))
            if value is not None:
                out[key + "_deg"] = math.degrees(value) if format_name == "tlog" else value
        return out
    if format_name == "event":
        return measured_pose(fields)
    return {}


def row(topic: str, fields: dict, seconds=None, at=None, pose=None) -> dict:
    return {
        "topic": topic,
        "fields": fields,
        "original_seconds": seconds,
        "original_at": at,
        "pose": pose if pose is not None else {},
    }


def track(
    key: str,
    kind: str,
    label: str,
    basis: str,
    provenance: str,
    rows: list[dict],
    *,
    local: bool = False,
    frame: str | None = None,
    total: int | None = None,
) -> dict:
    return {
        "key": key,
        "kind": kind,
        "label": label,
        "basis": basis,
        "provenance": provenance,
        "frame": frame,
        "local_clock": local,
        "source_count": len(rows) if total is None else total,
        "rows": rows,
    }


def log_track(report: dict, local: bool) -> dict:
    points = report["points"]
    format_name = report["format"]
    rows = [
        row(
            point["topic"],
            point["fields"],
            finite(point.get("seconds")),
            pose=log_pose(format_name, point["topic"], point["fields"]),
        )
        for point in points
    ]
    return track(
        report["log_id"],
        "log",
        report["source_id"] + " · " + format_name,
        report["timestamp_basis"],
        report["data_provenance"],
        rows,
        local=local,
        frame=report.get("coordinate_frame"),
    )


def thin(rows: list[dict]) -> list[dict]:
    if len(rows) <= POINT_LIMIT:
        return rows
    if any(r["pose"] for r in rows):
        # Preserve plotted domains proportionally across topics before global thinning.
        groups: dict[str, list[dict]] = {}
        for point in rows:
            group = point["topic"] if point["pose"] else ""
            groups.setdefault(group, []).append(point)
        distinct = list(groups.values())
        if 1 < len(distinct) <= 32:
            chosen: list[dict] = []
            for group in distinct:
                budget = min(len(group), max(2, POINT_LIMIT // len(distinct)))
                chosen.extend(
                    group[round(i * (len(group) - 1) / max(1, budget - 1))] for i in range(budget)
                )
            return sorted(chosen, key=sort_key)
    return [rows[round(i * (len(rows) - 1) / (POINT_LIMIT - 1))] for i in range(POINT_LIMIT)]


def sort_key(item: dict) -> tuple[bool, float]:
    value = item["timeline_s"]
    native = item["original_seconds"]
    return (value is None, value if value is not None else native or 0)


def build(master: dict, tracks: list[dict], anchors: list[Anchor]) -> dict:
    def meta(source: dict) -> dict:
        return {"log_id": source["key"], "timestamp_basis": source["basis"]}

    result = []
    first, last, reference_start = None, None, None
    for source in tracks:
        reference = source["local_clock"] and source["basis"] != "unknown"
        anchor = next(
            (
                item
                for item in anchors
                if item.source_log_id == source["key"] and item.target_log_id == master["log_id"]
            ),
            None,
        )
        alignment = "reference" if reference else "unrelated"
        low = anchor is not None and anchor.uncertainty_seconds > master.get(
            "time_limit_s", float("inf")
        )
        rows = []
        aligned_start, aligned_end = None, None
        for sample in source["rows"]:
            seconds = sample["original_seconds"]
            output = None
            if reference:
                output = seconds
            elif seconds is not None and anchor is not None and not low:
                mapped = align(seconds, meta(source), master, anchor)
                output = finite(mapped["seconds"])
                if output is not None:
                    alignment = "anchored"
            if output is not None:
                first = output if first is None else min(first, output)
                last = output if last is None else max(last, output)
                aligned_start = output if aligned_start is None else min(aligned_start, output)
                aligned_end = output if aligned_end is None else max(aligned_end, output)
                if reference:
                    reference_start = (
                        output if reference_start is None else min(reference_start, output)
                    )
            rows.append({**sample, "timeline_s": output})
        rows.sort(key=sort_key)
        visible = thin(rows)
        result.append(
            {
                **{
                    key: value
                    for key, value in source.items()
                    if key not in {"rows", "local_clock"}
                },
                "alignment": alignment,
                "low_confidence": low,
                "aligned_start_s": aligned_start,
                "aligned_end_s": aligned_end,
                "uncertainty_s": anchor.uncertainty_seconds
                if anchor and (alignment == "anchored" or low)
                else None,
                "anchor_provenance": anchor.provenance
                if anchor and (alignment == "anchored" or low)
                else None,
                "rows": visible,
                "sampled": len(rows) > len(visible),
            }
        )
    return {
        "mode": "REPLAY",
        "master": master,
        "reference_start_s": reference_start,
        "start_s": first,
        "end_s": last,
        "tracks": result,
    }


def center_tracks(app, device: str) -> list[dict]:
    from sqlalchemy import select

    from .observations import history as observations
    from .op_tables import audit
    from .risk_events import history as risks
    from .station_membership import topology
    from .video_records import history as marks

    store = app.state.store

    def stamped(topic: str, records: list[dict], column: str, pose=False) -> list[dict]:
        return [
            row(
                topic,
                entry,
                utc_seconds(entry.get(column)),
                entry.get(column),
                measured_pose(entry) if pose else None,
            )
            for entry in records
        ]

    with store.engine.connect() as connection:
        audit_rows = [
            dict(item)
            for item in connection.execute(
                select(audit)
                .where(audit.c.device_id == device)
                .order_by(audit.c.id.desc())
                .limit(60)
            ).mappings()
        ]
        topology_rows = [
            dict(item)
            for item in connection.execute(
                select(topology).order_by(topology.c.id.desc()).limit(80)
            ).mappings()
        ]
    archive = app.state.station_archive
    reception = [
        entry
        for entry in archive.summary(80)["records"]
        if (
            entry.get("event", {}).get("source") == device
            or entry.get("event", {}).get("vehicle_id") == device
            or device in {"arducopter", "px4-sih"}
            and entry.get("event", {}).get("backend") == device
        )
    ]
    return [
        track(
            "center-telemetry",
            "telemetry",
            "中心遥测",
            "utc",
            "center_receive_clock",
            stamped("telemetry", store.history(device), "received_at", True),
            local=True,
            frame="EPSG:4326",
        ),
        track(
            "center-observations",
            "station",
            "站点观测",
            "utc",
            "center_receive_clock",
            stamped("observation", observations(store, device), "receive_timestamp"),
            local=True,
        ),
        track(
            "center-risks",
            "risk",
            "导航质量事件",
            "utc",
            "center_record_clock",
            stamped("navigation", risks(store, device), "recorded_at"),
            local=True,
        ),
        track(
            "center-topology",
            "topology",
            "SITL 拓扑",
            "utc",
            "center_membership_clock",
            stamped("topology", topology_rows, "at"),
            local=True,
            frame="station-local ENU",
        ),
        track(
            "station-local",
            "station",
            "独立站接收",
            "receiver_utc_unverified",
            "station_receiver_clock",
            stamped("receipt", reception, "observed_at"),
        ),
        track(
            "operations-audit",
            "operation",
            "模拟操作审计",
            "receiver_utc_unverified",
            "mixed_center_and_node_clock",
            stamped("audit", audit_rows, "at"),
        ),
        track(
            "video-marks",
            "video",
            "录像人工标记",
            "receiver_utc_unverified",
            "operator_reported_frame_clock",
            stamped("marker", marks(store, device), "frame_at"),
        ),
    ]


def demo() -> dict:
    return json.loads(DEMO_FILE.read_text())


def fixture_tracks(data: dict) -> list[dict]:
    return [
        track(
            source["key"],
            source["kind"],
            source["label"],
            "simulation",
            "paired_synthetic_fixture",
            [
                row(sample["topic"], sample["fields"], sample["time_s"], pose=sample.get("pose"))
                for sample in source["points"]
            ],
            local=True,
            frame=source.get("frame"),
        )
        for source in data["tracks"]
    ]


def experiment_tracks(report: dict, device: str) -> list[dict]:
    truth = [
        row(
            "truth",
            item,
            item["simulation_time_s"],
            pose={
                "position": position(
                    item["pose"]["longitude_deg"], item["pose"]["latitude_deg"], None, None
                ),
                **{
                    key: item["pose"].get(key)
                    for key in ("roll_deg", "pitch_deg", "speed_mps", "height_agl_m")
                },
                "yaw_deg": item["pose"].get("heading_deg"),
            },
        )
        for item in report["world"]["ground_truth"]
        if item["device_id"] == device
    ]
    inputs = [
        row("controller-step", item, item["feedback"]["time_s"], item.get("observed_at"))
        for item in report.get("controller_inputs", [])
        if item["device_id"] == device
    ]
    stations = [
        row("station", item, finite(item.get("simulation_time_s")))
        for values in report.get("station_observations", {}).values()
        for item in values
        if item.get("observed_device_id") == device
    ]
    return [
        track(
            "experiment-truth",
            "truth",
            "仿真实验真值快照",
            "simulation",
            "experiment_archive",
            truth,
            local=True,
            frame=report["world"].get("frame"),
        ),
        track(
            "experiment-input",
            "operation",
            "人工输入记录",
            "simulation",
            "python_lab_feedback",
            inputs,
            local=True,
        ),
        track(
            "experiment-station",
            "station",
            "仿真实验站点",
            "simulation",
            "experiment_archive",
            stations,
            local=True,
        ),
    ]

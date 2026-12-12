"""Offline analysis over a single acquisition clock. No cross-run signal pooling."""

import math
from statistics import fmean, median, pstdev
from uuid import UUID

from ofn_protocol.ground import GroundRun, Observation

from .flight_replay import finite, log_pose, row, track

GROUPS = {
    "navigation": [
        "ground_mps",
        "air_mps",
        "altitude_m",
        "heading_deg",
        "course_deg",
        "roll_deg",
        "pitch_deg",
        "yaw_deg",
    ],
    "gnss": [
        "fix",
        "satellites_used",
        "satellites_visible",
        "hdop",
        "vdop",
        "accuracy_m",
        "horizontal_accuracy_m",
        "vertical_accuracy_m",
        "satellite",
        "constellation",
        "cn0_dbhz",
    ],
    "receiver": ["receiver_rssi", "lq_pct", "snr_db", "receiver_status", "failsafe"],
    "network": [
        "network_rssi",
        "network_status",
        "rtt_ms",
        "received",
        "missing",
        "duplicates",
        "reordered",
        "aoi_ms",
        "queued",
    ],
    "resources": ["cpu_pct", "rss_bytes", "temperature_c", "storage_bytes"],
}


def statistics(values: list) -> dict:
    ordered = sorted(value for value in values if value is not None)
    size = len(ordered)
    result: dict = {
        "count": size,
        "valid_ratio": size / len(values),
        "missing_ratio": 1 - size / len(values),
    }
    if size and isinstance(ordered[0], str):
        from collections import Counter

        result["categories"] = dict(Counter(ordered))
    if size and isinstance(ordered[0], (float, int)):
        result.update(
            mean=fmean(ordered),
            median=median(ordered),
            minimum=ordered[0],
            maximum=ordered[-1],
            p5=ordered[math.ceil(0.05 * size) - 1],
            p95=ordered[math.ceil(0.95 * size) - 1],
            stddev=pstdev(ordered),
        )
    return result


def distance(a: Observation, b: Observation) -> float:
    if a.lat is None or b.lat is None or a.lon is None or b.lon is None:
        return 0
    lat1, lat2 = map(math.radians, (a.lat, b.lat))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(math.radians(a.lon - b.lon) / 2) ** 2
    )
    return 12_742_000 * math.asin(math.sqrt(min(1, h)))


def analyze(run: GroundRun) -> dict:
    records = run.observations
    previous = None
    points = []
    metres = stopped = 0.0
    segment = 0
    for index, item in enumerate(records):
        flags = []
        if index == 0:
            flags.append("START")
        if index == len(records) - 1:
            flags.append("END")
        if item.event:
            flags.append(item.event)
        if item.note and not item.event:
            flags.append("NOTE")
        if item.valid is not True:
            flags.append("NO_POSITION")
        if item.missing or item.network_status in {"DISCONNECTED", "DEGRADED"}:
            flags.append("NETWORK")
        if item.failsafe or item.receiver_status in {"DISCONNECTED", "DEGRADED"}:
            flags.append("RECEIVER")
        if item.ground_mps == 0 and (not previous or previous.ground_mps != 0):
            flags.append("STOP")
        if previous:
            dt = item.t - previous.t
            if previous.fix != item.fix:
                flags.append("FIX_CHANGE")
            if previous.network_status != item.network_status:
                flags.append("CONNECTION_CHANGE")
            if previous.receiver_status != item.receiver_status:
                flags.append("RECEIVER_CHANGE")
            if dt > run.gap_s:
                flags.append("GAP")
            if (
                previous.valid is not True
                or item.valid is not True
                or "GAP" in flags
                or "RESTART" in flags
            ):
                segment += 1
            else:
                metres += distance(previous, item)
                if previous.ground_mps == item.ground_mps == 0:
                    stopped += dt
        points.append(
            item.model_dump(exclude_none=True)
            | {"i": index, "segment": segment, "flags": list(dict.fromkeys(flags))}
        )
        previous = item
    stats = {
        key: statistics([getattr(item, key) for item in records])
        for keys in GROUPS.values()
        for key in keys
    }
    stats["position_valid"] = statistics(
        [int(item.valid) if item.valid is not None else None for item in records]
    )
    return {
        "points": points,
        "stats": stats,
        "duration_s": records[-1].t - records[0].t,
        "distance_m": metres,
        "stopped_s": stopped,
        "samples": len(records),
        "valid_positions": sum(item.valid is True for item in records),
    }


def overview(points: list[dict], budget: int = 500) -> list[dict]:
    stride = max(1, math.ceil(len(points) / budget))
    boundaries: set[int] = set()
    if stride > 1:
        for i in range(1, len(points)):
            if points[i].keys() != points[i - 1].keys():
                boundaries.update((i - 1, i))
    # Keep both sides of every break and every flag, including dense exception runs.
    return [
        p
        for i, p in enumerate(points)
        if i % stride == 0
        or i in boundaries
        or p["flags"]
        or (i and points[i - 1]["flags"])
        or (i + 1 < len(points) and points[i + 1]["flags"])
    ]


def replay_track(meta: dict, points: list[dict]) -> dict:
    rows = [row("ground", p, p["t"], p.get("timestamp")) for p in overview(points)]
    return track(
        "ground-" + meta["session"],
        "ground",
        meta["hardware"],
        meta["basis"],
        meta["kind"],
        rows,
        local=meta["basis"] != "unknown",
        frame="EPSG:4326",
        total=len(points),
    )


def from_log(report: dict, session: UUID) -> GroundRun:
    format_name = report["format"]
    topics = {
        "ulog": ["vehicle_global_position/0"],
        "dataflash": ["GPS"],
        "tlog": ["GLOBAL_POSITION_INT", "GPS_RAW_INT"],
    }
    selected = next(
        (
            topic
            for topic in topics.get(format_name, [])
            if any(p["topic"] == topic for p in report["points"])
        ),
        None,
    )
    if not selected:
        raise ValueError("no supported geographic topic")
    records = []
    for point in report["points"]:
        if point["topic"] != selected:
            continue
        t = finite(point.get("seconds"))
        if t is None:
            raise ValueError("missing source time")
        fields = point["fields"]
        pose = log_pose(format_name, selected, fields)
        geo = pose.get("position") or {}
        fix = fields.get("fix_type", fields.get("Status"))
        used = fields.get("NSats") if selected == "GPS" else None
        gps = selected == "GPS_RAW_INT"

        def scaled(key: str, scale: float, missing: int, fields=fields, gps=gps) -> float | None:
            value = finite(fields.get(key))
            return value / scale if gps and value is not None and value != missing else None

        records.append(
            Observation(
                t=t,
                lat=geo.get("lat"),
                lon=geo.get("lon"),
                valid=bool(geo),
                ground_mps=pose.get("speed_mps"),
                altitude_m=geo.get("alt_m"),
                fix=str(fix) if fix is not None else None,
                satellites_used=used,
                hdop=scaled("eph", 100, 65535) if gps else fields.get("HDop"),
                vdop=scaled("epv", 100, 65535),
                horizontal_accuracy_m=scaled("h_acc", 1000, 0),
                vertical_accuracy_m=scaled("v_acc", 1000, 0),
                course_deg=scaled("cog", 100, 65535),
                satellites_visible=fields.get("satellites_visible")
                if gps and fields.get("satellites_visible") != 255
                else None,
            )
        )
    return GroundRun.model_validate(
        {
            "schema_version": 1,
            "session": session,
            "experiment": report["log_id"],
            "kind": "RECORDED_DATA",
            "original_experiment": report.get("experiment_id"),
            "original_source": report.get("source_id"),
            "source": format_name,
            "hardware": report["vehicle_id"],
            "firmware": report.get("firmware_version"),
            "environment": "UNKNOWN",
            "basis": report["timestamp_basis"],
            "altitude_reference": "MSL",
            "log_sha256": report["file_hash"],
            "gap_s": 5,
            "observations": records,
        }
    )

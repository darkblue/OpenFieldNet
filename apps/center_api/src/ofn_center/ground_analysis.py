"""Offline analysis over a single acquisition clock. No cross-run signal pooling."""

import math
from collections import Counter
from statistics import fmean, median, pstdev
from uuid import NAMESPACE_URL, UUID, uuid5

from ofn_protocol.ground import GroundRun, Observation
from ofn_protocol.lineage import lineage
from ofn_protocol.time_evidence import reference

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
        "signal_id",
        "elevation_deg",
        "azimuth_deg",
        "pdop",
        "sigma_lat_m",
        "sigma_lon_m",
        "sigma_alt_m",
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
        "rx_bytes",
        "tx_bytes",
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
    "resources": [
        "disk_free_bytes",
        "peak_rss_kib",
        "cpu_pct",
        "rss_bytes",
        "temperature_c",
        "storage_bytes",
    ],
}


def statistics(values: list, *, histogram: bool = False) -> dict:
    ordered = sorted(value for value in values if value is not None)
    size = len(ordered)
    result: dict = {
        "count": size,
        "valid_ratio": size / len(values),
        "missing_ratio": 1 - size / len(values),
    }
    if size and isinstance(ordered[0], str):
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
        if not histogram:
            return result
        width = ordered[-1] - ordered[0]
        bins = [0] * 10
        for v in ordered:
            bins[min(9, int(10 * (v - ordered[0]) / (width or 1)))] += 1
        result["bins"] = bins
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
    timed_segment = 0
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
        if item.valid is False or (
            item.valid is None and (item.lat is not None or item.lon is not None)
        ):
            flags.append("NO_POSITION")
        if item.quality in {"INVALID", "NO_FIX", "DEGRADED"}:
            flags.append("GNSS")
        if item.clock is not None:
            flags.append("CLOCK")
        if item.event == "CLOCK_CHANGE":
            flags.append("GAP")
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
            if run.basis != "unknown" and dt > run.gap_s:
                flags.append("GAP")
            if run.basis == "unknown" or "GAP" in flags or "RESTART" in flags:
                timed_segment += 1
            if (
                run.basis == "unknown"
                or previous.valid is not True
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
            item.model_dump(mode="json", exclude_none=True)
            | {
                "i": index,
                "time_segment": timed_segment,
                "segment": segment,
                "flags": list(dict.fromkeys(flags)),
            }
        )
        if run.anchors:
            points[-1]["reference"] = reference(
                item.t, run.basis, run.anchors, run.boot_session, run.time_limit_s
            )
        previous = item
    stats = {
        key: statistics([getattr(item, key) for item in records], histogram=True)
        for keys in GROUPS.values()
        for key in keys
    }
    stats["position_valid"] = statistics(
        [int(item.valid) if item.valid is not None else None for item in records]
    )
    return {
        "points": points,
        "stats": stats,
        "duration_s": records[-1].t - records[0].t if run.basis != "unknown" else None,
        "distance_m": metres,
        "stopped_s": stopped,
        "samples": len(records),
        "anomalies": sum(
            bool(
                set(p["flags"])
                & {"NO_POSITION", "GNSS", "NETWORK", "RECEIVER", "RESTART", "ALERT", "GAP"}
            )
            for p in points
        ),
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


def topic_groups(report: dict) -> dict[tuple[str, int], list]:
    groups: dict[tuple[str, int], list] = {}
    epochs: Counter[str] = Counter()
    previous: dict = {}
    supported = {
        "ulog": {
            "vehicle_global_position",
            "vehicle_local_position",
            "vehicle_attitude",
            "airspeed",
            "vehicle_status",
            "vehicle_gps_position",
            "sensor_gps",
            "input_rc",
            "event",
        },
        "dataflash": {"GPS", "ATT", "ARSP", "EV", "MODE", "ERR", "MSG", "RSSI", "RCIN"},
        "tlog": {
            "GPS_RAW_INT",
            "GLOBAL_POSITION_INT",
            "VFR_HUD",
            "ATTITUDE",
            "SYSTEM_TIME",
            "HEARTBEAT",
            "RC_CHANNELS",
            "STATUSTEXT",
            "SYS_STATUS",
        },
    }
    for i, item in enumerate(report["points"]):
        name = item["topic"]
        if name.split("/")[0] not in supported.get(report["format"], set()):
            continue
        fields = item["fields"]
        boot = finite(fields.get("time_boot_ms"))
        t = finite(item.get("seconds"))
        if name in previous:
            last, old = previous[name]
            if (
                (t is None) != (last is None)
                or (t is not None and last is not None and t < last)
                or (boot is not None and old is not None and boot < old)
            ):
                epochs[name] += 1
        previous[name] = t, boot
        groups.setdefault((name, epochs[name]), []).append((i, item))
    return groups


def project(format_name: str, topic: str, i: int, item: dict) -> Observation:
    fields = item["fields"]
    pose = log_pose(format_name, topic, fields)
    geo = pose.get("position") or {}
    kind = topic.split("/")[0]
    fix = finite(fields.get("Status" if kind == "GPS" else "fix_type"))
    valid = None
    if kind in {"GPS", "GPS_RAW_INT", "sensor_gps", "vehicle_gps_position"} and fix is not None:
        valid = fix >= 3 if fix in range(9) else None
    if kind == "vehicle_global_position" and fields.get("lat_lon_valid") in (True, False):
        valid = bool(fields["lat_lon_valid"])

    def get(key: str, scale: float = 1, missing: tuple = ()):
        value = finite(fields.get(key))
        return value / scale if value is not None and value not in missing else None

    data = {
        "t": item.get("seconds") if finite(item.get("seconds")) is not None else i,
        "raw_index": i,
        "lat": geo.get("lat"),
        "lon": geo.get("lon"),
        "altitude_m": geo.get("alt_m"),
        "ground_mps": pose.get("speed_mps"),
        "fix": str(int(fix)) if fix is not None else None,
    }
    for key in ("roll_deg", "pitch_deg", "yaw_deg"):
        data[key] = pose.get(key)
    for key, column in (
        ("time_unix_usec", "time_unix_usec"),
        ("time_boot_ms", "time_boot_ms"),
        ("TimeUS", "source_time_us"),
        ("time_utc_usec", "time_unix_usec"),
        ("GMS", "time_gps_ms"),
        ("GWk", "gps_week"),
    ):
        n = fields.get(key)
        if type(n) is int and 0 <= n <= 2**53 - 1 and (n or column != "time_unix_usec"):
            data[column] = n
    if kind == "GPS_RAW_INT":
        data.update(
            hdop=get("eph", 100, (65535,)),
            vdop=get("epv", 100, (65535,)),
            horizontal_accuracy_m=get("h_acc", 1000, (0,)),
            vertical_accuracy_m=get("v_acc", 1000, (0,)),
            course_deg=get("cog", 100, (65535,)),
            satellites_visible=get("satellites_visible", 1, (255,)),
        )
    if kind == "GPS":
        data.update(hdop=get("HDop"), satellites_used=get("NSats"), course_deg=get("GCrs"))
    if kind in {"sensor_gps", "vehicle_gps_position"}:
        new = "latitude_deg" in fields
        data.update(
            lat=get("latitude_deg") if new else get("lat", 1e7),
            lon=get("longitude_deg") if new else get("lon", 1e7),
            altitude_m=get("altitude_msl_m") if new else get("alt", 1000),
            ground_mps=get("vel_m_s") if fields.get("vel_ned_valid") else None,
            hdop=get("hdop"),
            vdop=get("vdop"),
            horizontal_accuracy_m=get("eph"),
            vertical_accuracy_m=get("epv"),
            satellites_used=get("satellites_used"),
        )
    if kind == "VFR_HUD":
        data.update(
            ground_mps=get("groundspeed"),
            air_mps=get("airspeed"),
            heading_deg=get("heading"),
            altitude_m=get("alt"),
        )
    if kind == "ARSP":
        data.update(air_mps=get("Airspeed"))
    if kind == "airspeed":
        data.update(air_mps=get("true_airspeed_m_s"))
    if kind == "RC_CHANNELS":
        data.update(receiver_rssi=get("rssi", 1, (255,)))
    if kind == "input_rc":
        data.update(receiver_rssi=get("rssi", 1, (-1, 255)))
    if kind == "RSSI":
        data.update(receiver_rssi=get("RXRSSI"))
    for key in ("nav_state", "system_status", "ModeNum", "Id", "ECode", "severity", "id"):
        if type(fields.get(key)) is int and fields[key] >= 0:
            data["state_code"] = str(fields[key])
            break
    if kind in {"event", "EV", "ERR", "MSG", "MODE", "STATUSTEXT"}:
        data["event"] = "ALERT" if kind == "ERR" else "PHASE"
    if valid and (data.get("lat") is None or data.get("lon") is None):
        valid = None
    data["valid"] = valid
    if fix is not None and fix in range(9):
        data["quality"] = "FIX_RECORDED" if fix >= 3 else "DEGRADED" if fix == 2 else "NO_FIX"
    return Observation.model_validate(data)


def from_log(report: dict, session: UUID, topic: str | None = None, epoch: int = 0) -> GroundRun:
    groups = topic_groups(report)
    defaults = ["vehicle_global_position/0", "GPS", "GLOBAL_POSITION_INT", "GPS_RAW_INT"]
    selected = topic or next((name for name in defaults if (name, epoch) in groups), None)
    if not selected or (selected, epoch) not in groups:
        raise ValueError("topic not present")
    rows = groups[selected, epoch]
    records = [project(report["format"], selected, i, item) for i, item in rows]
    if epoch:
        records[0].event = "CLOCK_CHANGE"
    experiment = report["experiment_id"]
    try:
        key = UUID(experiment)
    except ValueError:
        key = uuid5(NAMESPACE_URL, "ofn:log:" + experiment)
    source = {
        k: report.get(k)
        for k in ("experiment_id", "source_id", "vehicle_id", "format", "firmware_version")
    }
    trace = lineage(report["file_hash"], source, selected, epoch)
    if selected == next((name for name in defaults if (name, 0) in groups), None) and epoch == 0:
        trace["session"] = session
    return GroundRun.model_validate(
        {
            **trace,
            "schema_version": 1,
            "experiment": key,
            "kind": "RECORDED_DATA",
            "original_experiment": experiment,
            "original_source": report["source_id"],
            "source": report["format"],
            "hardware": report["vehicle_id"],
            "firmware": report.get("firmware_version"),
            "environment": "UNKNOWN",
            "basis": report["timestamp_basis"]
            if rows[0][1].get("seconds") is not None
            else "unknown",
            "altitude_reference": "MSL"
            if selected.split("/")[0]
            in {
                "GPS",
                "GPS_RAW_INT",
                "vehicle_global_position",
                "vehicle_gps_position",
                "sensor_gps",
                "GLOBAL_POSITION_INT",
                "VFR_HUD",
            }
            else "UNKNOWN",
            "receiver_unit": "raw"
            if any(p.receiver_rssi is not None for p in records)
            else "UNKNOWN",
            "gap_s": 5,
            "observations": records,
        }
    )

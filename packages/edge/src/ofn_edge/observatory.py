"""Bounded recorder snapshots for local diagnostics and the existing edge archive."""

from . import acquisition as ac
from . import gnss_store as store
from .protocols import PROTOCOLS
from .provenance import PROCESS

FIELDS = {
    "gnss": frozenset(("lat", "lon", "msl_m", "satellites_used", "hdop")),
    "crsf": frozenset(
        (
            "uplink_rssi1_raw",
            "uplink_rssi2_raw",
            "downlink_rssi_raw",
            "uplink_lq_percent",
            "downlink_lq_percent",
            "uplink_snr_db",
            "downlink_snr_db",
            "active_antenna",
        )
    ),
    "mavlink": frozenset(
        (
            "latitude_deg",
            "longitude_deg",
            "altitude_msl_m",
            "heading_deg",
            "fix_type",
            "roll_deg",
            "pitch_deg",
            "yaw_deg",
            "battery_remaining_pct",
            "battery_voltage_v",
        )
    ),
}
SUMMARY_FIELDS = (
    "bytes_received",
    "bytes_durable",
    "valid_frames",
    "checksum_failures",
    "dropped_bytes",
    "indexed",
    "age_s",
    "last_anomaly",
    "sqlite",
    "free_bytes",
    "storage_metrics",
    "retention",
    "buffered_bytes",
    "buffered_oldest_host_ns",
    "max_read_to_sync_ms",
    "durability_over_5000_ms",
)


def registry() -> dict[str, dict]:
    """Read each private status file independently, with no service-control calls."""
    return {protocol: collector(protocol) for protocol in PROTOCOLS}


def collector(protocol: str) -> dict:
    view = {
        "protocol": protocol,
        "installed": (PROCESS.root / "bin" / f"ofn-{protocol}").is_file(),
        "configured": False,
        "enabled": None,
        "running": None,
        "fresh": False,
        "state": "UNKNOWN",
    }
    try:
        path = ac.config_path(protocol)
        if not path.exists():
            return view
        cfg = ac.load(path, protocol)
        enabled = cfg["receiver"]["enabled"]
        view.update(configured=True, enabled=enabled, node_id=cfg["node_id"])
        if not enabled:
            return view | {"state": "DISABLED", "running": False}
        if not cfg["root"].exists():
            return view | {"state": "WAITING_DEVICE"}
        store.private_directory(cfg["root"])
        doc = ac.snapshot(cfg["root"], protocol)
        fresh = doc.get("fresh") is True and doc.get("config_sha256") == cfg["config_digest"]
        state = doc.get("state", "UNKNOWN")
        if not fresh:
            state = "STALE" if doc.get("session_id") else "UNKNOWN"
        return view | {
            "state": state,
            "running": True if fresh else None,
            "fresh": fresh,
            **{name: doc.get(name) for name in SUMMARY_FIELDS},
            "collector_session": doc.get("session_id"),
            "boot_id": doc.get("boot_id"),
            "software": doc.get("version"),
            "build": doc.get("build"),
            "source_mode": "SYNTHETIC" if doc.get("source") == "SYNTHETIC_PTY" else "LINUX_SERIAL",
            "sample": doc.get("observation_sample") if fresh else None,
            "recovery_counts": doc.get("recovery_counts"),
        }
    except (OSError, ValueError, KeyError, TypeError):
        return view | {"state": "ERROR"}


def sample(protocol, row, values):
    """Preserve meanings and keep channel values, messages and raw bytes local."""
    if protocol not in FIELDS or not row.get("host_utc"):
        return None
    if protocol == "mavlink":
        values = values.get("observation", {}).get("values", {})
    measurements = {
        name: value
        for name, value in values.items()
        if name in FIELDS[protocol] and type(value) in (float, int)
    }
    if not measurements:
        return None
    return {
        "message_type": row["topic"],
        "sequence": row["sequence_number"],
        "host_utc": row["host_utc"],
        "host_monotonic_ns": str(row["monotonic_timestamp_ns"]),
        "timestamp_source": "LINUX_READ",
        "timestamp_uncertainty": None,
        "raw_ref": {
            "segment": row["raw_segment_id"],
            "offset": row["raw_offset"],
            "length": row["raw_length"],
        },
        "quality": "OBSERVED",
        "measurements": measurements,
    }

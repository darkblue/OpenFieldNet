"""Independent read-only link evidence for the standalone Edge wheel."""

from datetime import UTC, datetime
from typing import Literal

State = Literal["OBSERVED_OK", "DEGRADED", "UNAVAILABLE", "STALE", "UNKNOWN"]


def classify(value: str | None) -> State:
    if value in {"CONNECTED", "RECORDING", "REACHABLE", "AVAILABLE"}:
        return "OBSERVED_OK"
    if value in {"DISCONNECTED", "UNREACHABLE", "NOT_AVAILABLE"}:
        return "UNAVAILABLE"
    if value in {"ERROR", "DEGRADED", "STORAGE_BLOCKED", "DEVICE_BUSY", "NO_VALID_FRAMES"}:
        return "DEGRADED"
    if value == "STALE":
        return "STALE"
    return "UNKNOWN"


def build_report(
    collectors: dict,
    hardware: dict,
    center: dict,
    mqtt: str,
    media: dict,
    modem: dict | None = None,
) -> dict:
    rows = []
    for protocol in ("crsf", "mavlink", "gnss"):
        collector = collectors.get(protocol, {})
        sample = collector.get("sample") or {}
        heartbeat = collector.get("heartbeat") if protocol == "mavlink" else None
        stamp = sample.get("host_utc") or (heartbeat or {}).get("observed_at")
        crsf_values = sample.get("measurements", {}) if protocol == "crsf" else {}
        state = classify(collector.get("state"))
        if state == "OBSERVED_OK" and (not collector.get("fresh") or not stamp):
            state = "UNKNOWN"
        # A live stream can contain non-heartbeat traffic. Keep heartbeat evidence separate.
        rows.append(
            {
                "channel": protocol,
                "source": "COLLECTOR",
                "state": state,
                "observed_at": stamp,
                "session": collector.get("collector_session"),
                "samples": collector.get("valid_frames") or 0,
                "heartbeat": heartbeat,
                "mode": collector.get("source_mode", "UNKNOWN"),
                "measurements": {
                    key: value
                    for key, value in crsf_values.items()
                    if key in ("uplink_lq_percent", "uplink_rssi1_raw", "uplink_snr_db")
                    and type(value) is int
                },
            }
        )
    value = hardware.get("value", {}).get("network", [])
    interfaces = value.get("value") if isinstance(value, dict) else value
    interfaces = (
        interfaces if isinstance(interfaces, list) and hardware.get("state") == "AVAILABLE" else []
    )
    interface_types: tuple[tuple[str, str | None], ...] = (
        ("ethernet", "Ethernet"),
        ("wifi", "Wi-Fi"),
        ("cellular", "Cellular"),
        ("ip", None),
    )
    for channel, kind in interface_types:
        group = [
            entry
            for entry in interfaces
            if isinstance(entry, dict) and (kind is None or entry.get("type") == kind)
        ]
        flags = [
            entry.get("ip_observed") if kind is None else entry.get("carrier") for entry in group
        ]
        interface_state: State = (
            "OBSERVED_OK"
            if any(flag in (True, 1) for flag in flags)
            else "UNAVAILABLE"
            if flags and all(flag in (False, 0) for flag in flags)
            else "UNKNOWN"
        )
        rows.append(
            {
                "channel": channel,
                "source": "LOCAL_INTERFACE",
                "state": interface_state,
                "observed_at": hardware.get("observed_at"),
                "samples": len(group),
            }
        )
    rows.extend(
        [
            {
                "channel": "center",
                "source": "HTTPS_PROBE",
                "state": classify(center.get("state")),
                "observed_at": center.get("observed_at"),
                "rtt_ms": center.get("rtt_ms"),
            },
            {
                "channel": "mqtt",
                "source": "BROKER_SESSION",
                "state": classify(mqtt),
                "observed_at": datetime.now(UTC).isoformat() if mqtt != "NOT_CONFIGURED" else None,
            },
            {
                "channel": "media",
                "source": "MEDIA_PROBE",
                "state": classify(media.get("state")),
                "observed_at": media.get("observed_at"),
            },
        ]
    )
    if modem is not None:
        rows.append(
            {
                "channel": "modem",
                "source": "MODEM_MANAGER",
                "state": classify(modem.get("state")),
                "observed_at": modem.get("observed_at"),
                "radio_metrics": modem.get("radio_metrics", {}),
                "rat": modem.get("rat", []),
                "reason": modem.get("reason")
                if modem.get("reason")
                in (
                    "INVALID_MODEM_SELECTOR",
                    "MODEM_METADATA_UNAVAILABLE",
                    "SIGNAL_METRICS_UNAVAILABLE",
                )
                else None,
            }
        )
    for row in rows:
        if isinstance(row.get("observed_at"), datetime):
            row["observed_at"] = row["observed_at"].isoformat()
    return {
        "schema_version": 1,
        "fault_domains": "UNKNOWN",
        "time_basis": "SOURCE_UTC_UNVERIFIED",
        "validity_s": 30,
        "evidence": rows,
    }

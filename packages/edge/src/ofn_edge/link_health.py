"""Independent read-only link evidence. This module has no transport or device writer."""

import re
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

State = Literal["OBSERVED_OK", "DEGRADED", "UNAVAILABLE", "STALE", "UNKNOWN"]
Channel = Literal[
    "crsf",
    "mavlink",
    "gnss",
    "ethernet",
    "wifi",
    "cellular",
    "modem",
    "ip",
    "center",
    "mqtt",
    "media",
]


class Heartbeat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    observed_at: AwareDatetime
    system_id: int = Field(strict=True, ge=1, le=255)
    component_id: int = Field(strict=True, ge=1, le=255)
    autopilot: int = Field(strict=True, ge=0, le=255)
    base_mode: int = Field(strict=True, ge=0, le=255)
    custom_mode: int = Field(strict=True, ge=0, le=4294967295)
    system_status: int = Field(strict=True, ge=0, le=255)

    @property
    def firmware(self) -> str:
        return {3: "ARDUPILOT", 12: "PX4"}.get(self.autopilot, "UNKNOWN")


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel: Channel
    state: State
    source: Literal[
        "COLLECTOR",
        "LOCAL_INTERFACE",
        "HTTPS_PROBE",
        "BROKER_SESSION",
        "MEDIA_PROBE",
        "MODEM_MANAGER",
    ]
    observed_at: AwareDatetime | None = None
    session: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{1,63}$")
    samples: int = Field(default=0, ge=0, lt=2**63)
    rtt_ms: float | None = Field(default=None, ge=0, le=10000)
    heartbeat: Heartbeat | None = None
    mode: Literal["SYNTHETIC", "LINUX_SERIAL", "UNKNOWN"] = "UNKNOWN"
    measurements: dict[Literal["uplink_lq_percent", "uplink_rssi1_raw", "uplink_snr_db"], int] = (
        Field(default_factory=dict)
    )

    rat: list[Literal["5gnr", "lte", "umts", "hspa", "hspa+", "edge", "gprs", "gsm", "evdo"]] = (
        Field(default_factory=list, max_length=9)
    )
    radio_metrics: dict[str, float] = Field(default_factory=dict, max_length=30)
    reason: (
        Literal[
            "INVALID_MODEM_SELECTOR", "MODEM_METADATA_UNAVAILABLE", "SIGNAL_METRICS_UNAVAILABLE"
        ]
        | None
    ) = None

    @model_validator(mode="after")
    def check_source(self):
        expected = (
            "COLLECTOR"
            if self.channel in ("crsf", "mavlink", "gnss")
            else {
                "center": "HTTPS_PROBE",
                "mqtt": "BROKER_SESSION",
                "media": "MEDIA_PROBE",
                "modem": "MODEM_MANAGER",
            }.get(self.channel, "LOCAL_INTERFACE")
        )
        if (
            self.source != expected
            or (self.heartbeat and self.channel != "mavlink")
            or (self.measurements and self.channel != "crsf")
            or (self.rtt_ms is not None and self.channel != "center")
            or ((self.rat or self.radio_metrics or self.reason) and self.channel != "modem")
            or any(
                not re.fullmatch(
                    r"(5g|lte|umts|gsm|cdma|evdo)_(?:(?:rsrp|rssi)_dbm|(?:rsrq|sinr|snr)_db)", key
                )
                or not -250 <= value <= 100
                for key, value in self.radio_metrics.items()
            )
        ):
            raise ValueError("Evidence does not match its channel")
        return self


class LinkReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    fault_domains: Literal["UNKNOWN"] = "UNKNOWN"
    time_basis: Literal["SOURCE_UTC_UNVERIFIED"] = "SOURCE_UTC_UNVERIFIED"
    validity_s: Literal[30] = 30
    evidence: list[Evidence] = Field(max_length=11)

    @model_validator(mode="after")
    def unique_channels(self):
        if len({entry.channel for entry in self.evidence}) != len(self.evidence):
            raise ValueError("Duplicate link channel")
        return self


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


def view(report: LinkReport, captured_at: datetime, now: datetime) -> dict:
    """Re-evaluate the evidence at read time without modifying the stored record."""
    result = report.model_dump(mode="json")
    for row, evidence in zip(result["evidence"], report.evidence, strict=True):
        observed = evidence.observed_at
        if captured_at > now or observed is not None and observed > now:
            row["state"] = "UNKNOWN"
        elif now - (observed or captured_at) > timedelta(seconds=report.validity_s):
            row["state"] = "STALE" if evidence.state != "UNKNOWN" else "UNKNOWN"
        if heartbeat := evidence.heartbeat:
            age = (now - heartbeat.observed_at).total_seconds()
            row["heartbeat"] |= {
                "firmware": heartbeat.firmware,
                "state": "UNKNOWN"
                if age < 0
                else "STALE"
                if age > 3 or row["state"] == "STALE"
                else "OBSERVED_OK",
            }
    return result


def build_report(
    collectors: dict,
    hardware: dict,
    center: dict,
    mqtt: str,
    media: dict,
    modem: dict | None = None,
) -> LinkReport:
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
            Evidence(
                channel=protocol,
                source="COLLECTOR",
                state=state,
                observed_at=stamp,
                session=collector.get("collector_session"),
                samples=collector.get("valid_frames") or 0,
                heartbeat=heartbeat,
                mode=collector.get("source_mode", "UNKNOWN"),
                measurements={
                    key: value
                    for key, value in crsf_values.items()
                    if key in ("uplink_lq_percent", "uplink_rssi1_raw", "uplink_snr_db")
                    and type(value) is int
                },
            )
        )
    value = hardware.get("value", {}).get("network", [])
    interfaces = value.get("value") if isinstance(value, dict) else value
    interfaces = (
        interfaces if isinstance(interfaces, list) and hardware.get("state") == "AVAILABLE" else []
    )
    interface_types: tuple[tuple[Channel, str | None], ...] = (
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
            Evidence(
                channel=channel,
                source="LOCAL_INTERFACE",
                state=interface_state,
                observed_at=hardware.get("observed_at"),
                samples=len(group),
            )
        )
    rows.extend(
        [
            Evidence(
                channel="center",
                source="HTTPS_PROBE",
                state=classify(center.get("state")),
                observed_at=center.get("observed_at"),
                rtt_ms=center.get("rtt_ms"),
            ),
            Evidence(
                channel="mqtt",
                source="BROKER_SESSION",
                state=classify(mqtt),
                observed_at=datetime.now(UTC) if mqtt != "NOT_CONFIGURED" else None,
            ),
            Evidence(
                channel="media",
                source="MEDIA_PROBE",
                state=classify(media.get("state")),
                observed_at=media.get("observed_at"),
            ),
        ]
    )
    if modem is not None:
        rows.append(
            Evidence(
                channel="modem",
                source="MODEM_MANAGER",
                state=classify(modem.get("state")),
                observed_at=modem.get("observed_at"),
                radio_metrics=modem.get("radio_metrics", {}),
                rat=modem.get("rat", []),
                reason=modem.get("reason")
                if modem.get("reason")
                in (
                    "INVALID_MODEM_SELECTOR",
                    "MODEM_METADATA_UNAVAILABLE",
                    "SIGNAL_METRICS_UNAVAILABLE",
                )
                else None,
            )
        )
    return LinkReport(evidence=rows)

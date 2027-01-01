"""Validate untrusted Edge link evidence at the authenticated center ingress."""

import re
from datetime import datetime, timedelta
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

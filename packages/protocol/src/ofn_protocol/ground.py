"""One ground session uses one clock, device and measurement configuration."""

import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, AwareDatetime, Field, model_validator

from .bench import ID, SHA, Scope, StrictModel

Count = Annotated[int, Field(ge=0, le=9007199254740991)]


def public_text(value: str) -> str:
    if re.search(
        r"(?i)private[ _-]?key|password|bearer |access[ _-]?token|github_pat_|gh[pousr]_|sk-[A-Za-z0-9_-]{12,}|[a-z0-9_-]{48,}",
        value,
    ):
        raise ValueError("remove private credentials or opaque identifiers")
    return value


PublicID = Annotated[ID, AfterValidator(public_text)]
Label = Annotated[
    str,
    Field(pattern=r"^[\p{L}\p{N}][\p{L}\p{N} ._()/、，。-]{0,95}$"),
    AfterValidator(public_text),
]
Positive = Annotated[float, Field(ge=0, le=1e12)]
Unit = Literal["dBm", "dB", "percent", "raw", "UNKNOWN"]
Status = Literal["CONNECTED", "DEGRADED", "DISCONNECTED", "UNKNOWN"]

Number = Annotated[float, Field(ge=-1e12, le=1e12)]


class Observation(StrictModel):
    t: float = Field(ge=0, le=1e12)
    timestamp: str | None = Field(default=None, max_length=48, pattern=r"^[0-9Z+:T. -]+$")
    lat: Number | None = Field(default=None, ge=-90, le=90)
    lon: Number | None = Field(default=None, ge=-180, le=180)
    valid: bool | None = None
    altitude_m: Number | None = None
    ground_mps: Positive | None = None
    air_mps: Positive | None = None
    heading_deg: Number | None = None
    course_deg: Number | None = None
    roll_deg: Number | None = None
    pitch_deg: Number | None = None
    yaw_deg: Number | None = None
    fix: PublicID | None = None
    satellites_visible: Count | None = None
    satellites_used: Count | None = None
    hdop: Positive | None = None
    vdop: Positive | None = None
    accuracy_m: Positive | None = None
    horizontal_accuracy_m: Positive | None = None
    vertical_accuracy_m: Positive | None = None
    satellite: PublicID | None = None
    constellation: PublicID | None = None
    cn0_dbhz: Number | None = None
    receiver_rssi: Number | None = None
    lq_pct: Number | None = Field(default=None, ge=0, le=100)
    snr_db: Number | None = None
    receiver_status: Status | None = None
    failsafe: bool | None = None
    network_status: Status | None = None
    network_rssi: Number | None = None
    rtt_ms: Positive | None = None
    received: Count | None = None
    missing: Count | None = None
    duplicates: Count | None = None
    reordered: Count | None = None
    aoi_ms: Positive | None = None
    queued: Count | None = None
    cpu_pct: Positive | None = None
    rss_bytes: Count | None = None
    temperature_c: Number | None = None
    storage_bytes: Count | None = None
    event: Literal["STOP", "RESTART", "GAP", "VIDEO", "NOTE", "ALERT", "PHASE"] | None = None
    note: Label | None = None

    @model_validator(mode="after")
    def coherent(self):
        if self.valid and (
            self.lon is None or self.lat is None or self.fix in {"0", "NONE", "NO_FIX"}
        ):
            raise ValueError("valid positions require coordinates and consistent fix")
        return self


class Anchor(StrictModel):
    t: Positive
    utc: AwareDatetime
    uncertainty_s: Positive
    source: Label


class GroundRun(StrictModel):
    schema_version: Literal[1]
    experiment: UUID
    session: UUID
    kind: Literal[
        "STATIC_BENCH",
        "GROUND_MOBILE_OBSERVATION",
        "SITL",
        "RECORDED_DATA",
        "SYNTHETIC_SOFTWARE_ONLY",
    ]
    source: PublicID
    evidence_scope: Scope | None = None
    original_experiment: Label | None = None
    original_source: Label | None = None
    hardware: Label
    git_commit: Annotated[str, Field(pattern=r"^[a-f0-9]{40}(?:[a-f0-9]{24})?$")] | None = None
    build_id: PublicID | None = None
    firmware: Label | None = None
    environment: Label
    mounting: Label | None = None
    observation_height_m: Positive | None = None
    started_at: AwareDatetime | None = None
    ended_at: AwareDatetime | None = None
    basis: Literal[
        "utc",
        "simulation",
        "monotonic",
        "flight_boot",
        "receiver_utc_unverified",
        "utc_time_of_day",
        "unknown",
    ]
    clock_quality: PublicID = "UNKNOWN"
    anchors: list[Anchor] = Field(default_factory=list, max_length=8)
    altitude_reference: Literal["MSL", "AGL", "RELATIVE", "ELLIPSOID", "UNKNOWN"] = "UNKNOWN"
    vertical_datum: Label = "UNKNOWN"
    gap_s: float = Field(gt=0, le=3600)
    gnss_id: PublicID | None = None
    band: PublicID | None = None
    receiver_id: PublicID | None = None
    receiver_protocol: PublicID | None = None
    receiver_unit: Unit = "UNKNOWN"
    network_interface: PublicID | None = None
    transport: PublicID | None = None
    network_unit: Unit = "UNKNOWN"
    log_sha256: SHA | None = None
    videos: list[UUID] = Field(default_factory=list, max_length=16)
    observations: list[Observation] = Field(min_length=1, max_length=20000)

    @model_validator(mode="after")
    def ordered(self):
        if not self.session.int or not self.experiment.int:
            raise ValueError("replace placeholder IDs")
        if self.kind in {"GROUND_MOBILE_OBSERVATION", "STATIC_BENCH"} and any(
            v is None
            for v in (
                self.started_at,
                self.ended_at,
                self.git_commit,
                self.build_id,
                self.mounting,
                self.observation_height_m,
                self.evidence_scope,
            )
        ):
            raise ValueError("bench records require actual times, setup and provenance")
        if self.kind == "SYNTHETIC_SOFTWARE_ONLY" and self.evidence_scope not in (
            None,
            "SYNTHETIC_SOFTWARE_ONLY",
        ):
            raise ValueError("inconsistent synthetic provenance")
        if self.basis == "utc" and self.observations[-1].t > 253402300799:
            raise ValueError("invalid utc")
        if self.started_at and self.ended_at and self.started_at > self.ended_at:
            raise ValueError("negative duration")
        if any(a.t > b.t for a, b in zip(self.observations, self.observations[1:])):
            raise ValueError("split discontinuous clocks into distinct sessions")
        return self

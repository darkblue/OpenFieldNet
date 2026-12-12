"""One ground session uses one clock, device and measurement configuration."""

import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, AwareDatetime, Field, model_validator

from .bench import ID, SHA, Scope, StrictModel
from .time_evidence import Basis, ClockEvidence, TimeAnchor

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
    quality: Literal["NO_FIX", "DEGRADED", "FIX_RECORDED", "INVALID", "UNKNOWN"] | None = None
    slot: Count | None = None
    missed_before: Count | None = None
    lateness_s: Positive | None = None
    read_s: Positive | None = None
    clock_probe: PublicID | None = None
    raw_index: Count | None = None
    checksum: Literal["OK", "INVALID", "UNKNOWN"] | None = None
    receiver_date: str | None = Field(default=None, pattern=r"^\d{6}$")
    clock: ClockEvidence | None = None
    time_boot_ms: Count | None = None
    time_unix_usec: Count | None = None
    time_gps_ms: Count | None = None
    gps_week: Count | None = None
    source_time_us: Count | None = None
    elevation_deg: Positive | None = Field(default=None, le=90)
    azimuth_deg: Positive | None = Field(default=None, le=360)
    signal_id: PublicID | None = None
    sigma_lat_m: Positive | None = None
    sigma_lon_m: Positive | None = None
    sigma_alt_m: Positive | None = None
    pdop: Positive | None = None
    rx_bytes: Count | None = None
    tx_bytes: Count | None = None
    peak_rss_kib: Count | None = None
    serial_state: PublicID | None = None
    camera_state: PublicID | None = None
    disk_free_bytes: Count | None = None
    state_code: PublicID | None = None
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
    event: (
        Literal[
            "STOP",
            "RESTART",
            "GAP",
            "VIDEO",
            "NOTE",
            "ALERT",
            "PHASE",
            "CLOCK_CHANGE",
            "MIDNIGHT",
            "LEAP_SECOND",
        ]
        | None
    ) = None
    note: Label | None = None

    @model_validator(mode="after")
    def coherent(self):
        if self.valid and (
            self.lon is None or self.lat is None or self.fix in {"0", "NONE", "NO_FIX"}
        ):
            raise ValueError("valid positions require coordinates and consistent fix")
        return self


class Anchor(TimeAnchor):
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
    basis: Basis
    evidence_files: dict[
        Literal[
            "segments.json",
            "nmea.txt",
            "flight.bin",
            "flight.ulg",
            "flight.tlog",
            "camera.webm",
            "camera.mp4",
            "bench.json",
            "events.jsonl",
            "experiment.json",
        ],
        SHA,
    ] = Field(default_factory=dict)
    series_id: UUID | None = None
    part_count: int | None = Field(default=None, ge=1, le=256)
    part: int = Field(default=0, ge=0, lt=256)
    epoch: Count = 0
    converter: PublicID | None = None
    config_sha256: SHA | None = None
    topic: Label | None = None
    boot_session: UUID | None = None
    original_session: UUID | None = None
    time_limit_s: Positive = 1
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
        if self.part_count is not None and self.part >= self.part_count:
            raise ValueError("part outside series")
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
        if self.basis in {"utc", "unix"} and self.observations[-1].t > 253402300799:
            raise ValueError("invalid utc")
        if self.started_at and self.ended_at and self.started_at > self.ended_at:
            raise ValueError("negative duration")
        if any(a.t > b.t for a, b in zip(self.observations, self.observations[1:])):
            raise ValueError("split discontinuous clocks into distinct sessions")
        return self

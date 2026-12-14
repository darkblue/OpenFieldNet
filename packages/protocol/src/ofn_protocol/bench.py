"""Versioned contract for evidence from the integrated bench collectors."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

MAX_REPORT_BYTES = 64 * 1024
ID = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")]
SHA = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Count = Annotated[int, Field(ge=0)]
Bitmap = Annotated[str, Field(pattern=r"^[a-f0-9]{15000}$")]
Status = Literal["OBSERVED", "BLOCKED", "NOT_RUN"]
Scope = Literal[
    "SYNTHETIC_SOFTWARE_ONLY",
    "PHYSICAL_LAN_SYNTHETIC_PAYLOAD",
    "PHYSICAL_SENSOR_OBSERVATION",
    "RECORDED_DATA",
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Build(StrictModel):
    git_commit: Annotated[str, Field(pattern=r"^[a-f0-9]{40}(?:[a-f0-9]{24})?$")]
    build_id: ID
    software_version: ID
    architecture: ID
    python: ID
    manifest_sha256: SHA
    signature: Literal["UNSIGNED"]
    release_version: ID | None = None
    stage: ID | None = None
    build_python: ID | None = None
    build_timestamp: AwareDatetime | None = None
    ci_run_id: ID | None = None
    ci_run_attempt: Count | None = None
    dependency_lock_sha256: SHA | None = None
    core_sha256: SHA | None = None

    @model_validator(mode="after")
    def validate_lineage(self):
        if self.release_version and (
            self.release_version != self.software_version
            or self.release_version != "0." + str(self.stage)
        ):
            raise ValueError("Inconsistent release and stage")
        return self


class Connection(StrictModel):
    at: AwareDatetime
    ready: bool


class Metrics(StrictModel):
    offered: Count | None = None
    accepted_by_adapter: Count | None = None
    callback_received: Count | None = None
    queued: Count | None = None
    received: Count | None = None
    duplicate: Count | None = None
    reordered: Count | None = None
    invalid: Count | None = None
    queue_overflow: Count | None = None
    queue_remaining_at_stop: Count | None = None
    sqlite_integrity: bool | None = None
    sqlite_bytes: Count | None = None
    wal_bytes: Count | None = None
    cpu_seconds: float | None = Field(default=None, ge=0)
    peak_rss_kib: Count | None = None
    temperature_c_before: list[float] = Field(default_factory=list, max_length=32)
    temperature_c_after: list[float] = Field(default_factory=list, max_length=32)
    tcp_connect_ms: list[Annotated[float, Field(ge=0)]] = Field(default_factory=list, max_length=3)
    interface_bytes_delta: dict[Literal["rx", "tx"], Count] | None = None
    disk_free_bytes: Count | None = None


class BenchReport(StrictModel):
    schema_version: Literal[1]
    experiment: UUID
    node: ID
    node_session: UUID
    role: Literal["publisher", "receiver-a", "receiver-b"]
    transport: Literal["mqtt", "zenoh"]
    source_session: UUID | None = None
    status: Status
    source: Scope
    payload: Literal["synthetic-temperature", "sensor-observation", "recorded"]
    clock_quality: Literal["UNVERIFIED_ACROSS_NODES"]
    device_model: str = Field(max_length=128)
    system_version: str = Field(max_length=160)
    interface: ID | None = None
    build: Build
    started_at: AwareDatetime
    ended_at: AwareDatetime
    seconds: float = Field(ge=0)
    sequence_map: Bitmap | None = None
    connection_events: list[Connection] = Field(max_length=128)
    metrics: Metrics

    @model_validator(mode="after")
    def validate_evidence(self) -> "BenchReport":
        if self.ended_at < self.started_at:
            raise ValueError("end precedes start")
        payload = {
            "SYNTHETIC_SOFTWARE_ONLY": "synthetic-temperature",
            "PHYSICAL_LAN_SYNTHETIC_PAYLOAD": "synthetic-temperature",
            "PHYSICAL_SENSOR_OBSERVATION": "sensor-observation",
            "RECORDED_DATA": "recorded",
        }
        if self.payload != payload[self.source]:
            raise ValueError("payload does not match evidence source")
        if self.source.startswith("PHYSICAL") and (
            not self.device_model.startswith("Raspberry Pi ") or self.interface is None
        ):
            raise ValueError("physical Pi evidence requires a board model and interface")
        if self.status != "OBSERVED" or self.payload != "synthetic-temperature":
            return self
        m = self.metrics
        if (
            m.callback_received is not None
            and m.queued is not None
            and m.queue_overflow is not None
            and m.callback_received != m.queued + m.queue_overflow
        ):
            raise ValueError("callback, queue and overflow counts disagree")
        count = cardinality(self.sequence_map)
        if self.role == "publisher":
            if (
                self.source_session is None
                or m.offered is None
                or m.accepted_by_adapter is None
                or not count == m.accepted_by_adapter <= m.offered <= 60_000
            ):
                raise ValueError("inconsistent publisher acceptance evidence")
            assert self.sequence_map is not None
            for index, byte in enumerate(bytes.fromhex(self.sequence_map)):
                if byte >> min(8, max(0, m.offered - index * 8)):
                    raise ValueError("accepted sequence exceeds the offered range")
        elif (
            m.received is None
            or m.duplicate is None
            or m.reordered is None
            or m.duplicate > m.received
            or m.reordered > m.received - m.duplicate
            or (self.source_session is None and self.sequence_map is not None)
            or (self.source_session is not None and count != m.received - m.duplicate)
        ):
            raise ValueError("inconsistent durable reception evidence")
        return self


def cardinality(bitmap: str | None) -> int | None:
    return None if bitmap is None else sum(byte.bit_count() for byte in bytes.fromhex(bitmap))

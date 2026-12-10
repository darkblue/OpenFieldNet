"""SITL telemetry identity and independent station reception contracts."""

from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID, uuid4, uuid5

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from .backends import ARDU
from .frames import RawFrame

STATIONS = ("station-fixed-a", "station-fixed-b", "station-mobile-c")
StationId = Annotated[str, Field(pattern=r"^station-[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=32)]
StationKind = Literal["fixed", "mobile", "vehicle", "vessel", "portable", "edge"]
ClockQuality = Literal["unverified_utc", "boot_relative", "unknown"]
ObservationProvenance = Literal["mqtt_reception", "synthetic_sensor"]


def receipt_topic(station: str) -> str:
    return f"ofn/v1/sitl-station/{station}/receive"


def ack_topic(station: str) -> str:
    return f"ofn/v1/sitl-station/{station}/ack"


class TelemetryEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: UUID
    source: Literal["arducopter"] = ARDU.identity  # type: ignore[assignment]
    session_id: UUID
    source_sequence: int = Field(ge=0)
    message_type: str = Field(max_length=32)
    system_id: int | None = Field(default=None, ge=0, le=255)
    component_id: int | None = Field(default=None, ge=0, le=255)
    wire_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    ingress_at: AwareDatetime
    boot_ms: int | None = None
    clock_quality: ClockQuality = "unverified_utc"

    @model_validator(mode="after")
    def validate_identity(self):
        if self.event_id != uuid5(self.session_id, str(self.source_sequence)):
            raise ValueError("Source event identity does not match session and sequence")
        return self

    @classmethod
    def create(cls, session: UUID, sequence: int, frame: RawFrame, seen: AwareDatetime):
        return cls(
            event_id=uuid5(session, str(sequence)),
            session_id=session,
            source_sequence=sequence,
            message_type=frame.name,
            system_id=frame.system_id,
            component_id=frame.component_id,
            wire_sha256=sha256(frame.raw).hexdigest(),
            ingress_at=seen,
            boot_ms=getattr(frame.message, "time_boot_ms", None),
        )


class StationMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    station_id: StationId
    kind: StationKind
    reference: Literal["ofn-synthetic-stations/1"] = "ofn-synthetic-stations/1"
    position_enu_m: tuple[float, float, float]
    east_velocity_mps: float = Field(default=0, ge=0, le=10)


class ReceptionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    record_id: UUID = Field(default_factory=uuid4)
    station: StationMetadata
    station_session: UUID
    event: TelemetryEvent
    observed_at: AwareDatetime
    clock_quality: ClockQuality = "unverified_utc"
    provenance: Literal["mqtt_reception"] = "mqtt_reception"


class SensorObservation(BaseModel):
    """Reserved for independent measurements in the same evidence timeline."""

    observation_id: UUID
    station: StationMetadata
    observed_at: AwareDatetime
    clock_quality: ClockQuality = "unknown"
    provenance: Literal["synthetic_sensor"] = "synthetic_sensor"
    description: str = Field(min_length=1, max_length=200)

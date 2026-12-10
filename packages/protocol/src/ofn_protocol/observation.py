from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from . import Position


def observation_topic(identity: str) -> str:
    return f"ofn/v1/observation/{identity}"


class StationObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1] = 1
    observation_id: UUID
    station_id: Annotated[str, Field(pattern=r"^station-(fixed|mobile)-[0-9]{2,8}$")]
    observed_device_id: Annotated[str, Field(pattern=r"^sim-[0-9]{2,8}$")]
    observed_at: AwareDatetime
    station_position: Position
    position_uncertainty_m: float = Field(ge=0)
    source: Literal["synthetic_telemetry_reception", "manual", "synthetic_sensor", "recorded"]
    quality: Literal["reported", "unknown"]
    telemetry_message_id: UUID | None = None
    station_session_id: UUID | None = None
    link_path: Literal["sim-public", "sim-local"] | None = None
    observer: str | None = Field(default=None, max_length=64)
    note: str | None = Field(default=None, max_length=240)

    receive_timestamp: AwareDatetime | None = None
    observation_type: Literal["reception", "manual_note", "position"] | None = None
    clock_quality: Literal["simulated", "unknown"] = "unknown"
    observer_position_quality: Literal["reported", "unknown"] = "unknown"
    observed_position: Position | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    validity: Literal["valid", "invalid", "unknown"] = "unknown"
    metadata: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_position_claim(self):
        if self.observed_position is not None and self.source not in {
            "synthetic_sensor",
            "recorded",
        }:
            raise ValueError("reception and manual notes do not claim target coordinates")
        return self

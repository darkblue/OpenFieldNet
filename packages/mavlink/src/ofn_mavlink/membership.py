"""Versioned, observation-only station membership messages."""

from typing import Literal
from uuid import UUID, uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from .evidence import StationId, StationMetadata

PREFIX = "ofn/v1/sitl-station"
PRESENCE_LEASE_S = 10
STATION_FEEDS = ("receive", "presence", "journal")


def station_topic(station: str, feed: str) -> str:
    return f"{PREFIX}/{station}/{feed}"


class StationCapabilities(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    service_version: Literal["5.2"] = "5.2"
    observation: Literal["arducopter_mqtt", "none"] = "arducopter_mqtt"
    backhaul: Literal["mqtt5"] = "mqtt5"
    storage: Literal["sqlite_wal"] = "sqlite_wal"
    media: Literal["none", "external"] = "none"
    position_quality: Literal["synthetic", "unknown"] = "synthetic"


class StationConfig(StationMetadata):
    capabilities: StationCapabilities = Field(default_factory=StationCapabilities)


class LinkCursor(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    station_id: StationId
    session_id: UUID
    incarnation: int = Field(ge=1, le=2**53 - 1)
    connection: int = Field(ge=1, le=2**53 - 1)


class Presence(LinkCursor):
    event: Literal["heartbeat", "will", "leave"]
    sequence: int = Field(default=0, ge=0, le=2**53 - 1)
    at: AwareDatetime | None = None
    station: StationConfig | None = None
    observation: Literal["observed", "unavailable", "unknown"] = "unknown"
    storage: Literal["available", "full", "unknown"] = "unknown"
    pending: int | None = Field(default=None, ge=0)
    last_observed_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def identity(self):
        if self.event == "heartbeat" and (
            self.station is None or self.station.station_id != self.station_id or self.at is None
        ):
            raise ValueError("Heartbeat needs an identity-matched station report and timestamp")
        return self


class StationNotice(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: UUID = Field(default_factory=uuid4)
    station_id: StationId
    session_id: UUID
    at: AwareDatetime
    event: Literal[
        "started",
        "backhaul_connected",
        "backhaul_interrupted",
        "observation_connected",
        "observation_interrupted",
        "storage_full",
        "health",
        "leaving",
    ]
    pending: int = Field(ge=0)

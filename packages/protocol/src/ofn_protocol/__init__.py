from datetime import timedelta
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from .operations import Aircraft

DEVICES: tuple[Aircraft, ...] = ("sim-01", "sim-02", "sim-03")
STATIONS = ("station-fixed-01", "station-fixed-02", "station-mobile-01")
STALE_SECONDS = 5


class Position(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    latitude_deg: float = Field(ge=-90, le=90)
    longitude_deg: float = Field(ge=-180, le=180)
    height_agl_m: float = Field(ge=0)
    accuracy_m: float = Field(ge=0)


class Envelope(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    schema_version: Literal[1]
    source: Literal["simulator"]
    session_id: UUID
    generation: int = Field(ge=1, le=2**63 - 1)
    message_id: UUID
    sequence: int = Field(ge=0, le=2**63 - 1)
    captured_at: AwareDatetime
    sent_at: AwareDatetime | None = None
    node_id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{1,47}$")] | None = None
    simulation_time_s: float | None = Field(default=None, ge=0)
    clock_quality: Literal["simulated", "unknown"]
    position_valid: bool
    position: Position | None
    link_path: Literal["sim-public", "sim-local"]

    @model_validator(mode="after")
    def check_observation(self):
        if self.position_valid and self.position is None:
            raise ValueError("valid position requires a measurement")
        if self.captured_at.utcoffset() != timedelta(0):
            raise ValueError("capture time must be UTC")
        return self


class ReceiverQuality(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fix: Literal["3d", "2d", "none", "unknown"]
    receiver_health: Literal["normal", "degraded", "unknown"]
    sensor_health: Literal["normal", "inconsistent", "unknown"]


class Telemetry(Envelope):
    kind: Literal["aircraft"] = "aircraft"
    device_id: Aircraft
    battery_pct: float = Field(ge=0, le=100)
    heading_deg: float = Field(ge=0, lt=360)
    pitch_deg: float = Field(ge=-90, le=90)
    roll_deg: float = Field(ge=-180, le=180)
    speed_mps: float = Field(ge=0)
    mode: Literal["survey"]
    navigation: ReceiverQuality | None = None


class Station(Envelope):
    kind: Literal["fixed_station", "mobile_station"]
    device_id: Annotated[str, Field(pattern=r"^station-(fixed|mobile)-[0-9]{2,8}$")]
    observation_source: Literal["synthetic_station_self"]
    calibration: Literal["synthetic"]
    crs: Literal["EPSG:4326"]

    @model_validator(mode="after")
    def check_kind(self):
        if self.device_id.startswith("station-mobile-") != (self.kind == "mobile_station"):
            raise ValueError("station identity and kind disagree")
        return self


Sample = Telemetry | Station
# Pydantic accepts a PEP 604 union at runtime; its constructor stub expects a class.
decoder: TypeAdapter[Sample] = TypeAdapter(Sample)  # type: ignore[arg-type]

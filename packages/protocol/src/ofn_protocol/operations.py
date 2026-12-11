from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator

Aircraft = Annotated[str, Field(pattern=r"^sim-[0-9]{2,8}$")]
Action = Literal[
    "start",
    "pause",
    "end",
    "survey",
    "inspection",
    "link_outage",
    "position_jump",
    "time_discontinuity",
    "missing_position",
    "gnss_degraded",
    "sensor_inconsistent",
    "clear_fault",
]
Fault = Literal[
    "link_outage",
    "position_jump",
    "time_discontinuity",
    "missing_position",
    "gnss_degraded",
    "sensor_inconsistent",
    "center_lost",
    "restarted",
]
TTL = timedelta(seconds=10)
PREFIX = "ofn/v1/simulation"


def channel(device: str, kind: str) -> str:
    return f"{PREFIX}/{device}/{kind}"


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Intent(Contract):
    epoch: UUID
    request_id: UUID
    device_id: Aircraft
    action: Action
    expires_at: AwareDatetime

    @field_validator("expires_at")
    @classmethod
    def utc_deadline(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)

    def valid_at(self, now: datetime) -> bool:
        return now < self.expires_at <= now + TTL + timedelta(seconds=2)


class Command(Intent):
    actor: str = Field(min_length=1, max_length=64)


Axis = Annotated[float, Field(ge=-1, le=1, allow_inf_nan=False)]


Amplitude = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class ControllerAxisRange(Contract):
    center: Axis
    minimum: Axis
    maximum: Axis

    @model_validator(mode="after")
    def ordered(self):
        if not self.minimum <= self.center <= self.maximum:
            raise ValueError("calibration center must be within its sampled range")
        return self


class ControllerCalibration(Contract):
    deadzone: Annotated[float, Field(ge=0, le=0.30, allow_inf_nan=False)]
    axes: list[ControllerAxisRange] = Field(max_length=16)


class ControllerEvidence(Contract):
    connection_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    mapping: Literal["standard", "generic"]
    button_values: list[Amplitude] = Field(max_length=32)
    calibration: ControllerCalibration | None = None


class ControllerStep(Contract):
    """One explicit virtual-clock step from a focused, non-replay provider."""

    request_id: UUID
    experiment_id: UUID
    device_id: Aircraft
    source: Literal["gamepad", "mock"]
    controller: str = Field(min_length=1, max_length=100)
    axes: list[Axis] = Field(max_length=16)
    buttons: list[bool] = Field(max_length=32)
    input: ControllerEvidence | None = None
    observed_at: AwareDatetime
    expires_at: AwareDatetime

    @model_validator(mode="after")
    def matching_channels(self):
        if self.input:
            if len(self.input.button_values) != len(self.buttons):
                raise ValueError("button amplitudes must match the raw button count")
            if self.input.calibration and len(self.input.calibration.axes) != len(self.axes):
                raise ValueError("calibration must match the raw axis count")
        return self

    def valid_at(self, now: datetime) -> bool:
        return now - TTL <= self.observed_at <= now + timedelta(seconds=2) and (
            now < self.expires_at <= now + TTL and self.expires_at > self.observed_at
        )


class OperatorStep(ControllerStep):
    actor: str = Field(min_length=1, max_length=64)


class Patrol(Contract):
    phase: Literal["running", "paused", "ended"] = "running"
    mode: Literal["survey", "inspection"] = "survey"
    fault: Fault | None = None


class Status(Patrol):
    device_id: Aircraft
    epoch: UUID
    at: AwareDatetime

    def fresh(self, now: datetime) -> bool:
        return -1 <= (now - self.at).total_seconds() <= 5


class Receipt(Contract):
    request_id: UUID
    device_id: Aircraft
    epoch: UUID
    outcome: Literal["applied", "rejected"]
    reason: str = Field(max_length=80)
    state: Patrol
    at: AwareDatetime


class SafetyNotice(Contract):
    event_id: UUID
    device_id: Aircraft
    state: Patrol
    at: AwareDatetime

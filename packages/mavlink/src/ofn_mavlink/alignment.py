"""Offline clock mapping with explicit anchors and stated uncertainty."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Basis = Literal[
    "flight_boot",
    "receiver_utc_unverified",
    "simulation",
    "presentation",
    "utc",
    "unix",
    "gps",
    "utc_time_of_day",
    "center_receive",
    "monotonic",
    "unknown",
]


class Anchor(BaseModel):
    model_config = ConfigDict(frozen=True, allow_inf_nan=False)

    source_log_id: str
    target_log_id: str
    source_basis: Basis
    target_basis: Basis
    source_seconds: float
    target_seconds: float
    uncertainty_seconds: float = Field(ge=0)
    valid_radius_seconds: float = Field(gt=0)
    provenance: str = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def known(self):
        if "unknown" in (self.source_basis, self.target_basis):
            raise ValueError("An anchor needs known clock bases")
        return self


def align(seconds: float, source: dict, target: dict, anchor: Anchor | None) -> dict:
    if (
        anchor is None
        or (anchor.source_log_id, anchor.target_log_id) != (source["log_id"], target["log_id"])
        or (anchor.source_basis, anchor.target_basis)
        != (source["timestamp_basis"], target["timestamp_basis"])
        or abs(seconds - anchor.source_seconds) > anchor.valid_radius_seconds
    ):
        return {"status": "unrelated", "seconds": None, "uncertainty_seconds": None}
    return {
        "status": "anchored",
        "seconds": anchor.target_seconds + seconds - anchor.source_seconds,
        "uncertainty_seconds": anchor.uncertainty_seconds,
        "provenance": anchor.provenance,
    }

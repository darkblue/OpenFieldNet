"""Explicit historical clock records. A synchronization flag alone never supplies accuracy."""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, model_validator

from .bench import ID, StrictModel

Seconds = Annotated[float, Field(ge=0, le=1e12)]
Basis = Literal[
    "utc",
    "unix",
    "gps",
    "utc_time_of_day",
    "flight_boot",
    "monotonic",
    "presentation",
    "center_receive",
    "unknown",
    "simulation",
    "receiver_utc_unverified",
]


class ClockEvidence(StrictModel):
    clock_id: ID
    device_id: ID
    boot_session: UUID
    basis: Basis
    time_source: ID
    state: Literal["REPORTED_SYNC", "SYNCING", "UNAVAILABLE", "UNKNOWN"]
    measured_at: AwareDatetime
    method: ID
    resolution_s: Seconds | None = None
    offset_s: float | None = None
    uncertainty_s: Seconds | None = None
    last_sync: AwareDatetime | None = None
    root_delay_s: float | None = None
    root_dispersion_s: Seconds | None = None
    frequency_ppm: float | None = None
    valid_for_s: Seconds | None = None


class TimeAnchor(StrictModel):
    t: Seconds
    utc: AwareDatetime
    uncertainty_s: Seconds
    source: str = Field(
        min_length=1, max_length=96, pattern=r"^[\p{L}\p{N}][\p{L}\p{N} ._()/、，。-]*$"
    )
    radius_s: Seconds = 0
    drift_ppm: Seconds | None = None
    boot_session: UUID | None = None
    gps_utc_s: int | None = Field(default=None, ge=0, le=100)

    @model_validator(mode="after")
    def bounded(self):
        if self.radius_s and self.drift_ppm is None:
            raise ValueError("drift bound required for a nonzero interval")
        return self


def reference(
    t: float, basis: Basis, anchors: Sequence[TimeAnchor], boot: UUID | None, limit: float = 1
) -> dict:
    unknown = {"status": "UNSYNCHRONIZED", "utc": None, "uncertainty_s": None}
    if basis == "unknown":
        return unknown
    matches = []
    for anchor in anchors:
        delta = t - anchor.t
        if abs(delta) > anchor.radius_s or anchor.boot_session != boot:
            continue
        if basis in ("flight_boot", "monotonic") and boot is None:
            continue
        if basis == "gps":
            if anchor.gps_utc_s is None:
                continue
            # Continuous GPS seconds from 1980-01-06. Only the supplied leap-offset interval applies.
            if (
                abs(315964800 + anchor.t - anchor.gps_utc_s - anchor.utc.timestamp())
                > anchor.uncertainty_s
            ):
                continue
        error = anchor.uncertainty_s + abs(delta) * (anchor.drift_ppm or 0) / 1e6
        stamp = anchor.utc.timestamp() + delta
        if not -62135596800 <= stamp <= 253402300799:
            continue
        matches.append((stamp, error, anchor.source))
    if len(matches) != 1:
        return unknown
    stamp, error, source = matches[0]
    return {
        "status": "ANCHORED" if error <= limit else "LOW_CONFIDENCE",
        "utc": datetime.fromtimestamp(stamp, UTC).isoformat() if error <= limit else None,
        "uncertainty_s": error,
        "method": source,
    }

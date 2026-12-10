"""Synthetic route evidence, restricted rectangles and recorded obstacle tops."""

from itertools import pairwise
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .terrain import TerrainProvider, Waypoint, evaluate


class Area(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    label: str = Field(min_length=1, max_length=64)
    min_x: float
    min_y: float
    max_x: float
    max_y: float
    kind: Literal["restricted", "obstacle"]
    obstacle_top_m: float | None = None

    @model_validator(mode="after")
    def ordered(self):
        if not (self.min_x < self.max_x and self.min_y < self.max_y):
            raise ValueError("area bounds are inverted or empty")
        return self

    def enters(self, a: Waypoint, b: Waypoint) -> tuple[float, float] | None:
        low, high = 0.0, 1.0
        for start, end, left, right in (
            (a.x_m, b.x_m, self.min_x, self.max_x),
            (a.y_m, b.y_m, self.min_y, self.max_y),
        ):
            delta = end - start
            if delta == 0:
                if not left <= start <= right:
                    return None
                continue
            entry, exit = sorted(((left - start) / delta, (right - start) / delta))
            low, high = max(low, entry), min(high, exit)
            if low > high:
                return None
        return low, high


class Candidate(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    name: str = Field(min_length=1, max_length=80)
    horizontal_crs: str = Field(min_length=1, max_length=80)
    vertical_datum: str = Field(min_length=1, max_length=80)
    position_quality: Literal["known_simulated", "untrusted", "unknown"]
    route: list[Waypoint] = Field(min_length=2, max_length=16)


class Candidates(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidates: list[Candidate] = Field(min_length=1, max_length=4)


def compare(provider: TerrainProvider, candidate: Candidate, areas: tuple[Area, ...]) -> dict:
    meta = provider.metadata
    reasons = []
    if candidate.horizontal_crs != meta.horizontal_crs:
        reasons.append("horizontal_crs_mismatch")
    if candidate.vertical_datum != meta.vertical_datum:
        reasons.append("vertical_datum_mismatch")
    if candidate.position_quality != "known_simulated":
        reasons.append("position_quality_unavailable")
    summary = {"name": candidate.name, "scope": "SIMULATION", "terrain": meta, "reasons": reasons}
    if reasons:
        return summary | {"state": "UNKNOWN", "profile": []}
    report = evaluate(provider, candidate.route)
    conflict = report["state"] == "CONFLICT"
    unknown = report["contains_nodata"]
    if conflict:
        reasons.append("terrain_clearance")
    if unknown:
        reasons.append("terrain_nodata")
    for area in areas:
        for start, end in pairwise(candidate.route):
            hit = area.enters(start, end)
            if hit is None:
                continue
            if area.kind == "restricted":
                conflict = True
                reasons.append(f"restricted:{area.label}")
            elif area.obstacle_top_m is None:
                unknown = True
                reasons.append(f"obstacle_height_unknown:{area.label}")
            else:
                lowest = min(
                    start.altitude_m + (end.altitude_m - start.altitude_m) * t for t in hit
                )
                if lowest - area.obstacle_top_m < report["minimum_clearance_m"]:
                    conflict = True
                    reasons.append(f"obstacle_clearance:{area.label}")
    return (
        report
        | summary
        | {
            "state": "CONFLICT" if conflict else "UNKNOWN" if unknown else "CLEARANCE_MET",
            "reasons": list(dict.fromkeys(reasons)),
        }
    )


DEMO_AREAS = (
    Area(
        label="synthetic-restricted", min_x=310, max_x=355, min_y=460, max_y=550, kind="restricted"
    ),
    Area(
        label="synthetic-mast",
        min_x=450,
        max_x=460,
        min_y=490,
        max_y=515,
        kind="obstacle",
        obstacle_top_m=135,
    ),
)

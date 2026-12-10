"""Synthetic terrain inspection. No route execution or hardware outputs."""

import itertools
from dataclasses import dataclass
from math import exp, isfinite
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field


@dataclass(frozen=True)
class TerrainMetadata:
    source: str
    version: str
    vertical_datum: str
    resolution_m: float
    horizontal_crs: str
    updated_at: str | None = None
    quality: str = "synthetic_or_recorded_fixture"
    nodata: str = "null"


class TerrainProvider(Protocol):
    metadata: TerrainMetadata

    def elevation(self, x: float, y: float) -> float | None: ...


class SyntheticTerrain:
    metadata = TerrainMetadata(
        "openfieldnet-synthetic-dem", "1", "synthetic-local-zero", 10, "synthetic-local-xy"
    )

    def elevation(self, x: float, y: float) -> float | None:
        if not (0 <= x <= 1000 and 0 <= y <= 1000) or (720 < x < 850 and 450 < y < 620):
            return None
        cell_x = round(x / 10) * 10
        cell_y = round(y / 10) * 10
        return round(18 + 82 * exp(-((cell_x - 490) ** 2 + (cell_y - 500) ** 2) / 65000), 2)


class GridFile(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    source: str = Field(min_length=1, max_length=120)
    version: str = Field(min_length=1, max_length=40)
    vertical_datum: str = Field(min_length=1, max_length=64)
    horizontal_crs: str = Field(min_length=1, max_length=64)
    resolution_m: float = Field(gt=0, ge=0.1)
    updated_at: str | None = None
    elevations_m: list[list[float | None]] = Field(min_length=1, max_length=512)


class DemFileProvider:
    """Bounded offline JSON grid. Origin is the local grid's lower-left corner."""

    def __init__(self, path: Path):
        if path.stat().st_size > 4_000_000:
            raise ValueError("DEM grid exceeds 4 MB")
        grid = GridFile.model_validate_json(path.read_bytes())
        width = len(grid.elevations_m[0])
        if not 1 <= width <= 512 or any(len(row) != width for row in grid.elevations_m):
            raise ValueError("DEM grid must be rectangular and at most 512 columns wide")
        self.metadata = TerrainMetadata(
            grid.source,
            grid.version,
            grid.vertical_datum,
            grid.resolution_m,
            grid.horizontal_crs,
            grid.updated_at,
        )
        self.grid = grid.elevations_m

    def elevation(self, x: float, y: float) -> float | None:
        if not isfinite(x) or not isfinite(y) or x < 0 or y < 0:
            return None
        row, col = int(y / self.metadata.resolution_m), int(x / self.metadata.resolution_m)
        return self.grid[row][col] if row < len(self.grid) and col < len(self.grid[0]) else None


class Waypoint(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    x_m: float = Field(ge=0, le=1000)
    y_m: float = Field(ge=0, le=1000)
    altitude_m: float = Field(ge=0, le=1000)


def evaluate(
    provider: TerrainProvider, route: list[Waypoint], minimum_clearance_m: float = 20
) -> dict:
    if not route:
        raise ValueError("route is empty")
    points: list[tuple[float, float, float]] = []
    for start, end in itertools.pairwise(route):
        dx = end.x_m - start.x_m
        dy = end.y_m - start.y_m
        count = max(1, int((dx * dx + dy * dy) ** 0.5 / (provider.metadata.resolution_m / 2)) + 1)
        if len(points) + count > 25000:
            raise ValueError("terrain profile exceeds 25000 samples")
        for step in range(count):
            fraction = step / count
            points.append(
                (
                    start.x_m + fraction * dx,
                    start.y_m + fraction * dy,
                    start.altitude_m + fraction * (end.altitude_m - start.altitude_m),
                )
            )
    finish = route[-1]
    points.append((finish.x_m, finish.y_m, finish.altitude_m))
    profile = []
    for x, y, altitude in points:
        elevation = provider.elevation(x, y)
        clearance = None if elevation is None else round(altitude - elevation, 2)
        profile.append(
            {
                "x_m": x,
                "y_m": y,
                "altitude_m": altitude,
                "elevation_m": elevation,
                "clearance_m": clearance,
            }
        )
    missing = any(p["clearance_m"] is None for p in profile)
    conflict = any(
        p["clearance_m"] is not None and p["clearance_m"] < minimum_clearance_m for p in profile
    )
    return {
        "state": "CONFLICT" if conflict else ("UNKNOWN" if missing else "CLEARANCE_MET"),
        "contains_nodata": missing,
        "minimum_clearance_m": minimum_clearance_m,
        "terrain": provider.metadata,
        "profile": profile,
    }


DEMO_ROUTES = {
    "patrol": [
        Waypoint(x_m=100, y_m=500, altitude_m=95),
        Waypoint(x_m=950, y_m=500, altitude_m=95),
    ],
    "return_candidate": [
        Waypoint(x_m=950, y_m=650, altitude_m=155),
        Waypoint(x_m=100, y_m=650, altitude_m=155),
    ],
}

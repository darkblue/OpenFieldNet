"""Configuration, boot generations and timing shared by simulation nodes."""

import os
import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .network import NetworkProfile

Identity = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{1,47}$")]


class NodeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    node_id: Identity
    device_id: Identity
    kind: Literal["aircraft", "fixed_station", "mobile_station"]
    hz: float = Field(default=1, ge=0.2, le=50)
    latitude_deg: float = Field(default=0, ge=-89, le=89)
    longitude_deg: float = Field(default=0, ge=-179, le=179)
    phase_index: int = Field(default=0, ge=0, le=1000)
    network: NetworkProfile = Field(default_factory=NetworkProfile)
    generation_floor: int = Field(default=1, ge=1, le=2**62)

    @model_validator(mode="after")
    def identity_matches_kind(self):
        prefix = {
            "aircraft": "sim-",
            "fixed_station": "station-fixed-",
            "mobile_station": "station-mobile-",
        }[self.kind]
        tail = self.device_id.removeprefix(prefix)
        if not self.device_id.startswith(prefix) or not (
            2 <= len(tail) <= 8 and tail.isascii() and tail.isdigit()
        ):
            raise ValueError("synthetic identity does not match node kind")
        return self


def load_config() -> NodeConfig | None:
    path = os.getenv("OFN_NODE_CONFIG")
    return NodeConfig.model_validate_json(Path(path).read_text()) if path else None


def next_generation(directory: Path, floor: int = 1) -> int:
    directory.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(directory / "generations.db") as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute(
            "CREATE TABLE IF NOT EXISTS boot (id INTEGER PRIMARY KEY CHECK(id=1), generation INTEGER NOT NULL)"
        )
        return db.execute(
            "INSERT INTO boot VALUES(1,?) ON CONFLICT(id) DO UPDATE SET generation=max(generation+1, excluded.generation) RETURNING generation",
            (floor,),
        ).fetchone()[0]


def ticks(hz: float) -> Iterator[tuple[int, float]]:
    interval = 1 / hz
    deadline = time.monotonic()
    seq = 0
    while True:
        yield seq, interval
        seq += 1
        deadline = max(deadline + interval, time.monotonic())
        time.sleep(max(0, deadline - time.monotonic()))

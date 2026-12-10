"""CPU-only synthetic world and the boundary between truth and observation."""

import math
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from random import Random
from typing import Literal, Protocol
from uuid import NAMESPACE_URL, uuid5

from ofn_protocol import Station, Telemetry
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .node import NodeConfig

EPOCH = datetime(2026, 1, 1, tzinfo=UTC)
BACKEND_VERSION = "python-world/1"
FRAME = "synthetic-local/WGS84"
Fault = Literal["degraded", "jump", "missing", "clock", "sensor", "contradiction"]


class FaultWindow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    node_id: str
    start_s: float = Field(ge=0, lt=300)
    end_s: float = Field(gt=0, le=300)
    kind: Fault

    @model_validator(mode="after")
    def ordered(self):
        if self.end_s <= self.start_s:
            raise ValueError("fault end must follow start")
        return self


@dataclass(frozen=True, slots=True)
class Pose:
    latitude_deg: float
    longitude_deg: float
    height_agl_m: float
    heading_deg: float
    pitch_deg: float
    roll_deg: float
    speed_mps: float
    battery_pct: float

    def position(self) -> dict:
        return {
            "latitude_deg": self.latitude_deg,
            "longitude_deg": self.longitude_deg,
            "height_agl_m": self.height_agl_m,
        }


@dataclass(frozen=True)
class GroundTruth:
    node_id: str
    device_id: str
    simulation_time_s: float
    frame: str
    pose: Pose
    health: str


def aircraft_pose(
    index: int, tick: float, origin_lat: float, origin_lon: float, sequence: int
) -> Pose:
    phase = (tick % 240) * math.tau / 240 + index * math.tau / 3
    sine, cosine = math.sin(phase), math.cos(phase)
    return Pose(
        0.002 * sine + origin_lat,
        0.004 * cosine + origin_lon,
        68 + index * 8 + 3 * sine,
        math.degrees(math.atan2(-2 * sine, cosine)) % 360,
        1.5,
        2 * cosine,
        math.hypot(2 * sine, cosine) * 5.82,
        96 - (index % 3) * 7 - (sequence % 600) / 100,
    )


def station_pose(node: NodeConfig, at: float) -> Pose:
    phase = at * math.tau / 300
    mobile = node.kind == "mobile_station"
    lon = node.longitude_deg + (0.003 * math.sin(phase) if mobile else 0)
    speed = 333.96 * math.tau / 300 * abs(math.cos(phase)) if mobile else 0
    return Pose(node.latitude_deg, lon, 0, 90 if math.cos(phase) >= 0 else 270, 0, 0, speed, 100)


class SimulationBackend(Protocol):
    """Adapter contract for virtual nodes. The evaluator owns truth access."""

    version: str
    seed: int

    @property
    def time_s(self) -> float: ...
    def load(self, nodes: list[NodeConfig], seed: int, faults: list[FaultWindow]) -> None: ...
    def create(self, node: NodeConfig) -> None: ...
    def reset(self) -> None: ...
    def pause(self) -> None: ...
    def resume(self) -> None: ...
    def advance(self, at: float) -> None: ...
    def truth(self, node_id: str, at: float) -> GroundTruth: ...
    def sensor(self, node_id: str, sequence: int) -> dict: ...
    def telemetry(self, node_id: str, sequence: int) -> dict: ...
    def labels(self, node_id: str, at: float) -> set[Fault]: ...
    def export(self) -> dict: ...


class PythonWorld:
    version = BACKEND_VERSION

    def __init__(self, nodes: list[NodeConfig], seed: int, faults: list[FaultWindow]):
        self.load(nodes, seed, faults)

    def load(self, nodes: list[NodeConfig], seed: int, faults: list[FaultWindow]) -> None:
        self.nodes: dict[str, NodeConfig] = {}
        for node in nodes:
            self.create(node)
        self.seed = seed
        self.faults = list(faults)
        self.reset()

    def create(self, node: NodeConfig) -> None:
        if node.node_id in self.nodes or any(
            p.device_id == node.device_id for p in self.nodes.values()
        ):
            raise ValueError("duplicate world identity")
        self.nodes[node.node_id] = node

    def reset(self) -> None:
        self._time = 0.0
        self.paused = True

    @property
    def time_s(self) -> float:
        return self._time

    def pause(self) -> None:
        self.paused = True

    def resume(self) -> None:
        self.paused = False

    def advance(self, at: float) -> None:
        if self.paused or not self._time <= at <= 300:
            raise ValueError("invalid world time transition")
        self._time = at

    def truth(self, node_id: str, at: float) -> GroundTruth:
        node = self.nodes[node_id]
        pose = (
            aircraft_pose(
                node.phase_index, at, node.latitude_deg, node.longitude_deg, int(at * node.hz)
            )
            if node.kind == "aircraft"
            else station_pose(node, at)
        )
        return GroundTruth(node_id, node.device_id, at, FRAME, pose, "normal")

    def labels(self, node_id: str, at: float) -> set[Fault]:
        return {w.kind for w in self.faults if w.node_id == node_id and w.start_s <= at < w.end_s}

    def sensor(self, node_id: str, sequence: int) -> dict:
        node = self.nodes[node_id]
        at = sequence / node.hz
        pose = self.truth(node_id, at).pose
        faults = self.labels(node_id, at)
        rng = Random(f"{self.seed}/{node_id}/{sequence}")
        noise = 0.000006
        point = pose.position()
        point["latitude_deg"] += rng.uniform(-noise, noise)
        point["longitude_deg"] += rng.uniform(-noise, noise)
        point["accuracy_m"] = 2.0
        if "jump" in faults:
            point["longitude_deg"] += 0.01
        if "degraded" in faults:
            point["accuracy_m"] = 24
        captured = EPOCH + timedelta(seconds=at - 90 if "clock" in faults else at)
        return {
            "position": None if "missing" in faults else point,
            "position_valid": "missing" not in faults,
            "captured_at": captured.isoformat(),
            "clock_quality": "unknown" if "clock" in faults else "simulated",
            "source": "synthetic_sensor",
            "navigation": {
                "fix": "none" if "missing" in faults else ("2d" if "degraded" in faults else "3d"),
                "receiver_health": "degraded" if "degraded" in faults else "normal",
                "sensor_health": "inconsistent" if "sensor" in faults else "normal",
            },
        }

    def telemetry(self, node_id: str, sequence: int) -> dict:
        """This payload crosses the link. It never includes truth or evaluator labels."""
        node = self.nodes[node_id]
        state = self.sensor(node_id, sequence)
        session = uuid5(NAMESPACE_URL, f"openfieldnet/{self.seed}/{node_id}")
        at = sequence / node.hz
        state.update(
            device_id=node.device_id,
            node_id=node_id,
            sequence=sequence,
            session_id=str(session),
            message_id=str(uuid5(session, str(sequence))),
            schema_version=1,
            generation=1,
            source="simulator",
            simulation_time_s=at,
            sent_at=EPOCH + timedelta(seconds=at),
            link_path="sim-local",
        )
        if node.kind != "aircraft":
            state.pop("navigation")
            return Station.model_validate(
                state
                | {
                    "kind": node.kind,
                    "observation_source": "synthetic_station_self",
                    "calibration": "synthetic",
                    "crs": "EPSG:4326",
                }
            ).model_dump(mode="json")
        pose = self.truth(node_id, at).pose
        return Telemetry.model_validate(
            state
            | {
                "battery_pct": pose.battery_pct,
                "heading_deg": pose.heading_deg,
                "pitch_deg": pose.pitch_deg,
                "roll_deg": pose.roll_deg,
                "speed_mps": pose.speed_mps,
                "mode": "survey",
            }
        ).model_dump(mode="json")

    def export(self) -> dict:
        return {
            "backend": self.version,
            "frame": FRAME,
            "seed": self.seed,
            "simulation_time_s": self.time_s,
            "ground_truth": [asdict(self.truth(node_id, self.time_s)) for node_id in self.nodes],
        }

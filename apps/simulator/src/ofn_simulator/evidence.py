"""Station evidence providers for the isolated virtual world."""

from collections.abc import Iterable
from datetime import timedelta
from typing import Protocol
from uuid import NAMESPACE_URL, uuid5

from ofn_protocol import Position
from ofn_protocol.observation import StationObservation

from .node import NodeConfig
from .world import EPOCH, SimulationBackend


class ObservationProvider(Protocol):
    def observe(
        self, station: NodeConfig, device: NodeConfig, at: float
    ) -> Iterable[StationObservation]: ...


class SyntheticObservationProvider:
    def __init__(self, world: SimulationBackend):
        self.world = world

    def observe(
        self, station: NodeConfig, device: NodeConfig, at: float
    ) -> Iterable[StationObservation]:
        sensor = self.world.sensor(station.node_id, int(at * station.hz))
        if sensor["position"] is None:
            return
        station_point = Position.model_validate(sensor["position"])
        target = self.world.truth(device.node_id, at).pose.position()
        # Independent fixture observation with a stable, station-specific bias.
        from random import Random

        rng = Random(f"station/{self.world.seed}/{station.device_id}/{device.device_id}")
        target["longitude_deg"] += rng.uniform(-0.00001, 0.00001)
        if (
            "contradiction" in self.world.labels(device.node_id, at)
            and station.kind == "mobile_station"
        ):
            target["longitude_deg"] += 0.003
        timestamp = EPOCH + timedelta(seconds=at)
        yield StationObservation(
            observation_id=uuid5(
                NAMESPACE_URL,
                f"openfieldnet/{self.world.seed}/{station.device_id}/{device.device_id}/{at}",
            ),
            station_id=station.device_id,
            observed_device_id=device.device_id,
            observed_at=timestamp,
            receive_timestamp=timestamp,
            station_position=station_point,
            position_uncertainty_m=station_point.accuracy_m,
            source="synthetic_sensor",
            observation_type="position",
            clock_quality="simulated",
            observer_position_quality="reported",
            observed_position=Position.model_validate(target | {"accuracy_m": 3}),
            quality="reported",
            validity="valid",
            metadata={"frame": "synthetic-local/WGS84"},
        )


class RecordedObservationProvider:
    def __init__(self, rows: Iterable[StationObservation]):
        self.rows = tuple(rows)

    def observe(
        self, station: NodeConfig, device: NodeConfig, at: float
    ) -> Iterable[StationObservation]:
        timestamp = EPOCH + timedelta(seconds=at)
        for row in self.rows:
            if (
                row.station_id == station.device_id
                and row.observed_device_id == device.device_id
                and row.observed_at == timestamp
            ):
                yield row.model_copy(
                    update={
                        "source": "recorded",
                        "metadata": row.metadata | {"original_source": row.source},
                    }
                )

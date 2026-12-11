"""Run deterministic network scenarios independently of the live demo."""

import argparse
import json
import platform
from datetime import UTC, datetime
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .evaluation import NavigationEvaluation
from .evidence import SyntheticObservationProvider
from .network import NetworkSimulation
from .node import NodeConfig
from .quality import CommunicationQuality, Delivery
from .world import FaultWindow, PythonWorld, SimulationBackend


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    nodes: list[NodeConfig] = Field(min_length=1, max_length=100)
    duration_s: float = Field(gt=0, le=300)
    scenario_id: str | None = Field(default=None, pattern=r"^S(0[1-9]|1[0-2])$")
    seed: int = 42
    faults: list[FaultWindow] = Field(default_factory=list, max_length=32)

    @model_validator(mode="after")
    def independent_nodes(self) -> Self:
        if len({x.node_id for x in self.nodes}) != len(self.nodes) or len(
            {x.device_id for x in self.nodes}
        ) != len(self.nodes):
            raise ValueError("scenario identities must be unique")
        if sum(node.hz * self.duration_s for node in self.nodes) > 50000:
            raise ValueError("scenario exceeds 50000 synthetic packet offers")
        ids = {x.node_id for x in self.nodes}
        if any(f.node_id not in ids or f.end_s > self.duration_s for f in self.faults):
            raise ValueError("fault must target a configured node and fit the timeline")
        return self


class SimulationController:
    def __init__(self, scenario: Scenario, backend: SimulationBackend | None = None):
        self.scenario = scenario
        self.world: SimulationBackend = (
            backend
            if backend is not None
            else PythonWorld(scenario.nodes, scenario.seed, scenario.faults)
        )
        self.reset()

    def reset(self) -> None:
        self.world.load(self.scenario.nodes, self.scenario.seed, self.scenario.faults)
        self.observation_provider = SyntheticObservationProvider(self.world)
        self.station_nodes = [x for x in self.scenario.nodes if x.kind != "aircraft"][:4]
        self.quality = {x.node_id: CommunicationQuality() for x in self.scenario.nodes}
        self.navigation = {
            x.node_id: NavigationEvaluation() for x in self.scenario.nodes if x.kind == "aircraft"
        }
        self.recent_observations: dict[str, list[dict]] = {}
        self.links = {node.node_id: NetworkSimulation(node.network) for node in self.scenario.nodes}
        self.ticks = {node.node_id: 0 for node in self.scenario.nodes}
        self.clock_s = 0.0
        self.state = "ready"

    def start(self) -> None:
        if self.state not in ("ready", "paused"):
            raise ValueError("scenario must be ready or paused")
        self.world.resume()
        self.state = "running"

    def pause(self) -> None:
        if self.state != "running":
            raise ValueError("scenario must be running")
        self.world.pause()
        self.state = "paused"

    def end(self) -> None:
        self.world.pause()
        self.state = "ended"

    def advance(self, target_s: float) -> None:
        if self.state != "running" or not self.clock_s <= target_s <= self.scenario.duration_s:
            raise ValueError("invalid scenario clock transition")
        for node in self.scenario.nodes:
            link = self.links[node.node_id]
            tick = self.ticks[node.node_id]
            node_id = node.node_id
            quality = self.quality[node_id]
            navigation = self.navigation.get(node_id)
            while tick / node.hz < target_s:
                at = tick / node.hz
                packet = self.world.telemetry(node_id, tick)

                def deliver(raw: bytes, quality=quality, navigation=navigation, at=at) -> bool:
                    received = json.loads(raw)
                    quality.accept(
                        Delivery(received["sequence"], received["simulation_time_s"], at, len(raw))
                    )
                    if navigation is not None:
                        navigation.observe(received, at)
                    return True

                link.submit(json.dumps(packet, separators=(",", ":")).encode(), at, deliver)
                if navigation is not None:
                    evidence = [
                        row.model_dump(mode="json") | {"simulation_time_s": at}
                        for station in self.station_nodes
                        for row in self.observation_provider.observe(station, node, at)
                    ]
                    navigation.score(at, self.world.labels(node_id, at), evidence)
                    self.recent_observations[node_id] = evidence
                tick += 1
            self.ticks[node.node_id] = tick
        self.world.advance(target_s)
        self.clock_s = target_s
        if self.clock_s == self.scenario.duration_s:
            self.end()

    def report(self) -> dict:
        return {
            "config": self.scenario.model_dump(mode="json"),
            "state": self.state,
            "simulation_time_s": self.clock_s,
            "world": self.world.export(),
            "navigation": {
                identity: result.report() for identity, result in self.navigation.items()
            },
            "station_observations": self.recent_observations,
            "reported_positions": {
                identity: nav.sample.get("position") if nav.sample else None
                for identity, nav in self.navigation.items()
            },
            "reported_at_s": {
                identity: nav.sample.get("simulation_time_s") if nav.sample else None
                for identity, nav in self.navigation.items()
            },
            "communication": {
                node.node_id: self.quality[node.node_id].report(
                    self.ticks[node.node_id],
                    self.clock_s,
                    len(self.links[node.node_id].queue),
                    node.network.outages,
                )
                for node in self.scenario.nodes
            },
            "nodes": {
                identity: {"counters": dict(link.counts), "pending": len(link.queue)}
                for identity, link in self.links.items()
            },
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    controller = SimulationController(Scenario.model_validate_json(args.scenario.read_text()))
    controller.start()
    controller.advance(controller.scenario.duration_s)
    report = controller.report() | {
        "executed_at": datetime.now(UTC).isoformat(),
        "environment": {"python": platform.python_version(), "platform": platform.platform()},
        "scope": "Offline synthetic packet trace",
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
